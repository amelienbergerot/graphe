"""graphe: the code graph of a host project - what calls what, what cites what.

    graphe build [--quiet]           graphe/: graphe.json, REPORT.md
    graphe view [X] | --affected [REV]   graphe/graphe.html, opened (on X), on
                                     demand: the areas as boxes, a click opens
                                     one down to its nodes; with --affected
                                     those the change since REV (HEAD) touches lit
    graphe check                     the coverage of each contribution
    graphe path A B [--undirected]   the shortest path from A to B
    graphe explain X [--all] [--source]   what X calls, what calls X (and its code)
    graphe explain FOLDER/ | .       its areas (the host's): their size, their
                                     links summed out and in, the tests apart
    graphe callers X [--depth N]
                                     both say how many calls of X's name no
                                     reader could attribute: grep those
    graphe affected [REV] [--depth N] [--all]   what the working tree changes
                                     since it left REV (HEAD), by area: the
                                     nodes touched, their callers, their tests;
                                     the definitions removed; with --all each
                                     node and its callers
    graphe diff REV [REV2] [--all]   the dependencies between areas that
                                     appear or disappear since the working tree
                                     left REV, or from REV to REV2, with 3 of
                                     their links (--all: each); new areas apart
    graphe search PATTERN            by name, then by displayed texts, string
                                     literals (whole) and comments
    graphe install [--remove]        the git hooks that rebuild it, and two lines in
                                     CLAUDE.local.md that have Claude Code query it
    graphe trust                     runs the local extensions graphe.toml
                                     declares, as they are now (T-0154)
    graphe hook                   Claude Code's hook (the plugin's): a line on the
                                     graph at a session's start; a grep for a node's
                                     name answered, its file:line and callers; a file's
                                     first edit, what it changes (T-0178)

A node is designated by its id, its name (`help`, `Class.method`),
`file::name` (`tools.py::help`), `module.name` (`tools.help`, the module a file
or a folder), a file by its path, or, in GDScript, by the constant that
preloads its script (`Script.function`).

The readers: graphe/python.py (the ast, calls resolved by types),
graphe/godot.py (GDScript, by patterns) and graphe/js.py
(`.js`, `.mjs`, `.jsx`, `.ts`, `.tsx`, the script and markup of `.svelte` and `.vue`, by tree-sitter: calls
resolved by the imports, by `new C()` or `f()` assigned, else by the name), graphe/go.py and
graphe/java.py (a call resolved by the imports and the inheritance, else by the name); generic.py reads
Rust, Kotlin, C/C++, C#, Ruby, Swift and PHP (with the actions of a
`switch ($action)`) by tree-sitter, a call linked by its name only when the
language (or family) defines it once (docs/readers.md lists every reader). The core, core.py, then
reads the text: the end of each function and class, the texts it displays
(the `displayed_text` pattern of graphe.toml), its string literals, its comment, module variables
and who reads them, and the documents (the host's Markdown, `[documents]` of
graphe.toml; its GitHub issues, `[tickets]`) - who cites them, what they name. The fields of a class are
nodes (the Python reader). A keyed link (`[keys]` of graphe.toml: `names`,
`answers`, `parameters`) is a `sends` from the code that names a key (a
front's `api("zones")`) to the code that answers it (`'/api/zones'`).

Communities (`[communities]` of graphe.toml): `separate` gives kinds outside
the code their own community (kind -> name), after tickets, values and
documents; `strip_prefixes` removes prefixes from community names.

The contract (docs/contribution.md): readers and local extensions return a
contribution through `contribute(project)`. Assembly runs the readers, then
the core (core.py), then the extensions declared by `[[extensions]]`
in graphe.toml, in their order. A `with_readers` extension comes in with the
readers, before the core, and may take over their links. An extension runs once
`graphe trust` approved its content (T-0154): a branch checked out does not run
the code its graphe.toml names; a new or changed one is skipped and named.

Files read (root.py): those git tracks, plus untracked files that
are not ignored, each to the reader of its extension; `exclude`, in an
optional graphe.toml at the host root, removes folders.

Updates: `install` sets git hooks (post-commit, post-merge, post-checkout,
post-rewrite) that rebuild the graph in the background with the global
`graphe` command, and adds the output to the host's .gitignore; a query on a
graph older than the host's code or than the tool rebuilds it first.
"""

from __future__ import annotations

import functools
import gc
import hashlib
import importlib.util
import itertools
import json
import math
import operator
import os
import posixpath
import re
import stat
import subprocess
import sys
import time
import webbrowser
from collections import Counter, defaultdict
from collections.abc import Set
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from contextlib import contextmanager, nullcontext
from pathlib import Path

import networkx as nx

from graphe import core, godot, issues
from graphe import root as graphe_root  # `root` is the host's path in this module's signatures
from graphe.hook import HEAD_WORDS, INDEX, hook, keys
from graphe.louvain import louvain
from graphe.readers import READERS, SUFFIXES, Project, run_reader
from graphe.root import CONFIGURATION, CONFIGURED, OUTPUT, ROOT, write

JSON = OUTPUT / "graphe.json"
HOOKS = ("post-commit", "post-merge", "post-checkout", "post-rewrite")
# (start, end) of the block set in a hook; the second, the one from before T-0011 (the host's relay, then the tool in
# French), is removed too; the third, CLAUDE.local.md's.
BLOCKS = (("# >>> graphe code graph", "# <<< graphe code graph"), ("# >>> graphe du code", "# <<< graphe du code"),
          ("<!-- >>> graphe code graph", "<!-- <<< graphe code graph"))
# T-0189: an agent follows the project's instructions (graphe called in 60 runs of 60, T-0188), not a hook's context
# (1 of 19). The words are those T-0188 measured (scripts/agent_gain.py, INSTRUCTION).
INSTRUCTIONS = "CLAUDE.local.md"
INSTRUCTION = ("Before searching or reading code, use `graphe explain NAME` and `graphe callers NAME`; before an edit, "
               "`graphe affected`.")
# What leads from the caller to the callee.
CALLS = {"calls", "uses", "references", "indirect_call", "sends", "dispatches", "reads", "writes", "value"}
# What a call can reach: an abstract method, an interface's or a protocol's requirement too (T-0081).
CALLABLE = ("function", "method", "abstract")
# T-0354: nodes that are not code, each their own community - a ticket, a value or a document links files that
# nothing else links, and would merge unrelated communities. The host adds some (`[communities] separate`).
SEPARATE = {"ticket": "tickets", "value": "values", "document": "documents"}
OFF_CODE_WEIGHT = 4
# A package's re-exports, out of REPORT.md's import cycles (T-0170); JS/TS's suffixes are js.SUFFIXES.
RE_EXPORTS = re.compile(r"(^|/)(__init__\.py|index\.(js|mjs|jsx|ts|tsx))$")
# The readers run in processes of their own when those beside the largest have this many files: a pool costs about
# 0.2 s, and libsignal's Rust and Java, 150 files each, lost 0.08 s, 200 each gained 0.03 s (T-0093, an idle machine).
# shortcut: counted in files, not in time, so a reader slow on few files (Godot's engine) is not weighed; to weigh
# each reader's time per file if a host shows it.
PARALLEL_FILES = 200


def _communities_config() -> tuple[dict[str, str], list[str]]:
    """`[communities]` of graphe.toml: the separate kinds (kind -> name), and the prefixes removed from names."""
    table = graphe_root.configuration().get("communities", {})
    return {**SEPARATE, **table.get("separate", {})}, table.get("strip_prefixes", [])


@functools.cache
def _separate() -> frozenset[str]:
    """The kinds outside the code, asked of each node: graphe.toml read once."""
    return frozenset(_communities_config()[0])


# ---------- build

def _state(listed: set[str]) -> tuple[float, str]:
    """The time of the newest file the graph depends on: all the host's (T-0009, not only the readers': an extension
    reads what it wants) but the excluded ones, graphe.toml, the local extensions and the tool's files (T-0006: a
    fixed reader makes every host's graph stale). One stat per file tells it is one and its time (T-0089). And a hash
    of those files' paths (T-0153): a rename, a deletion or a file copied with its old time changes no newest time."""
    # shortcut: one stat per file, 0.31 s on Django; os.scandir per folder reads the times from the folder on Windows
    # (0.17 s, measured); to take it if the check weighs in a query's time.
    patterns = graphe_root.excluded()
    paths = [os.path.join(ROOT, rel) for rel in listed if rel and not graphe_root.designates(rel, patterns)]
    extensions = _declared_extensions()
    paths += [ROOT / CONFIGURATION, *(ROOT / e.get("path", "") for e in extensions),
              *Path(__file__).parent.glob("*.py"), *([_trust_file()] if extensions else [])]  # `graphe trust` (T-0154)
    newest, present = 0.0, []
    for path in paths:
        try:
            s = os.stat(path)
        except OSError:  # tracked but deleted
            continue
        if stat.S_ISREG(s.st_mode):  # not a folder (a submodule, an extension's empty path)
            newest = max(newest, s.st_mtime)
            present.append(str(path))
    return newest, hashlib.sha256("\0".join(sorted(present)).encode("utf-8", "surrogateescape")).hexdigest()[:16]


def _commit() -> str | None:
    try:
        r = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, capture_output=True, text=True,
                           timeout=10)
        return r.stdout.strip() or None
    except (OSError, subprocess.SubprocessError):
        return None


NODE_FIELDS = ("id", "label", "kind", "source_file", "source_location", "name")
LINK_FIELDS = ("source", "target", "relation", "confidence", "source_file", "source_location", "context")


def _declared_extensions() -> list[dict]:
    return graphe_root.configuration().get("extensions", [])


def _trust_file() -> Path:
    """Where `graphe trust` keeps the approved extensions: in the git common directory, out of the work tree and so
    out of any branch, shared by the worktrees (T-0154)."""
    r = subprocess.run(["git", "rev-parse", "--git-common-dir"], cwd=CONFIGURED, capture_output=True, text=True, check=True)
    return (CONFIGURED / r.stdout.strip()).resolve() / "graphe-trusted.json"


def _trusted() -> dict[str, list[str]]:
    """Each extension's path -> the digests approved for it: every version approved stays, so that a branch's or a
    worktree's own version, approved there, does not unapprove another's."""
    file = _trust_file()
    return json.loads(file.read_bytes()) if file.is_file() else {}


def _digest(file: Path) -> str:
    return hashlib.sha256(file.read_bytes()).hexdigest()


def trust() -> int:
    """T-0154: approves the local extensions graphe.toml declares, as they are now: their path and their content's
    hash. shortcut: the declared file only, not the modules it imports; to hash a folder if a host's extension
    imports its own."""
    approved, store = {}, _trusted()
    for declaration in _declared_extensions():
        rel = declaration.get("path", "")
        if not rel or not (ROOT / rel).is_file():
            raise RuntimeError(f"local extension {rel!r} not found ([[extensions]] path, {CONFIGURATION})")
        approved[rel] = _digest(ROOT / rel)
        store[rel] = sorted({*store.get(rel, []), approved[rel]})
    write(_trust_file(), json.dumps(store, indent=1, sort_keys=True))
    for rel, digest in approved.items():
        print(f"  {rel}: trusted ({digest[:12]})")
    if not approved:
        print(f"  no local extension in {CONFIGURATION}: nothing trusted")
    return 0


def _extension(declaration: dict, trusted: dict[str, list[str]]):
    """The `contribute` function of a local extension, None when `graphe trust` did not approve its content (T-0154);
    an extension not found stops the build."""
    rel = declaration.get("path", "")
    file = CONFIGURED / rel
    if not rel or not file.is_file():
        raise RuntimeError(f"local extension {rel!r} not found ([[extensions]] path, {CONFIGURATION})")
    source = file.read_bytes()
    if hashlib.sha256(source).hexdigest() not in trusted.get(rel, []):
        print(f"graphe: local extension {rel} is new or changed since `graphe trust`: not run; `graphe trust` runs "
              "it, once you have read it", file=sys.stderr)
        return None
    spec = importlib.util.spec_from_file_location(f"graphe_extension_{file.stem}", file)
    if not hasattr(spec and spec.loader, "source_to_code"):
        raise RuntimeError(f"local extension {rel}: not a Python module")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # a dataclass of the extension looks for its module here
    exec(spec.loader.source_to_code(source, str(file)), module.__dict__)  # T-0221: the bytes approved, no .pyc
    if not callable(getattr(module, "contribute", None)):
        raise RuntimeError(f"local extension {rel}: no function contribute(project)")
    return module.contribute


def _insert(graph: nx.DiGraph, contributions: list[tuple[str, dict]], dangling: list[dict]) -> None:
    """The contributions into the graph: the nodes sorted by id (an id already there merges its attributes), then
    the links; one link per pair of nodes, which keeps its relations and its locations."""
    nodes = sorted(((who, n) for who, c in contributions for n in c.get("nodes", [])), key=lambda p: str(p[1].get("id")))
    for who, n in nodes:
        required = ("id",) if n.get("id") in graph else NODE_FIELDS
        if missing := [k for k in required if k not in n]:
            raise RuntimeError(f"{who}: node {n.get('id')!r} lacks {', '.join(missing)}")
        graph.add_node(n["id"], **n)
    known, required = set(graph), frozenset(LINK_FIELDS)
    for who, c in contributions:
        for e in c.get("links", []):
            if not required <= e.keys():
                missing = [k for k in LINK_FIELDS if k not in e]
                raise RuntimeError(f"{who}: link {e.get('source')!r} -> {e.get('target')!r} lacks "
                                   f"{', '.join(missing)}")
            s, target = e["source"], e["target"]
            if s not in known or target not in known:
                dangling.append(e)
                continue
            location = f"{e['source_file']}:{e['source_location'].lstrip('L')}"
            if graph.has_edge(s, target):
                d = graph[s][target]
                d["relations"].add(e["relation"])
                if location not in d["locations"]:
                    d["locations"].append(location)
                if e["confidence"] == "EXTRACTED":
                    d["confidence"] = "EXTRACTED"
                if e["context"] and e["context"] not in d["contexts"]:
                    d["contexts"].append(e["context"])
            else:
                graph.add_edge(s, target, relations={e["relation"]}, confidence=e["confidence"], locations=[location],
                               contexts=[e["context"]] if e["context"] else [])


def _take_over(contributions: list[tuple[str, dict]]) -> None:
    """The takeovers (`takeovers`), in their order: the links that leave `from` from the lines `lines`
    (bounds included) of `source_file` leave from `to`. A later takeover sees the earlier ones (a branch in a branch).
    Only the readers' links are taken over: an extension returns its own already in their place."""
    links = [e for who, c in contributions if who in READERS for e in c.get("links", [])]
    for who, c in contributions:
        for r in c.get("takeovers", []):
            if missing := [k for k in ("from", "to", "source_file", "lines") if k not in r]:
                raise RuntimeError(f"{who}: a takeover lacks {', '.join(missing)}")
            start, end = r["lines"]
            for e in links:
                line = int(str(e.get("source_location", "")).lstrip("L") or 0)
                if e.get("source") == r["from"] and e.get("source_file") == r["source_file"] and start <= line <= end:
                    e["source"] = r["to"]


def assemble(checking: bool = False, listed: set[str] | None = None, extensions: bool = True) \
        -> tuple[nx.DiGraph, dict, list[dict], dict[str, list[dict]], list[tuple[str, int]], dict[str, str]]:
    """The readers (and the `with_readers` extensions), then the core, then the other local extensions
    in the order of graphe.toml: the directed graph,
    the coverage, the dangling links, the sites of each contribution, the generated files (`_generated`) and the
    files a contribution skipped, each with its reason (T-0155)."""
    configuration = graphe_root.configuration()
    graph = nx.DiGraph()
    dangling: list[dict] = []
    listed = graphe_root.listing() if listed is None else listed
    # T-0088: processes, as py-tree-sitter keeps the GIL (ADR 0005); taken in the order of READERS, so the graph is
    # the same and the first error in that order stops the build.
    patterns = graphe_root.excluded()
    count = Counter(name for rel in listed for name in READERS
                    if rel.endswith(SUFFIXES[name]) and not graphe_root.designates(rel, patterns))
    pooled = len(count) > 1 and count.total() - max(count.values()) >= PARALLEL_FILES
    arguments = {name: (name, configuration.get(name, {}), checking, listed) for name in READERS}
    with ProcessPoolExecutor(len(count)) if pooled else nullcontext() as pool:
        futures = {name: pool.submit(run_reader, *arguments[name]) for name in count} if pooled else {}
        # The readers together: their nodes come in sorted all at once, as before the contract (T-0007).
        readers = [(name, futures[name].result() if name in futures else run_reader(*arguments[name]))
                   for name in READERS]
    # T-0008: a `with_readers` extension comes in with them, before the core, and may take over their links.
    with_, after, untrusted = [], [], {}
    declarations = _declared_extensions() if extensions else []
    trusted = _trusted() if declarations else {}
    for declaration in declarations:
        if not (contribute := _extension(declaration, trusted)):  # T-0154: skipped, and named with the skipped files
            untrusted[declaration.get("path", "")] = "local extension not run: new or changed since `graphe trust`"
            continue
        (with_ if declaration.get("with_readers") else after).append((declaration, contribute))
    readers += [(d.get("path", ""), contribute(Project(d, graph, checking, listed))) for d, contribute in with_]
    _take_over(readers)
    _insert(graph, readers, dangling)
    core.enrich(graph, ROOT, listed)
    contributions = list(readers)
    for declaration, contribute in after:
        contribution = (declaration.get("path", ""), contribute(Project(declaration, graph, checking, listed)))
        if "takeovers" in contribution[1]:
            raise RuntimeError(f"{contribution[0]}: takeovers without with_readers = true ({CONFIGURATION})")
        _insert(graph, [contribution], dangling)
        contributions.append(contribution)
    # shortcut: a file declared twice that returns sites twice keeps only the last ones; to merge if an extension
    # needs both sides.
    sites = {who: c["sites"] for who, c in contributions if "sites" in c}
    coverage = {who: dict(Counter(s["verdict"] for s in site_list if "verdict" in s).most_common())
                for who, site_list in sites.items()}
    coverage["dangling"] = len(dangling)
    skipped = dict(sorted([*((f, r) for _, c in contributions for f, r in c.get("skipped", {}).items()),
                           *untrusted.items()]))
    return _sorted(graph), coverage, dangling, sites, _generated(contributions), skipped


def _generated(contributions: list[tuple[str, dict]]) -> list[tuple[str, int]]:
    """T-0079: the generated files read, as git's `linguist-generated` or a reader's known header says, each with the
    count of its reader's ambiguous calls on the names it defines, most first."""
    held: dict[str, tuple[int, list[str]]] = {}  # file -> (its contribution, the bare names it defines)
    for i, (_, c) in enumerate(contributions):
        for n in c.get("nodes", []):
            if "source_file" not in n:  # an extension's enrichment of a node already there: its id alone
                continue
            entry = held.setdefault(n["source_file"], (i, []))
            if n.get("kind") in CALLABLE:
                entry[1].append(core.called_name(n))
    r = subprocess.run(["git", "check-attr", "-z", "--stdin", "linguist-generated"], cwd=ROOT, input="\0".join(held),
                       capture_output=True, text=True, encoding="utf-8", timeout=60)
    found = r.stdout.split("\0")  # path, attribute, value, ..., then the empty string after the last NUL
    marked = {p for p, v in zip(found[::3], found[2::3], strict=False) if v in ("set", "true")}
    marked |= {f for _, c in contributions for f in c.get("generated", [])}
    ambiguous = [Counter(s["name"] for s in c.get("sites", []) if s.get("verdict") == "ambiguous")
                 for _, c in contributions]
    counts = {f: sum(ambiguous[held[f][0]][name] for name in set(held[f][1])) for f in marked if f in held}
    return sorted(counts.items(), key=lambda p: (-p[1], p[0]))


def _exclude_line(generated: list[tuple[str, int]]) -> str | None:
    """The `exclude` line that drops the generated files whose names are ambiguous, the host's own entries kept (one
    `exclude` key in graphe.toml)."""
    dropped = [f for f, n in generated if n]
    return f"exclude = {json.dumps(graphe_root.configuration().get('exclude', []) + dropped)}" if dropped else None


def _location_key(location: str) -> tuple[str, int]:
    file, _, line = location.rpartition(":")
    if line.isascii() and line.isdigit():  # a line, as most: no pattern to run (T-0180's sort of guava's locations)
        return file, int(line)
    digits = re.match(r"\d*", line).group()
    return file, int(digits or 0)


def _sorted(graph: nx.DiGraph) -> nx.DiGraph:
    """T-0381: nodes, links and locations in the order of their content - that of the readers (and of hashing) moved graphe.html.
    `graph` is spent: its links' lists are sorted in place, and are the new one's (T-0217)."""
    sorted_ = nx.DiGraph()
    sorted_.add_nodes_from(sorted(graph.nodes(data=True), key=lambda n: n[0]))
    links = dict(graph.adjacency())
    for s in sorted_:
        near = links[s]
        for t in sorted(near):
            d = near[t]
            if len(d["locations"]) > 1:  # one, as most: no key to make
                d["locations"].sort(key=_location_key)
            d["contexts"].sort()
            sorted_.add_edge(s, t, **d)
    return sorted_


def communities(graph: nx.DiGraph) -> tuple[dict[str, int], dict[int, str]]:
    separate, prefixes = _communities_config()
    holds = {n: [n] for n in graph.nodes if graph.nodes[n]["kind"] not in separate}  # node -> the nodes folded in it
    weights: dict[str, Counter] = {n: Counter() for n in holds}  # node -> neighbour -> weight, both ways
    for s, t, d in graph.edges(data=True):
        if s != t and s in holds and t in holds:
            weights[s][t] += len(d["locations"])
            weights[t][s] += len(d["locations"])
    # T-0090: a node of one neighbour folded into it, again up the chain, its link kept as a self-loop (as Louvain's
    # own levels do): protobuf's 76651 nodes -> 33436, communities() 12.1 -> 7.6 s, the modularity 0.9131 -> 0.9130
    # (libsignal's and Django's higher).
    # shortcut: the modularity within 0.01 measured on libsignal, protobuf and Django only (on sparse random graphs of
    # 300 nodes, -0.014 to +0.017 against plain Louvain); to measure again on a host whose communities look wrong.
    loops: Counter = Counter()
    leaves = [n for n in holds if len(weights[n]) == 1]
    while leaves:
        n = leaves.pop()
        if n in weights and len(weights[n]) == 1:
            ((m, weight),) = weights.pop(n).items()
            del weights[m][n]
            loops[m] += weight + loops.pop(n, 0)
            holds[m] += holds.pop(n)
            if len(weights[m]) == 1:
                leaves.append(m)
    # T-0182: numbered in the graph's order (sorted by id, `_sorted`), which decides between equal gains.
    at = {n: i for i, n in enumerate(holds)}
    links = [{at[m]: w for m, w in weights[n].items()} for n in holds]
    for n, w in loops.items():
        links[at[n]][at[n]] = w
    found: dict[int, set[str]] = defaultdict(set)
    for n, i in zip(holds, louvain(links), strict=True):
        found[i].update(holds[n])
    groups = sorted(found.values(), key=lambda g: (-len(g), min(g)))
    community_of, names, seen = {}, {}, Counter()
    for i, group in enumerate(groups):
        for n in group:
            community_of[n] = i
        files = Counter(graph.nodes[n]["source_file"] for n in sorted(group))  # ties: by the id
        (first, count), *rest = files.most_common(2)
        name = _short(first, prefixes)
        if rest and rest[0][1] * 3 >= count:
            name += " + " + _short(rest[0][0], prefixes)
        seen[name] += 1
        names[i] = name if seen[name] == 1 else f"{name} ({seen[name]})"
    for kind, name in separate.items():
        members = [n for n, d in graph.nodes(data=True) if d["kind"] == kind]
        if members:
            i = len(names)
            names[i] = name
            community_of.update(dict.fromkeys(members, i))
    return community_of, names


def _short(file: str, prefixes: list[str]) -> str:
    for prefix in prefixes:
        file = file.removeprefix(prefix)
    return file.rsplit(".", 1)[0]


# T-0016: above it, spring_layout costs minutes (Django: 270 s for 19 communities of 1000 to 4800 nodes). The
# hosts' communities stay below (Grid Zero: 539 at most): their layout does not move.
LARGE_COMMUNITY = 1000


def _sunflower(graph: nx.DiGraph, group: list[str]) -> dict[str, tuple[float, float]]:
    """The nodes on a sunflower spiral in the unit disc, in the order of their files: a file's nodes side by side."""
    ordered = sorted(group, key=lambda n: (graph.nodes[n]["source_file"], n))
    golden = math.pi * (3 - math.sqrt(5))
    return {n: (math.sqrt((k + 0.5) / len(ordered)) * math.cos(k * golden),
                math.sqrt((k + 0.5) / len(ordered)) * math.sin(k * golden)) for k, n in enumerate(ordered)}


def _first_free(placed: list[tuple[float, float, float]], radius: float, smallest: float,
                open_from: int) -> tuple[tuple[float, float], int]:
    """The first step of the spiral, from `open_from`, where a disc of `radius` overlaps none of those placed; and
    the new `open_from`. T-0016: numpy discards by batches the steps surely blocked (with a margin over its
    rounding), the others are decided by the exact test, in order: the place is the same. The steps blocked even
    for the `smallest` disc stay blocked for every disc to come (the radii only decrease): they are not walked
    again (Django's 919 communities: from 65 s to a few)."""
    import numpy as np  # here: the queries do not pay for it

    discs = np.array(placed)
    for start in itertools.count(open_from, 1024):
        steps = np.arange(start, start + 1024)
        distance = 2.0 * np.sqrt(steps + 1) * 3.0
        gap = np.hypot(distance * np.cos(steps * 0.5) - discs[:, 0, None],
                       distance * np.sin(steps * 0.5) - discs[:, 1, None]) - discs[:, 2, None]
        if start == open_from:
            forever = (gap < smallest + 1.0 - 1e-6).any(axis=0)
            open_from += 1024 if forever.all() else int(np.argmin(forever))
        for step in np.flatnonzero(~(gap < radius + 1.0 - 1e-6).any(axis=0)) + start:
            angle, distance = int(step) * 0.5, 2.0 * math.sqrt(int(step) + 1) * 3.0
            center = (distance * math.cos(angle), distance * math.sin(angle))
            if all(math.dist(center, (x, y)) >= r + radius + 1.0 for x, y, r in placed):
                return center, open_from
    raise AssertionError("unreachable: the spiral leaves every disc behind")


def layout(graph: nx.DiGraph, community_of: dict[str, int]) -> dict[str, tuple[float, float]]:
    """Each community laid out alone in a disc, the discs set in a spiral
    from the largest to the smallest: much faster than a whole layout
    (15 s for 2400 nodes), and without overlap."""
    members = defaultdict(list)
    for n, i in community_of.items():
        members[i].append(n)
    placed: list[tuple[float, float, float]] = []
    positions = {}
    smallest, open_from = math.sqrt(min(map(len, members.values()), default=1)) * 1.6 + 1.0, 0
    for i in sorted(members, key=lambda i: (-len(members[i]), i)):
        radius = math.sqrt(len(members[i])) * 1.6 + 1.0
        center = (0.0, 0.0)
        if placed:
            center, open_from = _first_free(placed, radius, smallest, open_from)
        placed.append((*center, radius))
        # T-0381: not graph.subgraph(), which walks its nodes in the order of a set (the luck of hashing)
        group = sorted(members[i])
        if len(group) > LARGE_COMMUNITY:
            local = _sunflower(graph, group)
        else:
            inside = set(group)
            sub = nx.Graph()
            sub.add_nodes_from(group)
            sub.add_edges_from((s, t) for s, t in graph.edges(group) if t in inside)
            local = nx.spring_layout(sub, seed=0, iterations=60) if len(members[i]) > 1 else {members[i][0]: (0, 0)}
        for n, (x, y) in local.items():
            positions[n] = (round(center[0] + x * radius * 0.92, 2), round(center[1] + y * radius * 0.92, 2))
    return positions


# T-0025: the verdicts of a call no link leads from: a name of ours, perhaps, but the reader could not tell which;
# T-0074: by cause (GLOSSARY.md, Unattributed call). `dynamic` has no name. shortcut: Python's bare `f()` the reader
# cannot attribute is `unknown`, counted as a receiver of unknown type, as GDScript's `unknown` on a known script
# that lacks the name; to split if an agent is misled by it.
CAUSES = {"ambiguous": "several", "common": "common", "unknown": "receiver", "member": "receiver",
          "attribute": "receiver", "external?": "outside", "absent": "outside"}


def _unattributed(graph: nx.DiGraph, sites: dict[str, list[dict]]) -> dict[str, dict[str, int]]:
    """The calls not attributed, by the name of a function or a method of ours (`filter`), then by cause: what grep
    would find and the graph does not."""
    ours = {core.called_name(graph.nodes[n]) for n in graph if graph.nodes[n]["kind"] in CALLABLE}
    counted = Counter((s["name"], CAUSES[s["verdict"]]) for site_list in sites.values() for s in site_list
                      if s.get("verdict") in CAUSES and s.get("name") in ours)
    by_name: dict[str, dict[str, int]] = defaultdict(dict)
    for (name, cause), count in sorted(counted.items()):
        by_name[name][cause] = count
    return dict(by_name)


def _missed(graph: nx.DiGraph, n: str) -> None:
    """T-0025, T-0074: the lines that tell the agent when to grep, by cause."""
    d = graph.nodes[n]
    name = core.called_name(d)
    causes = graph.graph["unattributed"].get(name, {}) if d["kind"] in (*CALLABLE, "overload") else {}
    if not causes:
        return
    print(f"  + {sum(causes.values())} calls named `{name}` the graph could not attribute:")
    if causes.get("several"):
        # shortcut: the candidates by bare name, across languages and kinds where a reader sees its own language and
        # may keep to methods (JS's `x.f()`, `apart`); to take the reader's own candidates if one misleads an agent.
        candidates = sorted((c for c in graph if graph.nodes[c]["kind"] in CALLABLE
                             and core.called_name(graph.nodes[c]) == name),
                            key=lambda c: (graph.nodes[c]["source_file"], _line(graph, c)))
        listed = f": {', '.join(_designation(graph, c) for c in candidates)}" if len(candidates) <= 5 else ""
        print(f"    {causes['several']} between {len(candidates)} definitions{listed}")
    for cause, text in (("common", "on a common name"), ("receiver", "on a receiver of unknown type"),
                        ("outside", "to a definition outside the host")):
        if causes.get(cause):
            print(f"    {causes[cause]} {text}")


@contextmanager
def _uncollected():
    """T-0208: no cycle collected meanwhile: on efcore 5 s of 36 went to look for them among millions of live objects,
    for 0.1 GB of 1.8 freed."""
    gc.disable()
    try:
        yield
    finally:
        # T-0217: what is left is not looked through either (1 s on Django): a build ends its process, or a query loads
        # its graph, smaller than the build was.
        gc.freeze()
        gc.enable()


@_uncollected()
def build(quiet: bool = False, listed: set[str] | None = None) -> int:
    start, began = time.monotonic(), time.time()
    OUTPUT.mkdir(exist_ok=True)
    listed = graphe_root.listing() if listed is None else listed
    listing = _state(listed)[1]  # what this build reads (T-0153), taken before it reads
    graph, coverage, dangling, sites, generated, skipped = assemble(listed=listed)
    community_of, names = communities(graph)
    data = {
        "built": time.strftime("%Y-%m-%d %H:%M:%S"), "built_s": time.time(), "commit": _commit(),
        "listing": listing, "skipped": skipped,
        "coverage": coverage, "communities": {str(i): name for i, name in names.items()},
        "unattributed": (unattributed := _unattributed(graph, sites)), "areas": _largest(graph),  # T-0171's line
        "nodes": [{**graph.nodes[n], "community": community_of[n]} for n in graph.nodes],
        "links": [{"source": s, "target": t, "relations": sorted(d["relations"]), "confidence": d["confidence"],
                   "locations": d["locations"], "contexts": d["contexts"]} for s, t, d in graph.edges(data=True)],
    }
    with ThreadPoolExecutor(1) as pool:  # T-0217: a disk's 1.3 s on efcore, meanwhile the report and the index
        written = pool.submit(write, JSON, json.dumps(data, ensure_ascii=False))
        write(OUTPUT / "REPORT.md", report(graph, data, community_of, names, generated))
        write(OUTPUT / INDEX, json.dumps(hook_index(graph, unattributed), ensure_ascii=False))
    written.result()  # its error, if any
    os.utime(JSON, (began, began))  # T-0153: as old as its start, so a file edited during the build is newer than it
    if not quiet:
        print(f"{graph.number_of_nodes()} nodes, {graph.number_of_edges()} links, {len(names)} communities, "
              f"{len(dangling)} dangling link(s) - {time.monotonic() - start:.1f} s -> {OUTPUT.relative_to(ROOT)}/")
        for e in dangling[:10]:
            print("  dangling", e["source"], "->", e["target"], e["relation"], e["source_file"], e["source_location"])
    return 0


# ---------- areas (T-0171)

# T-0164: a folder is opened when it holds more than this share of the code cut (the host's, or the folder's `explain`
# is given). Tuned on 18 sample hosts (T-0171): at an eighth no area but a lone file holds more than 12 % of a host,
# and 17 to 31 areas hold 1 % of it or more; a quarter leaves blocks of 19 to 24 % (tokio's runtime, bevy_ecs,
# duckdb's src/include), a twelfth doubles Django's areas for no folder an agent would name.
AREA_SHARE = 1 / 8
# What one screen holds (T-0171): an area's links, the largest out and in; the overview folds, within an opened folder,
# the areas under FOLDED % of the code into one line (gitea's 172 areas, 17 to 31 at 1 % or more on 18 hosts); the
# tests' line its REACHED largest areas; the session's line the host's SESSION_AREAS first areas, an opened one with
# its SESSION_KIDS own.
SHOWN_LINKS = 3
FOLDED = 1
REACHED = 5
SESSION_AREAS, SESSION_KIDS = 5, 3
TESTS, NOT_CODE = "tests", "outside the code"  # what no area holds, as `affected` and the page name it
CONTAINMENT = {"contains", "method"}  # file, class -> function: no link between areas


def _real(relations) -> bool:
    """A link other than containment; a loaded graph's relations are a list."""
    return not CONTAINMENT.issuperset(relations)


def _apart(d: dict, patterns: tuple[re.Pattern, re.Pattern]) -> bool:
    """T-0164: the tests apart from the cut, as `affected` detects them: a test file's nodes, and a test elsewhere (a JS
    `test(...)` beside its code)."""
    return _in_tests(patterns[0].pattern, d["source_file"]) or _is_test(d, *patterns)


def _area_of(d: dict, area: dict[str, str], patterns: tuple[re.Pattern, re.Pattern]) -> str:
    """A node's area: TESTS, else its file's in `area`, else NOT_CODE (a file no area holds; T-0222: the kinds outside the
    code, whatever their file, a `value`'s being the first that writes it)."""
    if d["kind"] in _separate():
        return NOT_CODE
    return TESTS if _apart(d, patterns) else area.get(d["source_file"], NOT_CODE)


def _code_sizes(graph: nx.DiGraph, under: str = "") -> tuple[Counter, int]:
    """The code nodes of each file under `under` (a folder ending in /, "" the host), and the tests' apart (`_apart`):
    the kinds outside the code (files, documents, tickets, values, `[communities] separate`) count in neither."""
    patterns = _test_patterns()
    off = _separate().union(NO_CODE)
    sizes, tests = Counter(), 0
    for _, d in graph.nodes(data=True):
        if d["kind"] not in off and d["source_file"].startswith(under):
            if _apart(d, patterns):
                tests += 1
            else:
                sizes[d["source_file"]] += 1
    return sizes, tests


def _cut(sizes: Counter, under: str = "") -> tuple[dict[str, str], dict[str, str | None]]:
    """T-0164's cut of the code under `under`: each file's area, and each area's or opened folder's parent, the opened
    folder it is shown in (None: the top). From the top, a folder is opened when it holds more than AREA_SHARE of the
    code cut and more than one child, each file directly inside it an area; a folder of one child is skipped
    (`src/` -> `src/graphe/`)."""
    total = sum(sizes.values())
    weight, kids = Counter(), defaultdict(set)
    for file, n in sizes.items():
        path = under
        for part in file[len(under):].split("/")[:-1]:
            kids[path].add(path + part + "/")
            path += part + "/"
            weight[path] += n
        kids[path].add(file)
    parent, opened = {}, set()

    def walk(folder: str, above: str | None) -> None:
        while len(kids[folder]) == 1:
            folder = next(iter(kids[folder]))
        parent[folder] = above
        if folder.endswith("/") or folder == under:
            if above is None or (weight[folder] > total * AREA_SHARE and len(kids[folder]) > 1):
                opened.add(folder)
                for child in sorted(kids[folder]):
                    walk(child, folder)

    walk(under, None)
    area = {}
    for file in sizes:
        path = under
        for part in file[len(under):].split("/")[:-1]:
            path += part + "/"
            if path in parent and path not in opened:
                break
        else:
            path = file
        area[file] = path
    return area, parent


def areas(graph: nx.DiGraph, under: str = "") -> dict[str, str]:
    """Each code file under `under` (a folder ending in /, "" the host) -> its area, the folder or file the overview
    names (T-0171): the host is cut against its whole code, a folder against its own. Test files are in none."""
    return _cut(_code_sizes(graph, under)[0], under)[0]


def _shape(graph: nx.DiGraph, under: str = "") -> tuple[dict, dict, Counter, int]:
    """The cut of `under`: each file's area, each item's parent, each item's size (an area's or an opened folder's code
    nodes), the test nodes."""
    sizes, tests = _code_sizes(graph, under)
    return *_sized(sizes, under), tests


def _sized(sizes: Counter, under: str) -> tuple[dict, dict, Counter]:
    """`_cut`'s, and each item's size."""
    area, parent = _cut(sizes, under)
    size = Counter()
    for file, n in sizes.items():
        item = area[file]
        while item is not None:
            size[item] += n
            item = parent[item]
    return area, parent, size


def _ranked(counter: Counter, limit: int) -> str:
    """The `limit` largest, `a 3, b 2 ... (K more)`."""
    ranked = sorted(counter.items(), key=lambda p: (-p[1], p[0]))
    more = f" ... ({len(ranked) - limit} more)" if len(ranked) > limit else ""
    return ", ".join(f"{a} {n}" for a, n in ranked[:limit]) + more


def _within(parent: dict, size: Counter, folder: str | None) -> list[str]:
    """The items shown in `folder` (None: the top itself), the largest first."""
    return sorted((p for p, above in parent.items() if above == folder), key=lambda p: (-size[p], p))


def overview(graph: nx.DiGraph, under: str = "") -> list[str]:
    """T-0171: the areas of the code under `under` (a folder ending in /, "" the host), each its code nodes and its links
    summed out to the other areas and in from them (containment aside, the tests apart); the areas under 1 % of the
    code folded; a last line for the tests, the areas they reach. Outside `under`, a node counts in the host's area."""
    area, parent, size, tests = _shape(graph, under)
    outer = areas(graph) if under else {}
    patterns = _test_patterns()
    root = _within(parent, size, None)[0]  # under, or the folder its single children lead to
    total = size[root]
    where = {}
    for n, d in graph.nodes(data=True):
        inside = d["source_file"].startswith(under)
        a = _area_of(d, area if inside else outer, patterns)
        where[n] = None if a == NOT_CODE or (a == TESTS and not inside) else a  # the tests under `under` only
    out, into, reach = defaultdict(Counter), defaultdict(Counter), Counter()
    for s, t, d in graph.edges(data=True):
        a, b = where[s], where[t]
        if a and b and a != b and b != TESTS and _real(d["relations"]):
            if a == TESTS:
                reach[b] += 1
                continue
            if a in parent:
                out[a][b] += 1
            if b in parent:
                into[b][a] += 1

    def nodes(n: int) -> str:
        return f"{n} node{'s' * (n != 1)}"

    def links(word: str, counter: Counter) -> str:
        return f"; {word} {counter.total()}: {_ranked(counter, SHOWN_LINKS)}" if counter else ""

    named = set(area.values())
    lines = [f"{under or '.'}: {total} nodes of code in {len(named)} areas, the tests apart; each area's links out to "
             f"the other areas and in from them, the {SHOWN_LINKS} largest. `graphe explain FOLDER/` cuts a folder."]

    def show(folder: str | None, indent: str) -> None:
        within = _within(parent, size, folder)
        small = [p for p in within if size[p] * 100 < total * FOLDED]
        for p in within:
            if len(small) > 1 and p in small:
                continue
            if p in named:
                lines.append(f"{indent}- {p}: {nodes(size[p])}{links('out', out[p])}{links('in', into[p])}")
            else:
                lines.append(f"{indent}- {p}: {nodes(size[p])}, opened:")
                show(p, indent + "  ")
        if len(small) > 1:
            lines.append(f"{indent}- and {len(small)} smaller areas, under {FOLDED} % of the code each: "
                         f"{nodes(sum(size[p] for p in small))}")

    show(None if root in named else root, "")  # a host of one file: that file, its one area
    if tests:
        lines.append(f"tests: {nodes(tests)}; their links reach {_ranked(reach, REACHED) or 'no area'}")
    else:
        lines.append(f"tests: none under {under}" if under else "tests: none (`[tests]` of graphe.toml names them)")
    return lines


def _largest(graph: nx.DiGraph) -> list:
    """For the session's line (T-0171): the host's first areas, the largest first, an opened one with its own."""
    _, parent, size, _ = _shape(graph)
    top = _within(parent, size, None)[0]
    return [[p, [c.removeprefix(p) for c in _within(parent, size, p)[:SESSION_KIDS]]]
            for p in _within(parent, size, top)[:SESSION_AREAS]]


def hook_index(graph: nx.DiGraph, unattributed: dict[str, dict[str, int]]) -> dict:
    """T-0178: what the hook answers, computed at build so that it loads no networkx (T-0084). `nodes`: each node of
    code as [designation, file, first line, last line, callers one level up, their areas ranked, the tests that reach
    it (None for a test), their folders ranked, the calls of its name not attributed (T-0186, `_missed`'s)];
    `names`: each name a node is designated by (hook.keys) -> its rows."""
    area, patterns = areas(graph), _test_patterns()
    tests = _host_tests(graph)
    code = [n for n, d in graph.nodes(data=True) if d["kind"] not in NO_CODE]
    names = defaultdict(list)
    for i, n in enumerate(code):
        for key in keys(graph.nodes[n]):
            names[key].append(i)
    rows = []
    # Who calls a node and its area, read once; the tests that reach each node (`_back`'s) as the bits of an int, a
    # level from the one before, each test folder's bits from a byte of their own: guava's denser calls since T-0180
    # (60k pairs) walked back from each node: the index 16 s, 7 s so.
    # T-0217: read off the links in one pass, but for a node that reaches others (`_reached`), an overload or its group,
    # an override: `_callers_of`'s.
    calling, beyond = defaultdict(list), {n for n, kind in graph.nodes(data="kind") if kind == "overload"}
    beyond |= {s for n in beyond for s in graph.predecessors(n) if "contains" in graph[s][n]["relations"]}
    for s, t, relations in graph.edges(data="relations"):
        if not CALLS.isdisjoint(relations):
            calling[t].append(s)
        if "overrides" in relations:
            beyond.add(s)
    callers_of = functools.cache(lambda n: _callers_of(graph, n) if n in beyond else calling.get(n, []))
    area_of = functools.cache(lambda c: _area_of(graph.nodes[c], area, patterns))
    folder = {t: posixpath.dirname(graph.nodes[t]["source_file"]) + "/" for t in tests}  # the folder to run
    bit, spans, at = {}, [], 0  # a test's bit; each folder's bytes
    by_folder = defaultdict(list)
    for t in sorted(tests):
        by_folder[folder[t]].append(t)
    for f, members in sorted(by_folder.items()):
        bit.update((t, 1 << (at + i)) for i, t in enumerate(members))
        spans.append((f, at // 8, (at + len(members) + 7) // 8))
        at += (len(members) + 7) // 8 * 8
    reach = {n: bit.get(n, 0) for n in graph}
    called = [(n, who) for n in graph if (who := callers_of(n))]
    for _ in range(TEST_DEPTH):
        reach |= {n: functools.reduce(operator.or_, map(reach.__getitem__, who), reach[n]) for n, who in called}

    @functools.cache  # T-0217: many nodes are reached by the same tests, or by none
    def folders(bits: int) -> str:
        held = bits.to_bytes(at // 8, "little")
        return _ranked(Counter({f: c for f, a, b in spans if (c := int.from_bytes(held[a:b]).bit_count())}), SHOWN_LINKS)

    for n in code:
        d, line = graph.nodes[n], _line(graph, n)
        callers = [s for s in dict.fromkeys(callers_of(n)) if s != n]
        # As `explain` takes it: its name when no other node bears that name, else `file::name` (hook.py, T-0085)
        designation = d["name"] if len(names[d["name"]]) == 1 else f"{d['source_file']}::{d['name']}"
        apart = _apart(d, patterns)
        bits = 0 if apart else reach[n]
        rows.append([designation, d["source_file"], line, int(d.get("end") or line), len(callers),
                     _ranked(Counter(map(area_of, callers)), SHOWN_LINKS), None if apart else bits.bit_count(),
                     folders(bits),
                     sum(unattributed.get(core.called_name(d), {}).values()) if d["kind"] in (*CALLABLE, "overload")
                     else 0])
    return {"nodes": rows, "names": names}


# ---------- the report

def _location(graph: nx.DiGraph, n: str) -> str:
    d = graph.nodes[n]
    line = d["source_location"].lstrip("L")
    return f"{d['source_file']}:{line}" if line else d["source_file"]  # an issue: its URL, no line (T-0095)


def report(graph: nx.DiGraph, data: dict, community_of: dict, names: dict,
           generated: list[tuple[str, int]] = ()) -> str:
    c = data["coverage"]
    kinds = Counter(d["kind"] for _, d in graph.nodes(data=True))
    lines = [
        "# The code graph", "",
        f"Built on {data['built']} (commit {data['commit']}, working tree included) "
        "by `graphe build`.", "",
        f"- {graph.number_of_nodes()} nodes: " + ", ".join(f"{n} {k}" for k, n in kinds.most_common()),
        f"- {graph.number_of_edges()} links, {len(names)} communities, {c['dangling']} dangling link(s)",
        f"- Python calls classified: {c['python']}",
        f"- GDScript calls classified: {c['godot']}",
        "", "`ours`: linked for sure; `ours?`: linked by name alone (INFERRED); `ambiguous`: a name that "
        "several of our functions bear, on an untyped receiver - not linked; `external`, `engine`: "
        "outside the repository. Details: `graphe check`.", "",
        "## Areas", "", *overview(graph), "",
        "## Most connected", "",
    ]
    incoming, outgoing = Counter(), Counter()
    for s, t, relations in graph.edges(data="relations"):
        if _real(relations):
            outgoing[s] += 1
            incoming[t] += 1
    central = sorted((n for n in graph.nodes if graph.nodes[n]["kind"] != "file"),
                     key=lambda n: (-incoming[n] - outgoing[n], n))[:20]
    for n in central:
        lines.append(f"- `{graph.nodes[n]['label']}` - {incoming[n]} incoming, "
                     f"{outgoing[n]} outgoing ({_location(graph, n)})")
    commands = sorted(n for n in graph.nodes if graph.nodes[n]["kind"] == "command")
    if commands:
        lines += ["", "## Commands", "", "Each command: who sends it, what it calls.", ""]
    for n in commands:
        senders = sorted({graph.nodes[s]["label"] for s in graph.predecessors(n)
                          if "sends" in graph[s][n]["relations"]})
        callees = sorted({graph.nodes[x]["label"] for x in graph.successors(n)})
        lines.append(f"- `{graph.nodes[n]['label']}`: sent by "
                     f"{', '.join(senders) or 'nobody'}; calls "
                     f"{', '.join(callees[:8]) or '-'}{' …' if len(callees) > 8 else ''}")
    imports = nx.DiGraph()
    for s, target, d in graph.edges(data=True):
        ss, tt = graph.nodes[s]["source_file"], graph.nodes[target]["source_file"]
        # T-0170: a package's re-exports are left out, their cycles noise; a Python importer's own link to the name's file stays
        if "imports" in d["relations"] and graph.nodes[s]["kind"] == "file" and ss != tt \
                and not RE_EXPORTS.search(ss) and not RE_EXPORTS.search(tt):
            imports.add_edge(ss, tt)
    cycles = sorted((cy for cy in nx.simple_cycles(imports, length_bound=4)), key=lambda cy: (len(cy), cy))[:20]
    lines += ["", "## Import cycles (module level)", ""]
    lines += [f"- {' → '.join(cy + cy[:1])}" for cy in cycles] or ["None."]
    lines += ["", "## Communities", ""]
    members = defaultdict(list)
    for n, i in community_of.items():
        members[i].append(n)
    small = 0
    for i in sorted(members):
        if len(members[i]) < 4:
            small += 1
            continue
        top = sorted(members[i], key=lambda n: (-graph.degree(n), n))[:8]
        lines += [f"### {i} - {names[i]} ({len(members[i])} nodes)", "",
                  ", ".join(f"`{graph.nodes[n]['label']}`" for n in top), ""]
    lines += [f"{small} small communities (fewer than 4 nodes) not detailed.", "",
              "## What the graph does not see", "",
              "- dynamic calls: `getattr`, a callback stored in a variable, a receiver that nothing "
              "types (the `ambiguous` ones);",
              "- files that no reader takes, and those that `exclude` removes (graphe.toml).", ""]
    if skipped := data.get("skipped"):  # T-0155
        lines += ["## Skipped files", "", f"{len(skipped)} files a reader took but could not read, or local "
                  "extensions not run: what they define is no node, and `explain` says so for a name they hold.", ""]
        lines += [f"- {n} {reason}" for reason, n in Counter(skipped.values()).most_common()]
        lines += ["", *(f"- `{f}`: {reason}" for f, reason in skipped.items()), ""]
    if generated:
        lines += ["## Generated files", "", "Files a tool wrote (git's `linguist-generated`, or a known header); "
                  "repeated, they make the names they define ambiguous.", ""]
        lines += [f"- `{f}`: {n} ambiguous calls on its names" for f, n in generated]
        if exclude := _exclude_line(generated):
            lines += ["", f"To drop those whose names are ambiguous, in graphe.toml: `{exclude}`"]
        lines.append("")
    return "\n".join(lines)


# ---------- the page

def boxes(graph: nx.DiGraph) -> tuple[list[list], dict[str, int], list[list[int]]]:
    """T-0173: the page's boxes, [name, parent box (-1: the top), size in code nodes]: a folder's children are the first
    items of its cut, as `explain FOLDER/` lists them (the host's, `explain .`'s), a file's box a leaf; the tests and
    what is not code two leaves of the top, as `affected` names them. Each node's leaf box. The links summed, [box, box,
    count], between the two boxes of a level they cross, containment aside and none into the tests (`overview`'s);
    unlike `overview`, those to and from what is not code too (a document citing a function), the page showing its box."""
    sizes, tests = _code_sizes(graph)
    patterns = _test_patterns()
    out, leaf = [], {}

    def open_(under: str, above: int) -> None:
        area, parent, size = _sized(Counter({f: n for f, n in sizes.items() if f.startswith(under)}), under)
        root = _within(parent, size, None)[0]
        for item in _within(parent, size, None if root in area.values() else root):
            out.append([item, above, size[item]])
            if item.endswith("/"):
                open_(item, len(out) - 1)
            else:
                leaf[item] = len(out) - 1

    open_("", -1)
    files = {f: f for f in leaf}  # each code file its own leaf
    box = {}
    for n, d in graph.nodes(data=True):
        name = _area_of(d, files, patterns)
        if name not in leaf:  # the first node of the tests or of what is not code: their box
            out.append([name, -1, tests if name == TESTS else 0])
            leaf[name] = len(out) - 1
        box[n] = leaf[name]
    outside = leaf.get(NOT_CODE)
    if outside is not None:
        out[outside][2] = sum(b == outside for b in box.values())

    def chain(b: int) -> list[int]:
        return chain(out[b][1]) + [b] if b >= 0 else []

    chains, summed = {b: chain(b) for b in set(box.values())}, Counter()
    for s, t, d in graph.edges(data=True):
        if box[s] != box[t] and box[t] != leaf.get(TESTS) and _real(d["relations"]):
            a, b = chains[box[s]], chains[box[t]]
            # None: one box holds the other, no level where they cross (a node's box is a leaf, so not reached)
            i = next((i for i, (x, y) in enumerate(zip(a, b, strict=False)) if x != y), None)
            if i is not None:
                summed[a[i], b[i]] += 1
    return out, box, [[a, b, k] for (a, b), k in sorted(summed.items())]


def page(data: dict, graph: nx.DiGraph, touched: Set[str] = frozenset(), rev: str = "") -> str:
    nodes = data["nodes"]
    index = {n["id"]: i for i, n in enumerate(nodes)}
    out, box, summed = boxes(graph)
    compact = {
        "n": [[n["label"], n["source_file"], n["source_location"].lstrip("L"), n["community"], n["x"], n["y"],
               n["kind"], n["id"], box[n["id"]]] for n in nodes],
        "l": [[index[e["source"]], index[e["target"]], ",".join(e["relations"]), e["confidence"] == "EXTRACTED"]
              for e in data["links"]],
        "c": data["communities"], "t": data["built"], "k": data["commit"],
        "b": out, "s": summed, "x": sorted(index[n] for n in touched), "r": rev,
    }
    text = json.dumps(compact, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    return PAGE.replace("__DATA__", text)


PAGE = r"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Code graph</title>
<style>
:root{--bg:#f7f7f5;--text:#1d1d1b;--muted:#6b6b66;--panel:#ffffff;--border:#deded8;--link:rgba(60,60,60,.10);--pick:#d4572a}
@media (prefers-color-scheme:dark){:root{--bg:#161615;--text:#e8e8e3;--muted:#9a9a93;--panel:#1f1f1d;--border:#34342f;--link:rgba(220,220,210,.09);--pick:#f08a5d}}
*{box-sizing:border-box}html,body{margin:0;height:100%;background:var(--bg);color:var(--text);font:14px/1.4 system-ui,sans-serif}
#map{position:fixed;top:0;left:0;width:calc(100% - 340px);height:100%;cursor:grab;touch-action:none}#map.dragging{cursor:grabbing}
#side{position:fixed;top:0;right:0;bottom:0;width:340px;background:var(--panel);border-left:1px solid var(--border);display:flex;flex-direction:column;overflow-x:hidden}
#side header{padding:12px 14px;border-bottom:1px solid var(--border)}#side h1{font-size:15px;margin:0 0 6px}
#side input[type=search]{width:100%;padding:7px 9px;border:1px solid var(--border);border-radius:6px;background:var(--bg);color:var(--text);font:inherit}
#side label{display:block;margin-top:8px;color:var(--muted);font-size:12px}
#crumbs{margin:0 0 8px;font-size:13px;word-break:break-all}#crumbs a{cursor:pointer;color:var(--pick)}
#card{padding:12px 14px;overflow:auto;flex:1}#card h2{font-size:15px;margin:0 0 2px;word-break:break-all}
#card .where{color:var(--muted);font-size:12px;margin-bottom:10px;overflow-wrap:anywhere}#card h3{font-size:12px;text-transform:uppercase;letter-spacing:.04em;color:var(--muted);margin:14px 0 4px}
#card a{color:var(--text);text-decoration:none;display:block;padding:2px 0;border-bottom:1px dotted transparent;cursor:pointer;word-break:break-all}
#card a:hover{color:var(--pick)}#card .rel{color:var(--muted);font-size:11px}
@media (max-width:760px){#map{width:100%;height:55vh}#side{top:auto;height:45vh;width:100%;border-left:0;border-top:1px solid var(--border)}}
</style></head><body>
<canvas id="map"></canvas>
<aside id="side"><header><h1>Code graph</h1><nav id="crumbs"></nav><input id="search" type="search" list="names" placeholder="Search a function, a file…" autocomplete="off"><datalist id="names"></datalist>
<label><input id="contains" type="checkbox"> containment links (file → function)</label></header>
<div id="card"></div></aside>
<script id="data" type="application/json">__DATA__</script>
<script>
const D=JSON.parse(document.getElementById('data').textContent);
const N=D.n.map((n,i)=>({i,label:n[0],file:n[1],line:n[2],c:n[3],x:n[4],y:n[5],kind:n[6],id:n[7],b:n[8],outs:[],ins:[]}));
const L=D.l.map(l=>({s:l[0],t:l[1],rel:l[2],sure:l[3]}));
for(const l of L){N[l.s].outs.push(l);N[l.t].ins.push(l)}
for(const n of N){n.deg=n.outs.length+n.ins.length;n.r=1.2+Math.sqrt(n.deg)*0.45}
// T-0173: the areas as boxes (graphe explain .), a folder's opened to its own, a file's to its nodes; the links summed
// between two boxes of a level; a box lit when a node it holds is touched (graphe view --affected).
const B=D.b.map((b,i)=>({i,name:b[0],up:b[1],size:b[2],kids:[],lit:0})),tops=[];
for(const b of B)(b.up<0?tops:B[b.up].kids).push(b);
const S=D.s.map(s=>({a:B[s[0]],b:B[s[1]],k:s[2]}));
for(const i of D.x){N[i].hot=true;for(let b=N[i].b;b>=0;b=B[b].up)B[b].lit++}
const hue=c=>`hsl(${(c*137.508)%360},55%,52%)`;
const cv=document.getElementById('map'),cx=cv.getContext('2d');
let fit=1,view={x:0,y:0,z:1},picked=null,neighbours=new Set(),showContains=false,at=-1,hover=null,shown=[],inView=new Set();
const kids=()=>at<0?tops:B[at].kids,leafOpen=()=>at>=0&&!B[at].kids.length;
const short=b=>{const up=b.up<0?'':B[b.up].name;return b.name.startsWith(up)?b.name.slice(up.length):b.name};
function place(list){if(!list.length)return;const s=list.slice().sort((a,b)=>b.size-a.size||(a.name<b.name?-1:1)),side=b=>Math.max(Math.sqrt(b.size),Math.sqrt(s[0].size)*0.2,1);
const W=Math.max(side(s[0]),Math.sqrt(s.reduce((t,b)=>t+side(b)**2,0))*1.5),g=side(s[0])*0.08;let x=0,y=0,h=0;
for(const b of s){const w=side(b);if(x>0&&x+w>W){x=0;y+=h+g;h=0}b.x=x;b.y=y;b.w=w;x+=w+g;h=Math.max(h,w)}}
function resize(){const r=cv.getBoundingClientRect(),d=devicePixelRatio||1;cv.width=r.width*d;cv.height=r.height*d;cx.setTransform(d,0,0,d,0,0);draw()}
function frame(){let a=1e9,b=1e9,c=-1e9,e=-1e9;const grow=(x,y,w)=>{a=Math.min(a,x);b=Math.min(b,y);c=Math.max(c,x+w);e=Math.max(e,y+w)};
if(leafOpen())for(const n of shown)grow(n.px,n.py,0);else for(const k of kids())grow(k.x,k.y,k.w);
const r=cv.getBoundingClientRect(),m=leafOpen()?10:(c-a)*0.06;view.z=fit=Math.min(r.width/(c-a+m),r.height/(e-b+m));view.x=r.width/2-(a+c)/2*view.z;view.y=r.height/2-(b+e)/2*view.z}
const screen=n=>[n.px*view.z+view.x,n.py*view.z+view.y];
function color(v){return getComputedStyle(document.documentElement).getPropertyValue(v)}
function draw(){const r=cv.getBoundingClientRect();cx.clearRect(0,0,r.width,r.height);cx.globalAlpha=1;if(leafOpen())drawNodes(r);else drawBoxes()}
function drawBoxes(){const list=kids(),here=new Set(list),rect=b=>[b.x*view.z+view.x,b.y*view.z+view.y,b.w*view.z];
const mine=S.filter(s=>here.has(s.a)&&here.has(s.b)),most=Math.max(1,...mine.map(s=>s.k));
for(const b of list){const[x,y,w]=rect(b);cx.globalAlpha=b.lit?0.3:0.13;cx.fillStyle=b.lit?color('--pick'):hue(b.i);cx.fillRect(x,y,w,w)}
for(const s of mine){const on=hover&&(s.a===hover||s.b===hover),[x,y,w]=rect(s.a),[u,v,t]=rect(s.b);
cx.globalAlpha=hover&&!on?0.1:0.55;cx.strokeStyle=on?color('--pick'):color('--muted');cx.lineWidth=1+6*Math.sqrt(s.k/most);
cx.beginPath();cx.moveTo(x+w/2,y+w/2);cx.lineTo(u+t/2,v+t/2);cx.stroke()}
cx.globalAlpha=1;for(const b of list){const[x,y,w]=rect(b);cx.lineWidth=b===hover?2.5:b.lit?2:1;cx.strokeStyle=b.lit||b===hover?color('--pick'):color('--muted');cx.strokeRect(x,y,w,w);
cx.save();cx.beginPath();cx.rect(x,y,w,w);cx.clip();cx.fillStyle=color('--text');cx.font='600 12px system-ui';cx.fillText(short(b),x+6,y+16);
cx.font='11px system-ui';cx.fillStyle=color('--muted');cx.fillText(`${b.size} nodes${b.kids.length?' · '+b.kids.length+' areas':''}${b.lit?' · '+b.lit+' touched':''}`,x+6,y+30);cx.restore()}}
function drawNodes(r){const near=l=>inView.has(l.s)&&inView.has(l.t);
cx.lineWidth=1;cx.strokeStyle=color('--link');cx.beginPath();
for(const n of shown)for(const l of n.outs){if(!near(l)||(!showContains&&(l.rel==='contains'||l.rel==='method')))continue;const[a,b]=screen(N[l.s]),[c,d]=screen(N[l.t]);cx.moveTo(a,b);cx.lineTo(c,d)}cx.stroke();
if(picked){cx.strokeStyle=color('--pick');cx.lineWidth=1.5;cx.beginPath();for(const l of picked.outs.concat(picked.ins).filter(near)){const[a,b]=screen(N[l.s]),[c,d]=screen(N[l.t]);cx.moveTo(a,b);cx.lineTo(c,d)}cx.stroke()}
for(const n of shown){const[x,y]=screen(n);if(x<-20||y<-20||x>r.width+20||y>r.height+20)continue;const rr=Math.max(1.5,n.r*Math.sqrt(view.z));
cx.globalAlpha=picked&&!neighbours.has(n.i)&&n!==picked?0.25:1;cx.fillStyle=n===picked?color('--pick'):hue(n.c);cx.beginPath();cx.arc(x,y,rr,0,7);cx.fill();
if(n.hot){cx.strokeStyle=color('--pick');cx.lineWidth=2;cx.beginPath();cx.arc(x,y,rr+3,0,7);cx.stroke()}}
cx.globalAlpha=1;cx.fillStyle=color('--text');
// Labels that do not overlap: the most linked first.
const placed=[],free=(x,y,w)=>{for(const p of placed)if(x<p[2]&&x+w>p[0]&&y-11<p[3]&&y+3>p[1])return false;placed.push([x,y-11,x+w,y+3]);return true};
if(view.z>fit*2.5||shown.length<60){cx.font='12px system-ui';const seen=shown.filter(n=>{const[x,y]=screen(n);return x>0&&y>0&&x<r.width&&y<r.height&&(!picked||neighbours.has(n.i)||n===picked)});
seen.sort((a,b)=>(b===picked)-(a===picked)||b.deg-a.deg);for(const n of seen.slice(0,600)){const[x,y]=screen(n),w=cx.measureText(n.label).width;if(free(x+4,y-3,w))cx.fillText(n.label,x+4,y-3)}}
else{const centers={};for(const n of shown){const c=centers[n.c]||(centers[n.c]={x:0,y:0,k:0});c.x+=n.px;c.y+=n.py;c.k++}
cx.font='600 12px system-ui';for(const c of Object.keys(centers).sort((a,b)=>centers[b].k-centers[a].k)){const v=centers[c];const w=cx.measureText(D.c[c]).width,x=(v.x/v.k)*view.z+view.x-w/2,y=(v.y/v.k)*view.z+view.y;if(free(x,y,w))cx.fillText(D.c[c],x,y)}}}
function link(n){return `<a data-i="${n.i}">${esc(n.label)} <span class="rel">${esc(n.file)}${n.line?':'+n.line:''}</span></a>`}
function esc(s){return String(s).replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]))}
function group(list,end){const g={};for(const l of list){for(const r of l.rel.split(','))(g[r]=g[r]||[]).push(N[l[end]])}
return Object.keys(g).sort().map(r=>`<h3>${esc(r)} (${g[r].length})</h3>`+g[r].sort((a,b)=>a.label.localeCompare(b.label)).map(link).join('')).join('')}
const boxLink=(b,k)=>`<a data-b="${b.i}">${b.lit?'● ':''}${esc(short(b))} <span class="rel">${k===undefined?b.size+' nodes':k+' links'}</span></a>`;
function summary(){const hot=D.x.length?`<p class="where" style="color:var(--pick)">${D.x.length} nodes touched against ${esc(D.r)}: their areas lit.</p>`:'',
base=`<p class="where">${N.length} nodes, ${L.length} links. Built on ${esc(D.t)} (commit ${esc(D.k)}).</p>`,name=at<0?'The host':esc(B[at].name);
if(leafOpen())return `<h2>${name}</h2>${hot}<p class="where">${shown.length} nodes, laid out by community. Click: a node and its links. Backspace: up.</p>${base}`;
return `<h2>${name}</h2>${hot}<p class="where">Its areas, as graphe explain cuts them, and their links summed. Click: open a box. Backspace: up. Wheel: zoom. Drag: move.</p>${kids().map(b=>boxLink(b)).join('')}${base}`}
function boxCard(b){const outs=S.filter(s=>s.a===b).sort((p,q)=>q.k-p.k),ins=S.filter(s=>s.b===b).sort((p,q)=>q.k-p.k);
return `<h2>${esc(b.name)}</h2><div class="where">${b.size} nodes${b.lit?' · '+b.lit+' touched':''} · a click opens ${b.kids.length?'its '+b.kids.length+' areas':'its nodes'}</div>`+
`<h3 style="color:var(--text)">Links out (${outs.reduce((t,s)=>t+s.k,0)})</h3>${outs.map(s=>boxLink(s.b,s.k)).join('')||'<p class=where>none</p>'}`+
`<h3 style="color:var(--text)">Links in (${ins.reduce((t,s)=>t+s.k,0)})</h3>${ins.map(s=>boxLink(s.a,s.k)).join('')||'<p class=where>none</p>'}`}
function crumbs(){const path=[];for(let b=at;b>=0;b=B[b].up)path.unshift(B[b]);
document.getElementById('crumbs').innerHTML=['<a data-b="-1">host</a>'].concat(path.map(b=>`<a data-b="${b.i}">${esc(short(b))}</a>`)).join(' / ')}
function go(b){at=b;hover=null;picked=null;neighbours=new Set();
if(leafOpen()){shown=N.filter(n=>n.b===at);inView=new Set(shown.map(n=>n.i));gather(shown)}else{shown=[];inView=new Set();place(kids())}
crumbs();frame();pick(null)}
// A box's nodes by community: each community's as the layout placed them in its disc, the discs side by side.
function gather(nodes){const g={};for(const n of nodes)(g[n.c]=g[n.c]||[]).push(n);
const discs=Object.values(g).map(m=>{const x=m.reduce((t,n)=>t+n.x,0)/m.length,y=m.reduce((t,n)=>t+n.y,0)/m.length;
return{m,x,y,r:m.reduce((t,n)=>Math.max(t,Math.hypot(n.x-x,n.y-y)),2)}}).sort((a,b)=>b.r-a.r);
const W=Math.max(2*discs[0].r,Math.sqrt(discs.reduce((t,d)=>t+4*d.r*d.r,0))*1.3);let X=0,Y=0,H=0;
for(const d of discs){if(X>0&&X+2*d.r>W){X=0;Y+=H+4;H=0}for(const n of d.m){n.px=X+d.r+n.x-d.x;n.py=Y+d.r+n.y-d.y}X+=2*d.r+4;H=Math.max(H,2*d.r)}}
function pick(n,center){if(n&&n.b!==at)go(n.b);picked=n;neighbours=new Set();if(n){for(const l of n.outs)neighbours.add(l.t);for(const l of n.ins)neighbours.add(l.s)}
const f=document.getElementById('card');
if(!n){f.innerHTML=summary()}
else{f.innerHTML=`<h2>${esc(n.label)}</h2><div class="where">${esc(n.kind)} · ${esc(n.file)}${n.line?':'+n.line:''} · ${esc(D.c[n.c])}${n.hot?' · touched':''}<br>${esc(n.id)}</div><h3 style="color:var(--text)">What it calls</h3>${group(n.outs.filter(l=>l.rel!=='contains'&&l.rel!=='method'),'t')||'<p class=where>nothing</p>'}<h3 style="color:var(--text)">What calls it</h3>${group(n.ins.filter(l=>l.rel!=='contains'&&l.rel!=='method'),'s')||'<p class=where>nothing</p>'}`}
if(n&&center){const r=cv.getBoundingClientRect();view.z=Math.max(view.z,fit*6);view.x=r.width/2-n.px*view.z;view.y=r.height/2-n.py*view.z}draw()}
document.getElementById('side').addEventListener('click',e=>{const a=e.target.closest('a[data-i],a[data-b]');if(!a)return;if(a.dataset.i)pick(N[+a.dataset.i],true);else go(+a.dataset.b)});
const dl=document.getElementById('names');dl.innerHTML=N.map(n=>`<option value="${esc(n.label)} — ${esc(n.file)}">`).join('');
document.getElementById('search').addEventListener('change',e=>{const v=e.target.value.split(' — ');const n=N.find(n=>n.label===v[0]&&(!v[1]||n.file===v[1]))||N.find(n=>n.label.toLowerCase().includes(v[0].toLowerCase()));if(n)pick(n,true)});
document.getElementById('contains').addEventListener('change',e=>{showContains=e.target.checked;draw()});
addEventListener('keydown',e=>{if(e.target.tagName!=='INPUT'&&(e.key==='Backspace'||e.key==='Escape')&&at>=0)go(B[at].up)});
const boxAt=(px,py)=>kids().find(b=>{const x=b.x*view.z+view.x,y=b.y*view.z+view.y,w=b.w*view.z;return px>=x&&py>=y&&px<=x+w&&py<=y+w})||null;
let drag=null,moved=false;
cv.addEventListener('pointerdown',e=>{drag={x:e.clientX,y:e.clientY,vx:view.x,vy:view.y};moved=false;cv.classList.add('dragging');cv.setPointerCapture(e.pointerId)});
cv.addEventListener('pointermove',e=>{if(!drag){if(leafOpen())return;const r=cv.getBoundingClientRect(),b=boxAt(e.clientX-r.left,e.clientY-r.top);
if(b&&b!==hover){hover=b;document.getElementById('card').innerHTML=boxCard(b);draw()}return}
const dx=e.clientX-drag.x,dy=e.clientY-drag.y;if(Math.abs(dx)+Math.abs(dy)>3)moved=true;view.x=drag.vx+dx;view.y=drag.vy+dy;draw()});
cv.addEventListener('pointerup',e=>{cv.classList.remove('dragging');if(!moved){const r=cv.getBoundingClientRect(),px=e.clientX-r.left,py=e.clientY-r.top;
if(!leafOpen()){const b=boxAt(px,py);if(b)go(b.i)}
else{let m=null,dm=144;for(const n of shown){const[x,y]=screen(n),d=(x-px)**2+(y-py)**2;if(d<dm){dm=d;m=n}}pick(m,false)}}drag=null});
cv.addEventListener('wheel',e=>{e.preventDefault();const r=cv.getBoundingClientRect(),px=e.clientX-r.left,py=e.clientY-r.top,f=Math.exp(-e.deltaY*0.0015);
view.x=px-(px-view.x)*f;view.y=py-(py-view.y)*f;view.z*=f;draw()},{passive:false});
addEventListener('resize',()=>{resize();frame();draw()});resize();go(-1);
// graphe.html#<id> opens that node, in its box.
const anchor=()=>{const n=N.find(n=>n.id===decodeURIComponent(location.hash.slice(1)));if(n)pick(n,true)};addEventListener('hashchange',anchor);anchor();
</script></body></html>
"""


# ---------- the queries

def load(as_is: bool = False) -> nx.DiGraph:
    """The graph; rebuilt first if it is older than the host's code or than the tool."""
    data = None
    if not (as_is and JSON.exists()):
        # The sources first: outside a git repository, their one-line error comes before any rebuilding line (T-0069).
        listed = graphe_root.listing()  # the rebuild's too: one walk (T-0087)
        newest, listing = _state(listed)
        stale = not JSON.exists() or newest > JSON.stat().st_mtime
        data = None if stale else json.loads(JSON.read_bytes())
        if stale or data.get("listing") != listing:  # T-0153: a file renamed, deleted or copied with its old time
            print("(the graph is older than the code or the tool: rebuilding)", file=sys.stderr)
            build(quiet=True, listed=listed)
            data = None
    data = data or json.loads(JSON.read_bytes())
    # T-0074: a graph built before the counts per cause; an upgrade may not leave the tool's files newer than it
    if any(isinstance(v, int) for v in data.get("unattributed", {}).values()):
        build(quiet=True)
        data = json.loads(JSON.read_bytes())
    graph = nx.DiGraph(communities=data["communities"], unattributed=data.get("unattributed", {}),
                       skipped=data.get("skipped", {}))
    for n in data["nodes"]:
        graph.add_node(n["id"], **n)
    for e in data["links"]:
        graph.add_edge(e["source"], e["target"], **{k: v for k, v in e.items() if k not in ("source", "target")})
    return graph


def _bare(label: str) -> str:
    return label.removesuffix("()").lstrip(".")


def _preloads(root: Path = ROOT) -> dict[str, set[str]]:
    """The constants that preload a GDScript script, and that script:
    `const Outils = preload("res://menu/outils.gd")` -> godot/menu/outils.gd (godot.GODOT)."""
    pattern = re.compile(r'^const\s+(\w+)\s*=\s*preload\("res://([^"]+\.gd)"\)', re.M)
    alias: dict[str, set[str]] = defaultdict(set)
    for script in godot.scripts():
        for name, target in pattern.findall(script.read_bytes().decode("utf-8", "replace")):
            alias[name].add(godot.res(target))
    return alias


def find(graph: nx.DiGraph, text: str) -> list[str]:
    if text in graph:
        return [text]
    file, _, name = text.rpartition("::")
    found = []
    for n, d in graph.nodes(data=True):
        if file and not (d["source_file"].endswith(file) or file in d["source_file"]):
            continue
        if name in (d["name"], _bare(d["label"]), d["label"]) or d["name"].endswith("." + name) \
                or (d["kind"] == "file" and name == d["source_file"]):  # T-0016: a file as the answers print it
            found.append(n)
    if not found and not file and "." in name:
        # `Outils.aider`: Outils preloads godot/menu/outils.gd.
        head, _, member = name.partition(".")
        scripts = _preloads().get(head, set())
        found = [n for n, d in graph.nodes(data=True)
                 if d["source_file"] in scripts and member in (d["name"], _bare(d["label"]))]
        # T-0192: `generic.contribute`, as the code writes it: a file, else a folder (a Go package), then the name in it
        parts = name.split(".")
        for i, inside in itertools.product(range(1, len(parts)), (posixpath.splitext, posixpath.split)):
            if found:
                break
            module, member = "/" + "/".join(parts[:i]), ".".join(parts[i:])
            found = [n for n, d in graph.nodes(data=True)
                     if d["name"] == member and f"/{inside(d['source_file'])[0]}".endswith(module)]
    grouped = set(found)  # T-0157: a name designates the group of its overloads, not each of them too
    found = [n for n in found if graph.nodes[n]["kind"] != "overload" or not grouped & set(graph.predecessors(n))]
    exact = [n for n in found if graph.nodes[n]["name"] == name]  # a method's label is `.cle()`: not exact
    if file and len(exact) == 1:  # T-0016: in a file, `cle` is the variable, not `Gabarit.cle` too
        return exact
    return sorted(found)


def _one(graph: nx.DiGraph, text: str, found: list[str] | None = None) -> str | None:
    found = find(graph, text) if found is None else found
    if len(found) == 1:
        return found[0]
    if not found:
        print(f"no node for {text!r} - try: graphe search {text}")
        # T-0155: a name a skipped file holds may be defined there, which the graph cannot tell
        word = re.compile(rb"\b%s\b" % re.escape(re.split(r"::|\.", text)[-1].encode()))
        holding = [f for f in graph.graph.get("skipped", {}) if (ROOT / f).is_file() and word.search((ROOT / f).read_bytes())]
        if holding:
            print(f"  {len(holding)} file(s) a reader skipped hold it: {', '.join(holding[:5])}"
                  f"{' ...' if len(holding) > 5 else ''} (REPORT.md, Skipped files)")
    else:
        print(f"{text!r} designates {len(found)} nodes; pick one:")
        for n in found[:20]:  # each designation scans the graph: Django has 972 `__init__`
            print(f"  {_designation(graph, n)}  {_location(graph, n)}")
        if len(found) > 20:
            print(f"  ... and {len(found) - 20} more: narrow it by file::name")
    return None


def _designation(graph: nx.DiGraph, n: str) -> str:
    """T-0016: the shortest text that designates n alone, `Class.method` or `file::name`; else its id."""
    d = graph.nodes[n]
    for text in (d["name"], f"{d['source_file']}::{d['name']}", f"{d['source_file']}::{_bare(d['label'])}"):
        if find(graph, text) == [n]:
            return text
    return n


def _line(graph: nx.DiGraph, n: str) -> int:
    return int(graph.nodes[n]["source_location"].lstrip("L") or 0)


def _by_file(graph: nx.DiGraph, nodes, suffix: dict[str, str] | None = None) -> list[str]:
    """T-0016: nodes as the agent designates them next, one line per file (`file: Class.method:line, ...`); the
    kinds outside the code (tickets, values) by their name alone, on one line."""
    separate, _ = _communities_config()
    suffix = suffix or {}
    off, files = [], defaultdict(list)
    for n in sorted(nodes, key=lambda n: (graph.nodes[n]["source_file"], _line(graph, n), n)):
        d = graph.nodes[n]
        if d["kind"] in separate:
            # T-0095: an issue's ticket with its URL; a file's is designated by its identifier alone.
            url = f" ({d['source_file']})" if "://" in d["source_file"] else ""
            off.append(d["name"] + url + suffix.get(n, ""))
        else:
            files[d["source_file"]].append(("(file)" if d["kind"] == "file" else f"{d['name']}:{_line(graph, n)}")
                                           + suffix.get(n, ""))
    return ([", ".join(off)] if off else []) + [file if entries == ["(file)"] else f"{file}: {', '.join(entries)}"
                                                for file, entries in files.items()]


def _label(graph: nx.DiGraph, n: str) -> str:
    d = graph.nodes[n]
    return d["source_file"] if d["kind"] == "file" else f"{d['name']} ({_location(graph, n)})"


def path(graph: nx.DiGraph, a: str, b: str, undirected: bool) -> int:
    source, target = _one(graph, a), _one(graph, b)
    if source is None or target is None:
        return 2
    view = graph.to_undirected(as_view=True) if undirected else graph
    separate, _ = _communities_config()

    def weight(x: str, y: str, _d: dict) -> int:
        # T-0354: without the direction, a value or a ticket links everything
        # that writes it; it serves only for want of a path through the code.
        off_code = graph.nodes[x]["kind"] in separate or graph.nodes[y]["kind"] in separate
        return OFF_CODE_WEIGHT if undirected and off_code else 1

    try:
        steps = nx.shortest_path(view, source, target, weight=weight)
    except nx.NetworkXNoPath:
        print("no path" + ("" if undirected else " in the direction of the links (try --undirected)"))
        return 1
    print(f"{len(steps) - 1} step(s):")
    print(f"  {_label(graph, steps[0])}")
    for x, y in zip(steps, steps[1:], strict=False):
        direction, d = ("-->", graph[x][y]) if graph.has_edge(x, y) else ("<--", graph[y][x])
        sure = "" if d["confidence"] == "EXTRACTED" else " [by name]"
        print(f"    {direction} {','.join(d['relations'])}{sure}  {d['locations'][0]}")
        print(f"  {_label(graph, y)}")
    return 0


def source_text(graph: nx.DiGraph, n: str) -> str:
    """The node's lines, numbered; "" without a known extent."""
    d = graph.nodes[n]
    start, end = int(d["source_location"].lstrip("L") or 0), int(d.get("end", 0))
    if not end or not (ROOT / d["source_file"]).is_file():
        return ""
    lines = (ROOT / d["source_file"]).read_bytes().decode("utf-8", "replace").splitlines()
    return "\n".join(f"{i:5d}  {lines[i - 1]}" for i in range(start, min(end, len(lines)) + 1))


def view(graph: nx.DiGraph, x: str | None, rev: str = "") -> int:
    """T-0046: the page, on demand only: the build no longer pays for the layout. Its positions are those the build
    gave: the graph read back from graphe.json keeps the order of its nodes and links (T-0381). T-0173: the areas as
    boxes, those a change against `rev` touches lit."""
    n = _one(graph, x) if x else ""
    if n is None:
        return 2
    touched = _touched(graph, rev)[0] if rev else set()
    if rev and not touched:
        print(f"nothing touched against {rev} (in what the graph reads)")
    data = json.loads(JSON.read_bytes())
    positions = layout(graph, {m: d["community"] for m, d in graph.nodes(data=True)})
    for node in data["nodes"]:
        node["x"], node["y"] = positions[node["id"]]
    write(OUTPUT / "graphe.html", page(data, graph, touched, rev))
    webbrowser.open((OUTPUT / "graphe.html").resolve().as_uri() + (f"#{n}" if n else ""))
    return 0


def explain(graph: nx.DiGraph, x: str, all_: bool, code: bool = False) -> int:
    # T-0171: `.` or `FOLDER/` the areas; a bare `FOLDER` too, when no node bears that name (Go's `models` package)
    folder = posixpath.normpath(x.replace("\\", "/"))
    under = "" if folder == "." else folder + "/"
    found = None if x.endswith(("/", "\\")) or folder == "." else find(graph, x)
    if not found and any(d["source_file"].startswith(under) for _, d in graph.nodes(data=True)):
        print("\n".join(overview(graph, under)))
        return 0
    n = _one(graph, x, found)
    if n is None:
        return 2
    d = graph.nodes[n]
    end = f"-{d['end']}" if d.get("end") and d["end"] != int(d["source_location"].lstrip("L") or 0) else ""
    print(f"{d['label']}  [{d['kind']}]  {_location(graph, n)}{end}")
    print(f"  id: {n}")
    print(f"  community: {graph.graph['communities'][str(d['community'])]}")
    if d.get("notes"):
        print(f"  note: {d['notes'][:300]}")
    for text in d.get("texts", [])[:10]:
        print(f"  displays: {text}")
    if code:
        print("\n" + (source_text(graph, n) or "  (no known extent)"))
    limit = None if all_ else 25
    for title, pairs in (("what it calls", [(t, graph[n][t]) for t in graph.successors(n)]),
                         ("what calls it", [(s, graph[s][n]) for s in graph.predecessors(n)])):
        by_relation = defaultdict(list)
        for other, link in pairs:
            for r in link["relations"]:
                by_relation[r].append((other, link))
        print(f"\n{title}:" + ("" if by_relation else " nothing"))
        for r in sorted(by_relation):
            inferred = {other for other, link in by_relation[r] if link["confidence"] != "EXTRACTED"}
            every = len(inferred) == len(by_relation[r])  # the mark once, on the relation
            print(f"  {r} ({len(by_relation[r])})" + (" [by name]" if every else
                                                      f" [{len(inferred)} by name: ?]" if inferred else ""))
            shown = sorted(by_relation[r], key=lambda p: (graph.nodes[p[0]]["source_file"], _line(graph, p[0])))
            for line in _by_file(graph, [other for other, _ in shown[:limit]],
                                 {} if every else dict.fromkeys(inferred, "?")):
                print(f"    {line}")
            if limit and len(by_relation[r]) > limit:
                print(f"    ... and {len(by_relation[r]) - limit} more (--all)")
    _missed(graph, n)  # under "what calls it", the last
    return 0


def callers(graph: nx.DiGraph, x: str, depth: int) -> int:
    n = _one(graph, x)
    if n is None:
        return 2
    _callers(graph, n, depth)
    return 0


def _reached(graph: nx.DiGraph, n: str) -> list[str]:
    """n, and the declarations it overrides (T-0081): a call to `Shape.area` may run `Circle.area`; an overload's group,
    whose calls no arguments' count told apart, and a group's overloads (T-0157), not one that n calls (T-0214)."""
    overload = graph.nodes[n]["kind"] == "overload"
    return [n] + [d for _, d, relations in graph.out_edges(n, data="relations") if "overrides" in relations
                  or "contains" in relations and graph.nodes[d]["kind"] == "overload"] + \
        [g for g in graph.predecessors(n) if overload and "contains" in graph[g][n]["relations"]
         and graph.nodes[g]["kind"] in CALLABLE]


def _callers_of(graph: nx.DiGraph, y: str) -> list[str]:
    """What calls `y` one level up, through the declarations it overrides and its overload's group (`_reached`)."""
    reached = _reached(graph, y)
    own = {s for s in graph.predecessors(y) if "method" in graph[s][y]["relations"]} if len(reached) > 1 else set()
    above = _bases(graph, own)
    return [s for t in reached for s, _, link in graph.in_edges(t, data=True)  # no `graph[s][t]`: 5 million on efcore
            if not CALLS.isdisjoint(link["relations"]) and (t == y or _may_run(graph, link["contexts"], own, above))]


def _may_run(graph: nx.DiGraph, contexts: list[str], own: set[str], above: set[str]) -> bool:
    """T-0191: whether a call to an overridden method may run the override of a class (`own`; `above`, it and its
    bases): the Python reader says the classes it is sent `on`, one of `above` or a subclass of `own`, or that it runs
    its target alone (`exact`: `super().m()`)."""
    on = {c.removeprefix("on ") for c in contexts if c.startswith("on ")}
    return bool(on & above) or any(own & _bases(graph, {c}) for c in on) if on else "exact" not in contexts


def _bases(graph: nx.DiGraph, classes: set[str]) -> set[str]:
    """The classes and all their bases."""
    front = [c for c in classes if c in graph]
    found = set(front)
    while front:
        c = front.pop()
        front += [b for b in graph.successors(c) if "inherits" in graph[c][b]["relations"] and b not in found]
        found.update(front)
    return found


def _levels(graph: nx.DiGraph, start, depth: int):
    """What calls `start`, level by level, `depth` levels at most: each a list, each node on its first level only."""
    seen, front = set(start), list(start)
    for _ in range(depth):
        following = []
        for y in front:
            for s in _callers_of(graph, y):
                if s not in seen:
                    seen.add(s)
                    following.append(s)
        if not following:
            return
        yield following
        front = following


def _callers(graph: nx.DiGraph, n: str, depth: int) -> None:
    seen, front = {n}, [n]
    for level, following in enumerate(_levels(graph, [n], depth), 1):
        seen.update(following)
        # T-0075: a caller linked by name alone, marked as explain marks it: once on the level if every one is
        fronts = set(front)
        guessed = {s: "?" for s in following
                   if all(graph[s][y]["confidence"] != "EXTRACTED" for y in graph.successors(s) if y in fronts)}
        every = len(guessed) == len(following)
        print(f"level {level} ({len(following)})" + (" [by name]" if every else "") + ":")
        for line in _by_file(graph, following, {} if every else guessed):
            print(f"  {line}")
        front = following
    if len(seen) == 1:
        print("nothing calls it (in what the graph sees)")
    _missed(graph, n)


HUNK = re.compile(r"@@ -\d+(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")
# shortcut: a removed definition is seen by its keyword (Python, GDScript, JS functions, Go, Rust, Kotlin, Swift, PHP,
# Ruby); Java's, C#'s, C's and JS classes' methods have none and are not listed as removed; to parse the old file if an
# agent misses one. Its indentation: a method's, removed from its class.
DEFINITION = re.compile(r"^(\s*)(?:(?:export|default|pub(?:\(\w+\))?|async|static|private|public|protected|"
                        r"internal|open|override|suspend|data|final|abstract|sealed|class)\s+)*"
                        r"(?:def|func|function|fn|fun|class)\s+(?:\([^)]*\)\s*)?"
                        r"(?:self\.)?(\w+)")


def _git(*arguments: str) -> str:
    """Its output as git wrote it: in bytes, a lone `\\r` of the host's code stays inside its line."""
    r = subprocess.run(["git", "-c", "core.quotepath=false", *arguments], cwd=ROOT, capture_output=True)
    if r.returncode:
        error = r.stderr.decode("utf-8", "replace").strip().splitlines() or ["failed"]
        raise RuntimeError(f"git {arguments[0]}: {error[0]}")
    return r.stdout.decode("utf-8", "replace")


def _changes(rev: str) -> dict[str, list[tuple[int, list[str] | None, list[str]]]]:
    """The working tree against where it left `rev` (a branch's base: what the branch changes, not what `rev` did
    since), by file: each hunk's first new-side line, the lines it adds and those it removes; an untracked file, new
    as a whole, is one hunk whose added lines are None (to read)."""
    base = _git("merge-base", rev, "HEAD").strip()
    # shortcut: a path git C-quotes (a `"`, a `\`, a control character) matches no file; to unquote if a host has one.
    diff = _git("diff", "-U0", "--no-color", "--no-ext-diff", "--no-prefix", "--relative", base, "--")
    hunks = defaultdict(list)
    old = new = ""
    left = 0  # the lines of the current hunk still to read
    for line in diff.split("\n"):  # git ends each line with \n; splitlines() would split on a form feed too
        if left and line[:1] in ("+", "-"):
            left -= 1
            hunks[new or old][-1][1 if line[0] == "+" else 2].append(line[1:])
        elif line.startswith(("--- ", "+++ ")):
            path = line[4:].rstrip("\t")  # git ends a path that holds a space with a tab
            path = "" if path == "/dev/null" else path
            old, new = (path, new) if line[0] == "-" else (old, path)
        elif m := HUNK.match(line):
            left = int(m[1] or 1) + int(m[3] or 1)
            hunks[new or old].append((int(m[2]), [], []))
    for rel in filter(None, _git("ls-files", "-z", "--others", "--exclude-standard").split("\0")):
        hunks[rel].append((1, None, []))
    return hunks


# T-0125: a test, by default; `[tests]` of graphe.toml replaces either pattern (`files`, `names`). shortcut: by its path
# and name, not by an attribute (Rust's `#[test]`, Java's `@Test` on `shouldX`), nor a pytest fixture's injection (a
# test reaching the code through a fixture only is blind); to read them if a host's tests go unseen.
TEST_FILES = r"(^|/)(tests?|__tests__|spec)/|(^|/)test_[^/]*\.py$|_test\.(py|go)$|\.(test|spec)\.[jt]sx?$|(^|/)src/test/"
TEST_NAMES = r"^(test|Test)"
TEST_DEPTH = 4  # a test reaches the code through its helpers and fixtures
NO_CODE = ("file", "document", "ticket", "value")  # what a test reaching it does not test


def _test_patterns() -> tuple[re.Pattern, re.Pattern]:
    table = graphe_root.configuration().get("tests", {})
    table = table if isinstance(table, dict) else {"files": table}  # a bad table: named by `_pattern`'s error
    return (core._pattern(table.get("files", TEST_FILES), "[tests] files", None),
            core._pattern(table.get("names", TEST_NAMES), "[tests] names", None))


@functools.cache
def _in_tests(files: str, file: str) -> bool:
    """T-0217: asked of each node several times a build, answered once a file. `files`, a pattern's text: a compiled one
    is hashed anew each time."""
    return re.search(files, file) is not None


def _is_test(d: dict, files: re.Pattern, names: re.Pattern) -> bool:
    """gtest's `test` node; else a function at the top of its file, or a method, whose file and name say a test. A
    fixture in pytest's `conftest.py` is none (`test_db`)."""
    if d["kind"] == "test":
        return True
    named = d["kind"] == "method" or (d["kind"] == "function" and "." not in d["name"])
    return named and _in_tests(files.pattern, d["source_file"]) and not d["source_file"].endswith("conftest.py") and \
        bool(names.search(d["name"].rpartition(".")[2]))


def _host_tests(graph: nx.DiGraph) -> set[str]:
    files, names = _test_patterns()
    return {n for n, d in graph.nodes(data=True) if _is_test(d, files, names)}


def _back(graph: nx.DiGraph, start) -> set[str]:
    """`start` and what calls it, TEST_DEPTH levels: where the tests that reach it are."""
    return set(start).union(*_levels(graph, start, TEST_DEPTH))


def _tests(graph: nx.DiGraph, touched: set[str], listed: bool) -> None:
    """T-0125: the tests that reach a touched node by the graph's calls (by file if `listed`), a line to run them; and,
    when the change touches code outside the test files, how many of the host's tests reach none of it in the graph (a
    subprocess, a dynamic call): a change there never lists them."""
    files, _ = _test_patterns()
    tests = _host_tests(graph)
    if not tests:
        return
    reaching = sorted(_back(graph, touched) & tests, key=lambda n: (graph.nodes[n]["source_file"], _line(graph, n)))
    if reaching:
        print(f"tests ({len(reaching)}):")
        for line in _by_file(graph, reaching) if listed else ():
            print(f"  {line}")
        print(_run_tests(graph, reaching))

    def code(n: str) -> bool:
        return graph.nodes[n]["kind"] not in NO_CODE and not files.search(graph.nodes[n]["source_file"])

    if any(code(n) for n in touched):
        blind = len(tests - _back(graph, [n for n in graph if code(n)]))
        if blind:
            print(f"{blind} of the host's {len(tests)} tests reach no code outside the test files in the graph (a "
                  "subprocess, a dynamic call): a change there never lists them")


def _run_tests(graph: nx.DiGraph, tests: list[str]) -> str:
    """The command that runs them: pytest's node ids, `go test` by package folder, else none (T-0125). shortcut:
    Python and Go only, pytest's own runner (a host's, Django's `runtests.py`, takes the ids itself), a Go method (a
    testify suite's) left out, the folder from the repository's root (a nested go.mod's module runs from its own); to
    add a runner when a host needs it."""
    lines, go = [], defaultdict(list)
    py = []
    for n in tests:
        file, name = graph.nodes[n]["source_file"], graph.nodes[n]["name"]
        if file.endswith(".py"):
            py.append(f"{file}::{name.replace('.', '::')}")
        elif file.endswith(".go") and graph.nodes[n]["kind"] == "function":
            go[file.rpartition("/")[0] or "."].append(name)
    if py:
        lines.append("pytest " + " ".join(py))
    lines += [f"go test {'./' + folder if folder != '.' else '.'} -run '^({'|'.join(names)})$'"
              for folder, names in sorted(go.items())]
    return "\n".join(lines) or "(no runner known for these files: run them by hand)"


def _called(graph: nx.DiGraph, n: str) -> bool:
    """Something calls n, or calls of its name went unattributed: what `_callers` would print."""
    d = graph.nodes[n]
    return bool(_callers_of(graph, n)) or \
        (d["kind"] in (*CALLABLE, "overload") and core.called_name(d) in graph.graph["unattributed"])


def _innermost(bodies: list[tuple[int, int, str]], whole: str | None, line: int) -> str | None:
    """The innermost node whose body holds the line (a method, not its class); else the file's."""
    holding = [(e - s, n) for s, e, n in bodies if s <= line <= e]
    return min(holding)[1] if holding else whole


def _by_area(graph: nx.DiGraph, touched: set[str], depth: int) -> list[str]:
    """T-0172: a line per area (T-0171's, the host's cut) of the touched nodes, the largest first: how many, their
    callers `depth` levels up summed by the area they lie in, the tests that reach them; the test files and what is not
    code (documents, tickets) last, each a line of its own."""
    area, patterns = areas(graph), _test_patterns()
    tests = _host_tests(graph)

    def where(n: str) -> str:
        return _area_of(graph.nodes[n], area, patterns)

    groups, last = defaultdict(set), (TESTS, NOT_CODE)
    for n in touched:
        groups[where(n)].add(n)

    def many(n: int, word: str) -> str:
        return f"{n} {word}{'s' * (n != 1)}"

    lines = [f"touched {many(len(touched), 'node')}; by area, the nodes touched, their callers (--depth {depth}) by "
             "area, the tests that reach them. `--all` lists each node and its callers:"]
    for name, mine in sorted(groups.items(), key=lambda p: (last.index(p[0]) if p[0] in last else -1, -len(p[1]), p[0])):
        callers = set().union(*_levels(graph, mine, depth)) - touched
        lying = _ranked(Counter(where(c) for c in callers), SHOWN_LINKS)
        lines.append(f"- {name}: {many(len(mine), 'node')}; {many(len(callers), 'caller')}"
                     f"{': ' + lying if lying else ''}; {many(len(_back(graph, mine) & tests), 'test')}")
    return lines


def _touched(graph: nx.DiGraph, rev: str) -> tuple[set[str], dict[str, list[str]]]:
    """T-0075: the nodes the working tree's diff against `rev` touches, and by file the definitions it removes."""
    by_file = defaultdict(list)
    also = defaultdict(list)  # T-0102: file -> (line, node) of a body's block there, from another file (`also`)
    for n, d in graph.nodes(data=True):
        by_file[d["source_file"]].append(n)
        for place in d.get("also", ()):
            rel, line = place.rsplit(":L", 1)
            also[rel].append((int(line), n))
    touched, gone = set(), defaultdict(set)
    for file, hunks in _changes(rev).items():
        nodes = by_file.get(file, [])
        bodies = [(_line(graph, n), int(graph.nodes[n]["end"]), n) for n in nodes if graph.nodes[n].get("end")]
        if also[file] and (ROOT / file).is_file():  # a joined Rust `impl T`: its block is its class's, as in the core
            lines = (ROOT / file).read_bytes().decode("utf-8", "replace").splitlines()
            bodies += [(line, core.extent(lines, line), n) for line, n in also[file]]
        classes = [b for b in bodies if graph.nodes[b[2]]["kind"] == "class"]
        whole = next((n for n in nodes if graph.nodes[n]["kind"] == "file"), None)
        for start, added, removed in hunks:
            # a document's prose ("function of ...") defines nothing
            definitions = [] if file.endswith(".md") else [m for t in removed if (m := DEFINITION.match(t))]
            gone[file] |= {m[2] for m in definitions}
            if not nodes:  # a file the graph does not read, or no longer (deleted): its removed definitions only
                continue
            if added is None:  # untracked
                added = (ROOT / file).read_bytes().decode("utf-8", "replace").splitlines()
            kept = [start + i for i, text in enumerate(added) if text.strip()]  # a blank line touches nothing
            if kept:
                touched.update(_innermost(bodies, whole, line) for line in kept)
            elif definitions:  # a whole definition removed, after line `start`: from its class if it was indented
                touched.add(_innermost(classes, whole, start) if definitions[0][1] else whole)
            elif first := next((text for text in removed if text.strip()), ""):  # lines removed, after line `start`
                # from a body when indented (after one of its own lines), else from the top level
                touched.add(_innermost(bodies, whole, max(start, 1)) if first[0].isspace() else whole)
        gone[file] -= {graph.nodes[n]["name"].rsplit(".", 1)[-1] for n in nodes}  # edited, not removed
    touched.discard(None)
    moved = {graph.nodes[n]["name"].rsplit(".", 1)[-1] for n in touched}  # to another file
    return touched, {file: sorted(names - moved) for file, names in gone.items() if names - moved}


def affected(graph: nx.DiGraph, rev: str, depth: int, all_: bool = False) -> int:
    """T-0075: the nodes a diff touches, the definitions it removes, then the callers of each touched node; T-0172:
    summed by area first, the nodes and their callers one by one with `all_`."""
    touched, gone = _touched(graph, rev)
    if not touched and not gone:
        print(f"nothing touched against {rev} (in what the graph reads)")
        return 0
    if touched:
        print("\n".join(_by_area(graph, touched, depth)))
    if touched and all_:
        print(f"touched ({len(touched)}):")
        for line in _by_file(graph, touched):
            print(f"  {line}")
    if gone:
        print("removed (no longer in the graph):")
        for file, names in sorted(gone.items()):
            print(f"  {file}: {', '.join(names)}")
    _tests(graph, touched, all_)
    if not all_:
        return 0
    uncalled = {n for n in touched if not _called(graph, n)}
    for n in sorted(touched - uncalled, key=lambda n: (graph.nodes[n]["source_file"], _line(graph, n))):
        print(f"\n{_label(graph, n)}:")
        _callers(graph, n, depth)
    if uncalled:
        print("\nnothing calls these (in what the graph sees):")
        for line in _by_file(graph, uncalled):
            print(f"  {line}")
    return 0


def search_nodes(graph: nx.DiGraph, pattern: str) -> list[tuple[str, str]]:
    """(node, where): by the name first; then, if a displayed text contains it, a string literal equals it
    (T-0113, quotes or not), or a comment contains it, with what found it."""
    pattern = HEAD_WORDS.sub("", pattern.strip()).lower()
    literal = pattern.strip("\"'")
    by_name = sorted(n for n, d in graph.nodes(data=True)
                     if pattern in n.lower() or pattern in d["label"].lower() or pattern in d["name"].lower())
    seen = set(by_name)
    others = []
    for n, d in sorted(graph.nodes(data=True)):
        if n in seen:
            continue
        text = next((t for t in d.get("texts", []) if pattern in t.lower()), None)
        string = next((s for s in d.get("strings", []) if s.lower() == literal), None)
        if text is not None:
            others.append((n, f"displays \"{text[:60]}\""))
        elif string is not None:
            others.append((n, f"string \"{string}\""))
        elif pattern in d.get("notes", "").lower():
            others.append((n, "comment"))
    return [(n, "") for n in by_name] + others


def search(graph: nx.DiGraph, pattern: str) -> int:
    found = search_nodes(graph, pattern)
    shown = dict(found[:60])
    by_name = [n for n, where in shown.items() if not where]  # first, as search_nodes ranks them
    for line in _by_file(graph, by_name) + _by_file(graph, shown.keys() - set(by_name),
                                                    {n: f" ({where})" for n, where in shown.items()}):
        print(f"  {line}")
    print(f"{len(found)} node(s)" + (" (60 shown)" if len(found) > 60 else ""))
    return 0 if found else 1


def check() -> int:
    """The coverage of each contribution, read in its sites: the classification of the calls, the most frequent
    names of each verdict, then the alerts; a failure if there is an alert or a dangling link."""
    _, _, dangling, sites, generated, skipped = assemble(checking=True)
    alerts = 0
    for who, site_list in sites.items():
        verdicts = Counter(s["verdict"] for s in site_list if "verdict" in s)
        print(f"== {who}: {sum(verdicts.values())} sites classified {dict(verdicts.most_common())}")
        for verdict, n in verdicts.most_common():
            names = Counter(s["text"] for s in site_list if s.get("verdict") == verdict)
            print(f"  {verdict} ({n}): {dict(names.most_common(12))}")
        to_report = [s for s in site_list if "alert" in s]
        alerts += len(to_report)
        print(f"  alerts: {len(to_report)}")
        for s in to_report[:60]:
            print(f"    {s['file']}:{s['line']} {s['text']} ({s['alert']})")
        print()
    print(f"== Graph: {len(dangling)} dangling link(s)")
    for e in dangling[:20]:
        print("  ", e["source"], "->", e["target"], e["relation"], e["source_file"], e["source_location"])
    if generated:  # information, no alert (T-0079)
        print(f"\n== Generated files: {len(generated)}")
        for f, n in generated:
            print(f"  {f}: {n} ambiguous calls on its names")
        if exclude := _exclude_line(generated):
            print(f"  to drop those whose names are ambiguous, in graphe.toml: {exclude}")
    if skipped:  # information, no alert (T-0155)
        print(f"\n== Skipped files: {len(skipped)}")
        for f, reason in skipped.items():
            print(f"  {f}: {reason}")
    return 1 if alerts or dangling else 0


# ---------- the git hooks

def _git_path(name: str) -> Path:
    r = subprocess.run(["git", "rev-parse", "--git-path", name], cwd=ROOT, capture_output=True, text=True, check=True)
    path = Path(r.stdout.strip())
    return path if path.is_absolute() else ROOT / path


def _without_block(text: str) -> str:
    """The file as it was before `install`, to the byte: the block is an exact addition."""
    for opening, closing in BLOCKS:
        start = text.find("\n" + opening)
        end = text.find(closing, start)
        if start >= 0 and end >= 0:
            # Up to the end of the line that closes the block, LF or CRLF (an editor may have converted the hook): a
            # recognised block is never doubled.
            text = text[:start] + text[end:].partition("\n")[2]
    return text


def _ignore(name: str, file: Path) -> None:
    """Adds a path of the host's root to an ignore file, unless git already ignores it (in whatever form)."""
    if subprocess.run(["git", "check-ignore", "-q", name], cwd=ROOT).returncode == 0:
        return
    file.parent.mkdir(parents=True, exist_ok=True)
    text = file.read_bytes() if file.exists() else b""  # in bytes: a .gitignore outside UTF-8 stays intact
    file.write_bytes(text + (b"\n" if text and not text.endswith(b"\n") else b"") + f"/{name}\n".encode())
    print(f"  {file.name}: /{name} added")


def _instruct(remove: bool) -> None:
    """Sets (or removes) the block that has Claude Code query the graph, in the developer's own CLAUDE.local.md, out
    of git: a colleague without graphe is told nothing (T-0189)."""
    file = ROOT / INSTRUCTIONS
    # surrogateescape: a file outside UTF-8 stays intact
    earlier = file.read_bytes().decode("utf-8", "surrogateescape") if file.exists() else ""
    text = _without_block(earlier)
    if remove:
        if text == earlier:
            return
        if not text.strip():
            file.unlink()
            print(f"  {INSTRUCTIONS}: removed")
            return
    else:
        opening, closing = BLOCKS[2]
        text += f"\n{opening} (graphe install) -->\n{INSTRUCTION}\n{closing} -->\n"
    file.write_bytes(text.encode("utf-8", "surrogateescape"))
    print(f"  {INSTRUCTIONS}: {'block removed' if remove else 'set'}")


def install(remove: bool = False) -> int:
    """Sets (or removes) the block that rebuilds the graph in each hook; a
    hook already there keeps what it did. Then CLAUDE.local.md's."""
    folder = _git_path("hooks")
    folder.mkdir(parents=True, exist_ok=True)
    # shortcut: `graphe` must be in the PATH of git's shell, else the hook fails silently (the next query rebuilds
    # anyway); an absolute path if a git client does not inherit the PATH.
    block = f"\n{BLOCKS[0][0]} (graphe install)\ngraphe build --quiet >/dev/null 2>&1 &\n{BLOCKS[0][1]}\n"
    for name in HOOKS:
        hook = folder / name
        text = _without_block(hook.read_bytes().decode("utf-8") if hook.exists() else "#!/bin/sh\n")
        if not remove:
            text += block
        # shortcut: a host hook reduced to `#!/bin/sh` is deleted like those install created; to tell apart if a
        # host keeps one.
        if remove and text.strip() in ("", "#!/bin/sh"):
            hook.unlink(missing_ok=True)
            print(f"  {name}: removed")
            continue
        hook.write_bytes(text.encode("utf-8"))
        hook.chmod(0o755)
        print(f"  {name}: {'block removed' if remove else 'set'} ({hook})")
    _instruct(remove)
    if not remove:
        _ignore(f"{OUTPUT.name}/", ROOT / ".gitignore")
        _ignore(INSTRUCTIONS, _git_path("info/exclude"))  # this clone's alone, like the hooks
        issues.choose(ROOT)  # T-0095: the repository of the tickets, when the remotes name several
    return 0


def _option(arguments: list[str], name: str, default: int) -> int:
    return int(arguments[arguments.index(name) + 1]) if name in arguments else default


FLAGS = {"--quiet", "--undirected", "--all", "--source", "--depth", "--remove", "--affected"}


def main(arguments: list[str] | None = None) -> int:
    """The `graphe` command. An expected error (a RuntimeError: not a git repository, an extension not found, an
    incomplete node) prints one line, `graphe: <message>`; a real bug keeps its traceback (T-0065)."""
    try:
        return _command(sys.argv[1:] if arguments is None else arguments)
    except RuntimeError as e:
        print(f"graphe: {e}", file=sys.stderr)
        return 1


def _command(arguments: list[str]) -> int:
    # Read by another program (an agent, a pipe), cp1252 printed « D?fi ».
    if not sys.stdout.isatty():
        sys.stdout.reconfigure(encoding="utf-8")
    command, rest = (arguments[0], arguments[1:]) if arguments else ("", [])
    if command in ("-h", "--help"):
        print(__doc__)
        return 0
    # An unknown flag ran the command: `install --help` installed the hooks.
    unknown = [a for a in rest if a == "-h" or (a.startswith("--") and a not in FLAGS)]
    if unknown:
        print(__doc__)
        return 0 if set(unknown) <= {"-h", "--help"} else 2
    positionals = [a for i, a in enumerate(rest) if not a.startswith("--")
                   and not (i and rest[i - 1] == "--depth")]
    if command == "build":
        try:
            return build(quiet="--quiet" in rest)
        except Exception:
            if "--quiet" not in rest:
                raise
            import traceback  # noqa: PLC0415 - the error path only
            OUTPUT.mkdir(exist_ok=True)
            (OUTPUT / "error.txt").write_bytes(traceback.format_exc().encode("utf-8"))
            return 1
    if command == "check":
        return check()
    if command == "hook" and not rest:
        return hook()
    if command == "install":
        return install(remove="--remove" in rest)
    if command == "trust" and not rest:
        return trust()
    if command == "path" and len(positionals) == 2:
        return path(load(), *positionals, undirected="--undirected" in rest)
    if command == "explain" and len(positionals) == 1:
        return explain(load(), positionals[0], all_="--all" in rest, code="--source" in rest)
    if command == "callers" and len(positionals) == 1:
        return callers(load(), positionals[0], _option(rest, "--depth", 2))
    if command == "affected" and len(positionals) <= 1:
        return affected(load(), positionals[0] if positionals else "HEAD", _option(rest, "--depth", 1),
                        all_="--all" in rest)
    if command == "diff" and len(positionals) in (1, 2):
        from graphe.diff import diff  # noqa: PLC0415 - it imports this module
        return diff(positionals[0], positionals[1] if len(positionals) == 2 else None, all_="--all" in rest)
    if command == "search" and len(positionals) == 1:
        return search(load(), positionals[0])
    if command == "view" and len(positionals) <= 1:
        if "--affected" in rest:
            return view(load(), None, positionals[0] if positionals else "HEAD")
        return view(load(), positionals[0] if positionals else None)
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

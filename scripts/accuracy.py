"""The accuracy benchmark (T-0160, T-0168): precision and recall of a host's `calls`.

    uv run python scripts/accuracy.py draw [HOST ...] [--n 96] [--seed 168]
    uv run python scripts/accuracy.py label [HOST ...] [--batch 8] [--jobs 4]
    uv run python scripts/accuracy.py score [HOST ...] [--graphs DIR]

`draw` finds the call expressions of a host's files (Python's `ast`, tree-sitter's Go, Java, Rust and Kotlin grammars, none of
graphe's readers, so a call a reader misses can be drawn) and draws N at random into `tests/accuracy/<host>.jsonl`.
`label` asks an agent, graphe out of its reach, the definition each site really reaches (`tests/accuracy/prompt.md`):
`claude -p` in a fresh, empty `CLAUDE_CONFIG_DIR` (only the credentials copied in), in the host's clone, its tools
Read, Grep and Glob, the host's `graphe/` folder denied. `score` maps each label to the graph's node by its range and
gives precision and recall per confidence, `INFERRED` split by narrowing and unique name, `dynamic` sites apart.
A site is a call expression of the grammar: Python's `ast.Call` (a class called too, which graphe links by `uses`),
Go's `call_expression`, Java's `method_invocation` (`new C()` and `super()` are constructions, graphe's `references`),
Rust's `call_expression` (`f(x)`, `a::b::f(x)`, `f::<T>(x)`, `x.f()`; a tuple struct or variant built, `Foo(x)`, too).
shortcut: Go's `F[T](x)` parses as a conversion and is not drawn; to draw it if a grammar tells it apart.
shortcut: Rust's macro invocation `m!(..)` is not drawn, nor a call in its arguments or in an item it wraps
(`cfg_rt! { .. }`): the grammar keeps them as tokens; to draw them if a reader expands macros. Its `break (a, b)`
and `m! {..} (a, b)` parse as calls, drawn with no callee (3 of tokio's 37513, none drawn): kept, as skipping them
would change the population and so tokio's draw; to skip them at the next host's draw.
Kotlin's `call_expression`: `f(x)`, `f { .. }`, `f(x) { .. }` (one site), `x.f()`, `x?.f()`, `x.f<T>()`, `Foo(x)`
(a constructor called).
shortcut: a Kotlin file the grammar does not parse draws no site (ktor: 84 of 2483 files, 3650 call expressions); a
bare generic call with arguments, `f<T>(x)`, `x.f<T>(x)`, `f<T> { .. }`, parses as two comparisons, `(f < T) > (x)`,
and is not drawn (ktor: 957, beside 98545 sites drawn from); to draw them if the grammar reads them.
The hosts are the clones of `scripts/sample_hosts.py` (`hosts` beside this repository), at their pinned commit.
Not in CI: the hosts are outside the repository.
"""

from __future__ import annotations

import argparse
import ast
import json
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import tree_sitter
import tree_sitter_go
import tree_sitter_java
import tree_sitter_kotlin
import tree_sitter_rust

PARSERS = {"go": tree_sitter.Parser(tree_sitter.Language(tree_sitter_go.language())),
           "java": tree_sitter.Parser(tree_sitter.Language(tree_sitter_java.language())),
           "kt": tree_sitter.Parser(tree_sitter.Language(tree_sitter_kotlin.language())),
           "rs": tree_sitter.Parser(tree_sitter.Language(tree_sitter_rust.language()))}
LANGUAGES = {"django": ".py", "gitea": ".go", "guava": ".java", "tokio": ".rs", "ktor": ".kt"}
REPO = Path(__file__).resolve().parent.parent
HERE = REPO / "tests" / "accuracy"
PROMPT = HERE / "prompt.md"


def calls_in(rel: str, text: str) -> list[dict]:
    """The call expressions of one file: {file, line, col, callee, text}, at the line and column of the callee's
    name, `start` the call's own first line when it is another (a chain over lines); [] if it does not parse."""
    sites = []
    lines = text.split("\n")
    if not rel.endswith(".py"):
        tree = PARSERS[rel.rpartition(".")[2]].parse(text.encode("utf-8"))
        if rel.endswith(".kt") and tree.root_node.has_error:
            return []
        stack = [tree.root_node]
        while stack:
            node = stack.pop()
            stack.extend(node.children)
            if node.type == "call_expression" and rel.endswith(".kt"):  # Kotlin's grammar names no fields
                function, *rest = node.named_children
                if function.type == "call_expression" and [r.type for r in rest] == ["annotated_lambda"]:
                    continue  # `f(x) { .. }`: the trailing lambda of the call within, one site
                last = function.children[-1] if function.type == "navigation_expression" else function
                name = last if last.type == "identifier" else None
            elif node.type == "call_expression":  # Go, Rust
                function = node.child_by_field_name("function")
                if function.type == "generic_function":  # Rust's `f::<T>(x)`, `x.f::<T>()`
                    function = function.child_by_field_name("function")
                name = function.child_by_field_name("field") if function.type in (
                    "selector_expression", "field_expression") else \
                    function.child_by_field_name("name") if function.type == "scoped_identifier" else \
                    function if function.type == "identifier" else None
            elif node.type == "method_invocation":  # Java; `new C()` and `super()` are constructions, not calls
                name = node.child_by_field_name("name")
            else:
                continue
            at = (name or node).start_point
            sites.append(_site(rel, at.row + 1, _column(lines[at.row], at.column), name.text.decode() if name else "",
                               node.start_point.row + 1, lines))
        return sites
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError):
        return []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        if isinstance(func, ast.Attribute):
            line, col, callee = func.end_lineno, func.end_col_offset - len(func.attr.encode()), func.attr
        elif isinstance(func, ast.Name):
            line, col, callee = func.lineno, func.col_offset, func.id
        else:
            line, col, callee = node.lineno, node.col_offset, ""
        sites.append(_site(rel, line, _column(lines[line - 1], col), callee, node.lineno, lines))
    return sites


def _column(line: str, byte: int) -> int:
    """A column in UTF-8 bytes (tree-sitter's, `ast`'s), in characters."""
    return len(line.encode("utf-8")[:byte].decode("utf-8", "replace"))


def _site(rel: str, line: int, col: int, callee: str, start: int, lines: list[str]) -> dict:
    site = {"file": rel, "line": line, "col": col + 1, "callee": callee, "text": lines[line - 1].strip()[:160]}
    if start != line:
        site["start"] = start
    return site


def site_id(site: dict) -> str:
    return f"{site['file']}:{site['line']}:{site['col']}"


TARGET = re.compile(r"[^:\s]+:\d+|outside|dynamic")
NEEDED = {"name", "type", "inheritance", "framework", "other"}


def answer(reply: str) -> dict[str, dict]:
    """A labeller's reply: its last ```json block, an array of {site, target, reason, needed}, by site; {} if it
    is malformed, an entry if its target is neither `file:line`, `outside` nor `dynamic`."""
    blocks = re.findall(r"```json\s*(.*?)```", reply, re.S)
    try:
        given = json.loads(blocks[-1]) if blocks else []
    except json.JSONDecodeError:
        return {}
    return {a["site"]: {"target": a["target"], "reason": a.get("reason", ""), "needed": a.get("needed", "other")}
            for a in given if isinstance(a, dict) and isinstance(a.get("site"), str)
            and isinstance(a.get("target"), str) and TARGET.fullmatch(a["target"])}


CALLS = {"calls", "uses"}  # Python's `C()` is a `uses` link (instantiates): a call expression all the same
CALLABLE = {"function", "method", "abstract"}  # one per name and file: an overloaded group, not its overloads


def _range(node: dict) -> tuple[int, int]:
    start = int(node["source_location"][1:])
    return start, node.get("end", start)


def score(graph: dict, sites: list[dict]) -> dict:
    """Precision and recall of the graph's calls at labelled sites (T-0160): a link drawn from a site is right when
    its target is in the labelled file and bears the name of the innermost node holding the labelled line (an
    overloaded group holds each overload); `dynamic` sites in neither measure. `INFERRED` is split by its target's name: borne by one callable
    of its language, a unique name gave it; by several, the reader's narrowing chose it.
    shortcut: a link merged from several sites keeps its first site's confidence (core's `_add_link`); to carry
    one per location if a host's pairs mix both."""
    nodes = {n["id"]: n for n in graph["nodes"]}
    in_file = defaultdict(list)
    for n in graph["nodes"]:
        if n["kind"] != "file":
            in_file[n["source_file"]].append(n)
    bearers = Counter((n["source_file"].rpartition(".")[2], _bare(n["name"])) for n in graph["nodes"]
                      if n["kind"] in CALLABLE)
    at = defaultdict(list)  # "file:line" -> the call links drawn there
    for link in graph["links"]:
        # Kotlin's `Foo(x)` is a `references` link to its class (T-0185: django, gitea, guava and tokio score
        # identically with it); a function's `references` is a value passed, not called
        if CALLS & set(link["relations"]) or "references" in link["relations"] and \
                nodes[link["target"]]["kind"] == "class":
            for location in link["locations"]:
                at[location].append(link)

    def labelled(target: str) -> dict | None:
        rel, _, line = target.rpartition(":")
        holding = [n for n in in_file[rel] if _range(n)[0] <= int(line) <= _range(n)[1]]
        return min(holding, key=lambda n: (_range(n)[1] - _range(n)[0], -_range(n)[0]), default=None)

    counts = Counter()
    right, drawn = Counter(), Counter()  # per confidence (and INFERRED's halves)
    reached = Counter()
    wrong = []
    for site in sites:
        counts["drawn"] += 1
        target = site.get("target")
        if target is None:
            continue
        counts["labelled"] += 1
        if target == "dynamic":
            counts["dynamic"] += 1
            continue
        node = None
        if target == "outside":
            counts["outside"] += 1
        else:
            counts["in-host"] += 1
            node = labelled(target)
            counts["no node"] += node is None
        # shortcut: a link's location has no column, so a site's links are those of its lines whose target bears its
        # callee's name: an aliased import's link (`bar()` -> `foo`) would count missed, a wrongly named one go unseen.
        # On T-0168's graphs it drops 53 links: 52 another call's on the line, 1 a class passed as an argument
        # (`references`); no labelled target bears another name than its callee. A same-named call on the line
        # (`a.get(b.get(k))`) lends the site its links: 9 sites have one, none linked (5 missed, 4 outside). To match
        # by column if links carry one.
        links = [x for line in range(site.get("start", site["line"]), site["line"] + 1)
                 for x in at[f"{site['file']}:{line}"] if _bare(nodes[x["target"]]["name"]) == site["callee"]]
        false = hit = False
        for x in links:
            confidence = x["confidence"]
            halves = [confidence]
            if confidence == "INFERRED":
                name = nodes[x["target"]]["name"]
                halves.append("INFERRED by narrowing" if bearers[(site["file"].rpartition(".")[2], _bare(name))] > 1
                              else "INFERRED by a unique name")
            linked = nodes[x["target"]]
            ok = node is not None and (linked["source_file"], linked["name"]) == (node["source_file"], node["name"])
            for half in ["all", *halves]:
                drawn[half] += 1
                right[half] += ok
            if ok and not hit:
                reached[confidence] += 1
            hit, false = hit or ok, false or not ok
        if false or target != "outside" and not hit:
            wrong.append(site | {"why": "false" if false else "missed",
                                 "linked": sorted({nodes[x["target"]]["name"] for x in links})})
    in_host = counts["in-host"]
    return {"sites": {k: counts[k] for k in ("drawn", "labelled", "in-host", "outside", "dynamic", "no node")},
            "precision": {k: (right[k], drawn[k]) for k in ("all", "EXTRACTED", "INFERRED", "INFERRED by narrowing",
                                                             "INFERRED by a unique name")},
            "recall": {"all": (sum(reached.values()), in_host), "EXTRACTED": (reached["EXTRACTED"], in_host),
                       "INFERRED": (reached["INFERRED"], in_host)},
            "wrong": wrong}


def _bare(name: str) -> str:
    return name.rpartition(".")[2]


def draw(root: Path, suffix: str, n: int, seed: int) -> list[dict]:
    """N call sites drawn at random, uniformly over the sites of the host's tracked files of the suffix."""
    listed = subprocess.run(["git", "ls-files", "-z", "--", f"*{suffix}"], cwd=root, capture_output=True,
                            check=True).stdout.decode("utf-8").split("\0")
    sites = [s for rel in sorted(r for r in listed if r)
             for s in calls_in(rel, (root / rel).read_bytes().decode("utf-8", "replace"))]
    return sorted(random.Random(seed).sample(sites, n), key=lambda s: (s["file"], s["line"], s["col"]))


def read(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def write(path: Path, sites: list[dict]) -> None:
    path.write_text("".join(json.dumps(s, ensure_ascii=False) + "\n" for s in sites), encoding="utf-8")


def ask(root: Path, config: Path, sites: list[dict]) -> tuple[dict[str, dict], float]:
    """One labeller's run over a batch: its answer by site, and its cost in dollars."""
    prompt = PROMPT.read_text(encoding="utf-8") + "".join(
        f"\n- `{site_id(s)}`, callee `{s['callee'] or '(an expression)'}`: `{s['text']}`" for s in sites)
    done = subprocess.run(
        ["claude", "-p", "--output-format", "json", "--tools", "Read", "Grep", "Glob", "--strict-mcp-config",
         "--no-session-persistence", "--settings", json.dumps({"permissions": {"deny": [
             "Read(./graphe/**)", "Grep(./graphe/**)", "Glob(./graphe/**)"]}})],
        input=prompt, cwd=root, capture_output=True, text=True, encoding="utf-8",
        env=os.environ | {"CLAUDE_CONFIG_DIR": str(config)})
    try:
        reply = json.loads(done.stdout)
    except json.JSONDecodeError:
        print(f"the labeller failed: {done.stderr.strip()[:300]}", file=sys.stderr, flush=True)
        return {}, 0.0
    return answer(reply.get("result", "")), reply.get("total_cost_usd", 0.0)


def label(root: Path, path: Path, batch: int, jobs: int) -> float:
    """Labels the sites of `path` not yet labelled, `batch` per run, `jobs` runs at once, in a fresh, empty
    `CLAUDE_CONFIG_DIR` (the credentials only), written back after each run; the runs' cost in dollars."""
    sites = read(path)
    todo = [s for s in sites if s.get("target") is None]
    batches = [todo[i:i + batch] for i in range(0, len(todo), batch)]
    cost = 0.0
    with tempfile.TemporaryDirectory() as config:
        shutil.copyfile(Path.home() / ".claude" / ".credentials.json", Path(config) / ".credentials.json")
        with ThreadPoolExecutor(jobs) as pool:
            for given, spent in pool.map(lambda b: ask(root, Path(config), b), batches):  # back in this thread
                cost += spent
                for s in sites:
                    s.update(given.get(site_id(s), {}))
                write(path, sites)
                print(f"{path.stem}: {sum(s.get('target') is not None for s in sites)}/{len(sites)} labelled, "
                      f"${cost:.2f}", flush=True)
    return cost


def _share(pair: tuple[int, int]) -> str:
    right, total = pair
    return f"{100 * right / total:.0f}% ({right}/{total})" if total else "- (0/0)"


def report(host: str, s: dict) -> str:
    sites = s["sites"]
    lines = [f"{host}: {sites['drawn']} sites, {sites['labelled']} labelled: {sites['in-host']} in the host "
             f"({sites['no node']} at no node), {sites['outside']} outside, {sites['dynamic']} dynamic "
             f"({_share((sites['dynamic'], sites['labelled']))} of the labelled)"]
    lines += [f"  precision {k}: {_share(v)}" for k, v in s["precision"].items()]
    lines += [f"  recall {k}: {_share(v)}" for k, v in s["recall"].items()]
    lines += [f"  {w['why']} {site_id(w)} `{w['callee']}` -> {w['target']} ({w.get('needed')}), linked "
              f"{', '.join(w['linked']) or 'nothing'}: {w.get('reason', '')}" for w in s["wrong"]]
    return "\n".join(lines)


def main(arguments: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("command", choices=("draw", "label", "score"))
    parser.add_argument("names", nargs="*", metavar="HOST", help=f"default: {', '.join(LANGUAGES)}")
    parser.add_argument("--into", type=Path, default=REPO.parent / "hosts", help="where the hosts are cloned")
    parser.add_argument("--graphs", type=Path, help="score DIR/<host>.json, not the host's own graph")
    parser.add_argument("--n", type=int, default=96)
    parser.add_argument("--seed", type=int, default=168)
    parser.add_argument("--batch", type=int, default=8)
    parser.add_argument("--jobs", type=int, default=4)
    given = parser.parse_args(arguments)
    unknown = set(given.names) - set(LANGUAGES)
    if unknown:
        parser.error(f"no language for {', '.join(sorted(unknown))}")
    for host in given.names or LANGUAGES:
        path = HERE / f"{host}.jsonl"
        if given.command == "draw":
            if path.exists():
                parser.error(f"{path} exists: its labels would be lost")
            write(path, [s | {"target": None, "reason": None, "needed": None, "audited": False}
                         for s in draw(given.into / host, LANGUAGES[host], given.n, given.seed)])
        elif given.command == "label":
            print(f"{host}: ${label(given.into / host, path, given.batch, given.jobs):.2f}", flush=True)
        else:
            graph = given.graphs / f"{host}.json" if given.graphs else given.into / host / "graphe" / "graphe.json"
            print(report(host, score(json.loads(graph.read_text(encoding="utf-8")), read(path))), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())

"""T-0220, `graphe diff REV [REV2]`: the dependencies between areas (GLOSSARY.md) that appear or disappear between two versions.

Both versions are read by this graphe, not from a graph kept since: a reader improved meanwhile would make appear what
the code had already. Each is read in a process of its own (the root is fixed at import) by this module's `__main__`,
with the newer version's graphe.toml and local extensions (GRAPHE_CONFIGURED), then cut into the same areas: an area
that grew past AREA_SHARE and opened would lose all its dependencies. A revision is extracted into a temporary
folder: the host's working tree, graph and hooks are left alone.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from graphe import cli, issues
from graphe import root as graphe_root
from graphe.root import OUTPUT, ROOT

SHOWN = 3  # the links shown under a dependency, the sure ones first; all with --all
ENGINE_API = "extension_api.json"  # godot.py's cache


def _extract(commit: str, to: Path) -> Path:
    """The host at `commit`, in `to`: a repository of its own (the readers ask git for the files) that borrows the
    host's objects, so a shallow clone or a worktree will do. No git-lfs download: a pointer is no code."""
    # shortcut: a partial clone's missing objects are not fetched, git's error stops the command; to fetch them from
    # the host first if one is used.
    objects = (ROOT / cli._git("rev-parse", "--git-path", "objects").strip()).resolve()
    under = cli._git("rev-parse", "--show-prefix").strip()  # GRAPHE_ROOT may be a folder of its repository
    cli._git("init", "-q", f"--object-format={cli._git('rev-parse', '--show-object-format').strip()}", str(to))
    (to / ".git/objects/info").mkdir(exist_ok=True)
    (to / ".git/objects/info/alternates").write_bytes(f"{objects.as_posix()}\n".encode())
    cli._git(f"--git-dir={to / '.git'}", f"--work-tree={to}", "-c", "core.longpaths=true", "-c", "filter.lfs.smudge=",
             "-c", "filter.lfs.process=", "-c", "filter.lfs.required=false", "read-tree", "--reset", "-u",
             f"{commit}:{under}")
    longest = max(graphe_root.listing(to), key=len)
    if longest and not os.path.lexists(to / longest):  # Windows' 260 characters: a file unseen would be a false loss
        raise RuntimeError(f"{to / longest}: path too long to be read; set TEMP to a shorter folder")
    (to / OUTPUT.name).mkdir(exist_ok=True)
    if (OUTPUT / ENGINE_API).is_file():  # Godot's API on both sides or on neither
        shutil.copyfile(OUTPUT / ENGINE_API, to / OUTPUT.name / ENGINE_API)
    return to


def _read(old: Path, new: Path, folder: Path, extensions: bool) -> list[dict] | str:
    """Each version's code files and links between them (`_side`), read together; else the errors."""
    def read(root: Path, out: Path) -> subprocess.CompletedProcess:
        # -P: the version's own json.py, in the current folder, is not the standard library's
        return subprocess.run([sys.executable, "-P", "-m", "graphe.diff", str(out), *([] if extensions else ["--bare"])],
                              cwd=root, env={**os.environ, "GRAPHE_ROOT": str(root), "GRAPHE_CONFIGURED": str(new)},
                              capture_output=True, text=True, encoding="utf-8", errors="replace")

    outs = [folder / "old.json", folder / "new.json"]
    with ThreadPoolExecutor(2) as pool:
        done = list(pool.map(read, (old, new), outs))
    if any(r.returncode for r in done):
        return "\n".join(r.stderr.strip() for r in done if r.returncode)
    for line in dict.fromkeys(line for r in done for line in r.stderr.splitlines()):  # said by both, once
        print(line, file=sys.stderr)
    return [json.loads(out.read_bytes()) for out in outs]


def _side(out: Path, extensions: bool) -> None:
    """In a version's own process: the code nodes of each file, and the links from a file to another, containment and
    tests aside, as `explain .` sums them."""
    issues.tickets = lambda _root: []  # in no area: no request to GitHub for them
    OUTPUT.mkdir(exist_ok=True)
    with cli._uncollected():
        graph = cli.assemble(extensions=extensions)[0]
    patterns = cli._test_patterns()
    sizes = cli._code_sizes(graph)[0]
    # A `value` (a string Python and GDScript share) is placed in the first file that writes it: a new file would move it.
    off = cli._communities_config()[0]
    code = {n: d["source_file"] for n, d in graph.nodes(data=True)
            if d["kind"] not in off and d["source_file"] in sizes and not cli._apart(d, patterns)}
    links = []
    for s, t, d in graph.edges(data=True):
        if s in code and t in code and code[s] != code[t] and cli._real(d["relations"]):
            source = graph.nodes[s]
            caller = "(file)" if source["kind"] == "file" else source["name"]
            links.append([code[s], code[t], d["confidence"] == "EXTRACTED",
                          f"{d['locations'][0]} {caller} -> {cli._label(graph, t)}"])
    out.write_text(json.dumps({"sizes": sizes, "links": links}), encoding="utf-8")


def _renamed(area: dict[str, str], old: dict, new: dict, moved: dict[str, str]) -> dict[str, str]:
    """The areas only the old version has, each -> the one only the new has where git (`moved`) sees most of its files
    go: the same area, renamed. A file moved to an area that was there is a change; two areas merged are no renaming."""
    before, after = Counter(area[f] for f in old["sizes"]), {area[f] for f in new["sizes"]}
    went = defaultdict(Counter)
    for f in old["sizes"]:
        if area[f] not in after and moved.get(f) in new["sizes"]:
            went[area[f]][area[moved[f]]] += 1
    same = {}
    for a, to in went.items():
        b, n = to.most_common(1)[0]
        if b not in before and n * 2 > before[a]:
            same[a] = b
    claimed = Counter(same.values())
    return {a: b for a, b in same.items() if claimed[b] == 1}


def compare(old: dict, new: dict, moved: dict[str, str], all_: bool = False) -> list[str]:
    """The lines of `graphe diff` after its first, from each version's `_side`."""
    area = cli._cut(Counter(old["sizes"]) | Counter(new["sizes"]))[0]  # the files of both, a file at its larger size
    same = _renamed(area, old, new, moved)

    def dependencies(side: dict, names: dict[str, str]) -> dict[tuple[str, str], list]:
        found = defaultdict(list)
        for s, t, sure, link in side["links"]:
            a, b = (names.get(area[f], area[f]) for f in (s, t))
            if a != b:
                found[a, b].append((not sure, link))
        return found

    before, after = dependencies(old, same), dependencies(new, {})
    had = {same.get(area[f], area[f]) for f in old["sizes"]}
    has = {area[f] for f in new["sizes"]}
    lines = [f"{len(had)} areas, then {len(has)}, both versions cut alike; the tests and what is not code apart."]
    lines += [f"renamed: {a} => {b}" for a, b in sorted(same.items())]
    for word, mine, other, where in (("appear", after, before, ""),
                                     ("disappear", before, after, ", their lines in the old version")):
        pairs = sorted((p for p in mine if p not in other and had & has >= set(p)), key=lambda p: (-len(mine[p]), p))
        if not pairs:
            lines.append(f"{word}, between areas of both versions: none")
            continue
        lines.append(f"{word}, between areas of both versions ({len(pairs)}){where}:")
        for a, b in pairs:
            links = sorted(mine[a, b])
            lines.append(f"- {a} -> {b}: {len(links)} link{'s' * (len(links) != 1)}"
                         f"{' [by name]' if links[0][0] else ''}"  # no sure one
                         f"{', both ways now' if word == 'appear' and (b, a) in after else ''}")
            shown = links if all_ else links[:SHOWN]
            lines += [f"    {link}{' [by name]' if unsure and not links[0][0] else ''}" for unsure, link in shown]
            if len(links) > len(shown):
                lines.append(f"    ... {len(links) - len(shown)} more (--all)")
    for word, mine, only in (("new areas", after, has - had), ("areas gone", before, had - has)):
        if only:
            lines.append(f"{word} ({len(only)}), their links out to the other areas and in from them:")
        for a in sorted(only):
            out = Counter({t: len(links) for (s, t), links in mine.items() if s == a})
            into = Counter({s: len(links) for (s, t), links in mine.items() if t == a})
            lines.append(f"- {a}" + "".join(f"; {way} {c.total()}: {cli._ranked(c, cli.SHOWN_LINKS)}"
                                            for way, c in (("out", out), ("in", into)) if c))
    return lines


def diff(rev: str, rev2: str | None, all_: bool = False) -> int:
    """From `rev` to `rev2`; or, as `affected`, from where the working tree left `rev` to the working tree."""
    def commit(name: str) -> str:
        return cli._git("rev-list", "-1", "--end-of-options", name, "--").strip()

    given = commit(rev)
    base = given if rev2 else cli._git("merge-base", given, "HEAD").strip()
    end = commit(rev2) if rev2 else None
    # shortcut: a file moved in the working tree and not added is a file gone and a new one; to pair them if it misleads.
    names = cli._git("diff", "-M", "--name-status", "--diff-filter=R", "--relative", "-z", base,
                     *([end] if end else []), "--").split("\0")
    moved = dict(zip(names[1::3], names[2::3], strict=False))  # R100, the old path, the new one, ...
    with tempfile.TemporaryDirectory(prefix="graphe-", ignore_cleanup_errors=True) as name:
        folder = Path(name).resolve()
        old, new = _extract(base, folder / "a"), _extract(end, folder / "b") if end else ROOT
        if end and (trusted := cli._trust_file()).is_file():
            shutil.copyfile(trusted, new / ".git" / trusted.name)
        sides = _read(old, new, folder, extensions=True)
        if isinstance(sides, str) and graphe_root.configuration(new).get("extensions"):
            # On one version only, all its links would appear or disappear.
            error = sides.splitlines()[-1]
            sides = _read(old, new, folder, extensions=False)
            if not isinstance(sides, str):
                print(f"graphe: the local extensions do not run on both versions: left out of both ({error})",
                      file=sys.stderr)
        if isinstance(sides, str):
            raise RuntimeError(f"a version could not be read:\n{sides}")
    print(f"from {base[:7]} ({rev if base == given else f'where HEAD left {rev}'}) to "
          f"{f'{end[:7]} ({rev2})' if end else 'the working tree'}: ", end="")
    print("\n".join(compare(*sides, moved, all_)))
    return 0


if __name__ == "__main__":
    sys.stderr.reconfigure(encoding="utf-8")
    _side(Path(sys.argv[1]), "--bare" not in sys.argv)

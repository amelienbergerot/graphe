"""Clone, build and diff the sample hosts (T-0146).

    uv run python scripts/sample_hosts.py [HOST ...] [--into DIR] [--keep]

Each host of docs/sample-hosts.md (its `**URL**` and `**Commit**` lines) is cloned shallow at its commit into
`DIR/<name>`, the URL's last part in lower case (default `DIR`: `hosts` beside this repository), or moved to that
commit when its clone has no change; then built by this checkout's graphe. Its graph is diffed against the last one
kept, `DIR/graphs/<name>.json`: nodes and links gained and lost, per relation, the links whose end is no node, the
build's time. Then it is kept in its place, unless `--keep`: a baseline built once on master serves the branches
measured after it.
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
import time
from collections import Counter
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
DOC = REPO / "docs" / "sample-hosts.md"
URL = re.compile(r"^- \*\*URL\*\*: (\S+)")
COMMIT = re.compile(r"^- \*\*Commit\*\*: `([0-9a-f]{40})`")


def hosts(doc: str) -> dict[str, tuple[str, str]]:
    """{name: (url, commit)} per `## ` section of the document that gives both."""
    found, url = {}, None
    for line in doc.splitlines():
        if line.startswith("## "):
            url = None
        elif m := URL.match(line):
            url = m.group(1)
        elif (m := COMMIT.match(line)) and url:
            found[url.rstrip("/").rsplit("/", 1)[-1].lower()] = (url, m.group(1))
    return found


def git(where: Path, *args: str, check: bool = True) -> str:
    done = subprocess.run(["git", *args], cwd=where, capture_output=True, text=True, check=check)
    return done.stdout.strip()


def checkout(url: str, commit: str, where: Path) -> bool:
    """The clone at `commit`; False when its clone has a change, left as it is."""
    if not (where / ".git").exists():
        where.mkdir(parents=True, exist_ok=True)
        git(where, "init", "-q")
        git(where, "config", "core.longpaths", "true")  # Windows: gitea's paths reach 190 characters
        git(where, "remote", "add", "origin", url)
    elif git(where, "rev-parse", "HEAD", check=False) == commit:
        return True
    elif git(where, "status", "--porcelain", "--untracked-files=no"):
        return False
    git(where, "fetch", "-q", "--depth", "1", "origin", commit)
    git(where, "checkout", "-q", "FETCH_HEAD")
    return True


def graph(path: Path) -> tuple[set[str], set[tuple[str, str, str]]]:
    """A graph's node ids and its links, one (source, target, relation) per relation."""
    g = json.loads(path.read_text(encoding="utf-8"))
    return ({n["id"] for n in g["nodes"]},
            {(x["source"], x["target"], r) for x in g["links"] for r in x["relations"]})


def diff(last: Path | None, new: Path) -> str:
    nodes, links = graph(new)
    dangling = sum(1 for s, t, _ in links if s not in nodes or t not in nodes)
    line = f"nodes {len(nodes)}, links {len(links)}, dangling {dangling}"
    if last is None:
        return line + "; no last graph"
    old_nodes, old_links = graph(last)
    gained, lost = Counter(r for *_, r in links - old_links), Counter(r for *_, r in old_links - links)
    per_relation = ", ".join(f"{r} +{gained[r]} -{lost[r]}" for r in sorted(gained | lost))
    return (line + f"; nodes +{len(nodes - old_nodes)} -{len(old_nodes - nodes)}"
            + (f"; {per_relation}" if per_relation else "; links identical"))


def main(arguments: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("names", nargs="*", metavar="HOST", help="the hosts to build (default: all)")
    parser.add_argument("--into", type=Path, default=REPO.parent / "hosts")
    parser.add_argument("--keep", action="store_true", help="leave the last graphs as they are")
    given = parser.parse_args(arguments)
    pinned = hosts(DOC.read_text(encoding="utf-8"))
    unknown = set(given.names) - set(pinned)
    if unknown:
        parser.error(f"not in {DOC.name}: {', '.join(sorted(unknown))}")
    kept = given.into / "graphs"
    kept.mkdir(parents=True, exist_ok=True)
    failed = 0
    for name in given.names or pinned:
        url, commit = pinned[name]
        where = given.into / name
        try:
            if not checkout(url, commit, where):
                print(f"{name}: its clone has a change, not built", flush=True)
                failed += 1
                continue
        except subprocess.CalledProcessError as error:
            print(f"{name}: git {' '.join(error.cmd[1:])} failed: {error.stderr.strip()}", flush=True)
            failed += 1
            continue
        start = time.perf_counter()
        built = subprocess.run([sys.executable, "-c", "import sys, graphe; sys.exit(graphe.main())",
                                "build", "--quiet"], cwd=where)
        seconds = time.perf_counter() - start
        if built.returncode:
            print(f"{name}: the build failed ({built.returncode})", flush=True)
            failed += 1
            continue
        new, last = where / "graphe" / "graphe.json", kept / f"{name}.json"
        print(f"{name}: {diff(last if last.exists() else None, new)}; build {seconds:.1f} s", flush=True)
        if not given.keep:
            shutil.copyfile(new, last)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())

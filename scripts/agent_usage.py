"""How agents consult the graph, from Claude Code's transcripts (T-0123).

    uv run python scripts/agent_usage.py [--since 2026-11-28] [--replay E--dev-graphe]

Per project (`~/.claude/projects/<project>/*.jsonl`): the shell greps (grep, rg, Select-String), the Grep and Read
calls, the graphe queries, the hook's hints and those the next tool call followed with a query. `--replay PROJECT`
passes that project's shell greps through today's hook, against the graph of the current repository, run from its
root: how many it reaches, and how many it would hold, each transcript a session, and prints those held (T-0124).
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

QUERY = re.compile(r"(^|[;&|(]\s*)(uv\s+run\s+)?graphe\s+(explain|callers|path|search|affected)\b")
GREP = re.compile(r"(^|[;&|(]\s*)(grep|rg|Select-String)\b")
COLUMNS = ("shell grep", "Grep", "Read", "graphe query", "hints", "followed")


def tool_uses(transcript: Path, since: str):
    """(kind, name, input) per event of a transcript from `since`: a tool call `("tool", name, input)`, or a
    PreToolUse hint of graphe's `("hint", None, None)` (not SessionStart's line)."""
    for line in transcript.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if not isinstance(event, dict) or (event.get("timestamp") or "") < since:
            continue
        attachment = event.get("attachment") or {}
        if attachment.get("type") == "hook_additional_context":
            if attachment.get("hookEvent") == "PreToolUse" and "graphe:" in str(attachment.get("content")):
                yield "hint", None, None
            continue
        content = (event.get("message") or {}).get("content")
        for block in content if isinstance(content, list) else ():
            if isinstance(block, dict) and block.get("type") == "tool_use":
                yield "tool", block.get("name"), block.get("input") or {}


def measure(projects: Path, since: str) -> dict[str, Counter]:
    counts: dict[str, Counter] = defaultdict(Counter)
    for transcript in projects.glob("*/*.jsonl"):
        c, hinted = counts[transcript.parent.name], False
        for kind, name, given in tool_uses(transcript, since):
            if kind == "hint":
                c["hints"], hinted = c["hints"] + 1, True
                continue
            command = given.get("command", "") if name in ("Bash", "PowerShell") else ""
            if QUERY.search(command):
                c["graphe query"] += 1
                c["followed"] += hinted
            elif GREP.search(command):
                c["shell grep"] += 1
            elif name in ("Grep", "Read"):
                c[name] += 1
            hinted = False
    return counts


def replay(projects: Path, project: str, since: str) -> tuple[Counter, list[str]]:
    """The project's shell greps through today's hook: those it reaches (a name the graph knows) and those it would
    hold, against all; the commands held."""
    import tempfile  # noqa: PLC0415

    from graphe import hook, root  # noqa: PLC0415 - the repository's graph, only when asked

    nodes = json.loads((root.root() / root.OUTPUT.name / "graphe.json").read_bytes())["nodes"]
    known = {key for n in nodes for key in hook._keys(n)}  # noqa: SLF001 - the hook's own designations
    c, held = Counter(), []  # shortcut: `ls | grep x` counts among the greps; to drop pipes if the share misleads
    with tempfile.TemporaryDirectory() as memory:  # its own memory, not the live hook's
        for transcript in (projects / project).glob("*.jsonl"):
            for kind, name, given in tool_uses(transcript, since):
                if kind == "tool" and name in ("Bash", "PowerShell") and GREP.search(given.get("command", "")):
                    try:
                        found = hook.searches(name, given)
                    except ValueError:  # an unbalanced quote: the hook is silent
                        found = []
                    names = set(hook.names(found))
                    c["greps"] += 1
                    c["reached"] += bool(names & known)
                    if names and names <= known and hook._held(  # noqa: SLF001 - the hook's own decision
                            found, nodes, transcript.stem, root.root(), Path(memory)):
                        c["held"] += 1
                        held.append(given["command"])
    return c, held


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--since", default="2026-11-28", help="ISO date (the hook shipped on 2026-11-27, T-0077)")
    parser.add_argument("--projects", type=Path, default=Path.home() / ".claude" / "projects")
    parser.add_argument("--replay", metavar="PROJECT", help="a folder of --projects, its greps through today's hook")
    args = parser.parse_args(argv)
    if args.replay:
        c, held = replay(args.projects, args.replay, args.since)
        print(f"{args.replay}: {c['reached']} of {c['greps']} shell greps reached by today's hook, {c['held']} held:")
        for command in held:
            print("  " + command[:160].replace("\n", " "))
        return 0
    counts = measure(args.projects, args.since)
    total = Counter()
    print("project".ljust(40) + "".join(f"{k:>14}" for k in COLUMNS))
    for project, c in sorted(counts.items(), key=lambda item: -sum(item[1].values())):
        if sum(c.values()):
            total.update(c)
            print(project[:39].ljust(40) + "".join(f"{c[k]:>14}" for k in COLUMNS))
    print("total".ljust(40) + "".join(f"{total[k]:>14}" for k in COLUMNS))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

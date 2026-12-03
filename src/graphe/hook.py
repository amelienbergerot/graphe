"""`graphe hook` (T-0077): Claude Code's PreToolUse and SessionStart hook, which the plugin declares.

When Grep, or grep/rg through Bash or PowerShell, looks for a name a node bears, one line of added context names
`graphe explain` on it, or the nodes it designates when several (T-0085); a line per such name of an alternation
(`a\\|b`, `-e a -e b`), of every grep of a command (T-0123). At a session's start, one line says the graph is there,
its size, its age and the commands (T-0123). Silent otherwise, and on any error; it never blocks the tool, never
rebuilds the graph (a stale one is read as it is).

It runs before every Bash call of the agent: this module imports the standard library alone, `graphe.root` only once
the pattern is a name, never networkx nor a reader (T-0084).
"""

from __future__ import annotations

import itertools
import json
import os
import re
import shlex
import sys
import time
from collections import Counter
from pathlib import Path

# `def reset`, `func _ready`, `class Gabarit`: the name, without the language's keyword.
HEAD_WORDS = re.compile(r"^(?:async\s+def|def|static\s+func|func|class|function|const|var)\s+")
# The options of grep and rg whose separate value is not the pattern.
GREP_VALUED = {"-A", "-B", "-C", "-m", "-f", "-g", "-t", "-T", "-j", "--glob", "--type", "--type-not", "--max-count",
               "--file", "--include", "--exclude", "--exclude-dir", "--color", "--colors", "--max-depth", "--context",
               "--after-context", "--before-context", "--replace", "--threads"}
SHOWN = 5  # the designations named when a name designates several nodes


def _grep_patterns(command: str) -> list[str]:
    """The patterns of each grep or rg of a shell command that does not filter a pipe (T-0086, T-0123): `-e`'s
    values, else its first operand."""
    # shortcut: a value glued to its option (`-eaider`) is missed, PowerShell is split by POSIX rules; widen if agents'
    # real commands go unhinted.
    lexer = shlex.shlex(command, posix=True, punctuation_chars=True)
    lexer.whitespace_split = True
    words = list(lexer)  # an unbalanced quote raises: the hook stays silent
    patterns = []
    for head, word in enumerate(words):
        if Path(word).name.removesuffix(".exe") not in ("grep", "rg") or head and words[head - 1] in ("|", "|&"):
            continue  # `ls | grep x` searches no code
        rest = iter(itertools.takewhile(lambda w: w.strip("();<>|&"), words[head + 1:]))  # up to `|`, `&&`, `;`
        given, operand = [], None
        for w in rest:
            if w == "--invert-match" or re.fullmatch(r"-[a-zA-Z]*v[a-zA-Z]*", w):  # `grep -v x` looks for no x
                given, operand = [], None
                break
            if w in ("-e", "--regexp"):
                given.append(next(rest, ""))
            elif w in GREP_VALUED:
                next(rest, None)
            elif not w.startswith("-") and operand is None:
                operand = w
        patterns += given or [operand or ""]
    return patterns


def _names(pattern: str) -> list[str]:
    """The names an alternation's branches look for: `def aider\\b`, `aider\\(`, `a\\|b`, `a|b` (T-0123)."""
    names = (re.sub(r"\\[b<>]|\\?\($", "", HEAD_WORDS.sub("", branch.strip())) for branch in re.split(r"\\?\|", pattern))
    return [name for name in names if re.fullmatch(r"[\w.]+", name)]


def _keys(node: dict) -> set[str]:
    """The names find() designates a node by (cli.py): its name, its bare label, its name's last segment."""
    keys = {node["name"], node["label"].removesuffix("()").lstrip(".")}
    if node["kind"] != "document":  # `BACKLOG.md`'s last segment `md` would designate every document
        keys.add(node["name"].rpartition(".")[2])
    return keys


def _started(graph: Path, nodes: list[dict]) -> str:
    """SessionStart's line (T-0123): the graph, its size, its age, the commands an agent would reach for."""
    minutes = (time.time() - graph.stat().st_mtime) / 60
    age = f"{minutes:.0f} min" if minutes < 90 else f"{minutes / 60:.0f} h" if minutes < 36 * 60 else \
        f"{minutes / 1440:.0f} days"
    return (f"graphe: this repository has a code graph ({len(nodes)} nodes, built {age} ago). Before a grep for a "
            "name, `graphe explain NAME` gives its definition, its callers and what it calls; `graphe callers NAME "
            "--depth N` the reach of a change; `graphe affected` what the working tree's diff reaches.")


def hint(name: str, nodes: list[dict]) -> str | None:
    """The line for `name`, or None when no node bears it."""
    designated = [n for n in nodes if name in _keys(n)]
    if not designated:
        return None
    what = "gives its definition, its callers and what it calls, without a grep"
    if len(designated) == 1:
        return f"graphe: `{name}` is in the code graph; `graphe explain {name}` {what}."
    names = Counter(n["name"] for n in nodes)
    # As cli._designation: `Class.method` when no other node bears that name, else `file::name`.
    designations = sorted(n["name"] if n["name"] != name and names[n["name"]] == 1
                          else f"{n['source_file']}::{n['name']}" for n in designated)
    more = f", and {len(designations) - SHOWN} more" if len(designations) > SHOWN else ""
    return (f"graphe: `{name}` designates {len(designated)} nodes of the code graph; `graphe explain` on one {what}:"
            f" {', '.join(designations[:SHOWN])}{more}.")


def hook() -> int:
    try:
        data = json.loads(sys.stdin.buffer.read())
        event = data.get("hook_event_name", "PreToolUse")
        names = []
        if event != "SessionStart":
            tool, tool_input = data["tool_name"], data["tool_input"]
            if tool == "Grep":
                patterns = [tool_input["pattern"]]
            elif tool in ("Bash", "PowerShell"):
                patterns = _grep_patterns(tool_input["command"])
            else:
                return 0
            names = list(dict.fromkeys(name for pattern in patterns for name in _names(pattern)))
            if not names:  # before any git call: the hook runs on every Bash command
                return 0
        if "cwd" in data:
            os.chdir(data["cwd"])  # the session's directory, not the one the hook was started in
        from graphe import root as graphe_root  # noqa: PLC0415 - its import runs git: a name only
        # root() again: ROOT, fixed at import (graphe.cli's, before the chdir), may be the starting directory's.
        graph = graphe_root.root() / graphe_root.OUTPUT.name / "graphe.json"
        if not graph.is_file():
            return 0
        nodes = json.loads(graph.read_bytes())["nodes"]
        if event == "SessionStart":
            line = _started(graph, nodes)
        else:  # shortcut: a line per known name, five at most; to rank them if a long alternation's hints drown
            line = "\n".join([line for name in names if (line := hint(name, nodes))][:SHOWN])
        if line:
            print(json.dumps({"hookSpecificOutput": {"hookEventName": event, "additionalContext": line}}))
    except Exception:  # noqa: BLE001 - fail-open: a hook's error must never stop the agent's tool
        pass
    return 0

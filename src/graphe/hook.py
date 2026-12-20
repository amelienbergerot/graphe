"""`graphe hook` (T-0077): Claude Code's PreToolUse and SessionStart hook, which the plugin declares.

When Grep, or grep/rg through Bash or PowerShell, looks for a name a node of code bears, the search runs and the hook
adds the answer (T-0178): each node's designation, its file:line, its callers summed by area; a name of an alternation
(`a\\|b`, `-e a -e b`) and every grep of a command read (T-0123), five lines at most. Before a file's first Edit, what
the edit changes: the nodes whose body holds its text, their callers by area, the tests that reach them. Each name and
each file answered once a session. At a session's start, one line says the graph is there, its size, its age and the
commands (T-0123). Silent otherwise, and on any error it lets the tool through; it never rebuilds the graph (a stale
one is read as it is).

It runs before every Bash call of the agent: this module imports the standard library alone, `graphe.root` only once
the pattern is a name, the tool an Edit or the session starts, never networkx nor a reader (T-0084). Its answers come
from graphe/hook.json, which the build computes (`cli.hook_index`).
"""

from __future__ import annotations

import itertools
import json
import os
import re
import shlex
import sys
import time
from pathlib import Path

# `def reset`, `func _ready`, `class Gabarit`: the name, without the language's keyword.
HEAD_WORDS = re.compile(r"^(?:async\s+def|def|static\s+func|func|class|function|const|var)\s+")
# The options of grep and rg whose separate value is not the pattern.
GREP_VALUED = {"-A", "-B", "-C", "-m", "-f", "-g", "-t", "-T", "-j", "--glob", "--type", "--type-not", "--max-count",
               "--file", "--include", "--exclude", "--exclude-dir", "--color", "--colors", "--max-depth", "--context",
               "--after-context", "--before-context", "--replace", "--threads", "-M", "--max-columns"}
# grep's and rg's flags that take no value: the letters of a cluster before a valued one (`-rcm1`: `r`, `c`), so
# `-rnv` is an inverted search and `-tv` (rg's type `v`) is not
FLAGS = "abcEFHhIiLlnoqRrsUuvwxz"
SHOWN = 5  # the lines of one answer (T-0178)
INDEX = "hook.json"  # in the output folder: the answers, computed at build (T-0178)
MEMORY = "hook-seen.json"  # in the output folder: the names and files answered, by session, today's (T-0178)
EDITS = ("Edit", "MultiEdit")
# A heredoc's body: a file's text, no command (T-0124); its first line's rest is kept
HEREDOC = re.compile(r"<<-?[ \t]*(['\"]?)(\w+)\1([^\n]*)\n.*?\n[ \t]*\2[ \t]*(?=\n|$)", re.S)


def _searches(command: str) -> list[list[str]]:
    """The patterns of each grep or rg of a shell command that does not filter a pipe (T-0086, T-0123): `-e`'s values
    else its first operand; none for an inverted search."""
    # shortcut: a value glued to its option (`-eaider`) is missed, PowerShell is split by POSIX rules; widen if agents'
    # real commands go unanswered.
    lexer = shlex.shlex(HEREDOC.sub(lambda m: "<<" + m[3], command), posix=True, punctuation_chars=True)
    lexer.whitespace_split = True
    words = list(lexer)  # an unbalanced quote raises: the hook stays silent
    searches, end = [], 0
    for head, word in enumerate(words):
        # `ls | grep x` searches no code; `grep -rn rg src` is one grep, its `rg` a pattern
        if head < end or Path(word).name.removesuffix(".exe") not in ("grep", "rg") or \
                head and words[head - 1] in ("|", "|&"):
            continue
        span = list(itertools.takewhile(lambda w: w.strip("();<>|&"), words[head + 1:]))  # up to `|`, `&&`, `;`, `<`
        end = head + 1 + len(span)
        rest = iter(span)
        given, operands, inverted = [], [], False
        for w in rest:
            if w == "--":  # its operands follow
                operands += rest
                break
            flags = re.match(f"-([{FLAGS}]*)", w)[1] if re.match(r"-[^-]", w) else ""
            inverted = inverted or w == "--invert-match" or "v" in flags  # `grep -v x` looks for no x
            if w in ("-e", "--regexp"):
                given.append(next(rest, ""))
            elif w in GREP_VALUED:
                next(rest, None)
            elif not w.startswith("-"):
                operands.append(w)
        if not inverted:
            searches.append(given or operands[:1])
    return searches


def _branches(pattern: str) -> list[str]:
    """An alternation's branches at its top level (`a\\|b`, `a|b`), a group around the whole opened (`(a|b)`); a group
    within a branch is no branch (`graphe \\(explain\\|callers\\)` looks for neither) (T-0123)."""
    # shortcut: `(` and `\\(` both open a group, BRE's and ERE's alike, and a `|` in a bracket (`[|]`) splits; to parse
    # by the tool's syntax if agents' patterns go unanswered.
    marks = list(re.finditer(r"\\?[()|]", pattern))
    depth, start, branches, closed = 0, 0, [], []
    for m in marks:
        depth += {"(": 1, ")": -1}.get(m[0][-1], 0)
        if m[0][-1] == "|" and depth == 0:
            branches.append(pattern[start:m.start()])
            start = m.end()
        elif depth == 0:
            closed.append(m)
    branches.append(pattern[start:])
    if len(branches) == 1 and marks and marks[0].start() == 0 and closed == [marks[-1]] and marks[-1].end() == len(
            pattern):  # one group, the whole pattern
        return _branches(pattern[marks[0].end():marks[-1].start()])
    return branches


def _names(pattern: str) -> list[str]:
    """The names an alternation's branches look for: `def aider\\b`, `aider\\(`, `a\\|b`, `(a|b)` (T-0123)."""
    names = (re.sub(r"\\[b<>]|\\?\($", "", HEAD_WORDS.sub("", branch.strip())) for branch in _branches(pattern.strip()))
    return [name for name in names if re.fullmatch(r"[\w.]+", name)]


def searches(tool: str, tool_input: dict) -> list[list[str]]:
    """The patterns of the agent's searches: the Grep tool's, or grep and rg's in a shell command; an unbalanced quote
    raises."""
    if tool == "Grep":
        return [[tool_input["pattern"]]]
    return _searches(tool_input["command"]) if tool in ("Bash", "PowerShell") else []


def names(found: list[list[str]]) -> list[str]:
    """The names searches look for, once each (T-0123)."""
    return list(dict.fromkeys(name for patterns in found for pattern in patterns for name in _names(pattern)))


def keys(node: dict) -> set[str]:
    """The names find() designates a node by (cli.py): its name, its bare label, its name's last segment."""
    keys = {node["name"], node["label"].removesuffix("()").lstrip(".")}
    if node["kind"] != "document":  # `BACKLOG.md`'s last segment `md` would designate every document
        keys.add(node["name"].rpartition(".")[2])
    return keys


def _started(graph: Path, nodes: list[dict], areas: list | None = None) -> str:
    """SessionStart's line (T-0123): the graph, its size, its age, the commands an agent would reach for; the host's
    largest areas, as the build named them (T-0171: no networkx here)."""
    minutes = (time.time() - graph.stat().st_mtime) / 60
    age = f"{minutes:.0f} min" if minutes < 90 else f"{minutes / 60:.0f} h" if minutes < 36 * 60 else \
        f"{minutes / 1440:.0f} days"
    return (f"graphe: this repository has a code graph ({len(nodes)} nodes, built {age} ago). Before a grep for a "
            "name, `graphe explain NAME` gives its definition, its callers and what it calls; `graphe callers NAME "
            "--depth N` the reach of a change; `graphe affected` what the working tree's diff reaches." +
            (" Its largest areas (`graphe explain .`): " + ", ".join(
                area + (f" ({', '.join(within)})" if within else "") for area, within in areas) + "." if areas else ""))


def _unknown(node: list) -> str:
    """T-0186: an absence is an unknown when calls of the node's name went unattributed (an index an older graphe
    built has no count)."""
    count = node[8] if len(node) > 8 else 0
    return f" ({count} call{'s' * (count != 1)} of its name it could not attribute)" if count else ""


def _callers(node: list) -> str:
    """`3 callers: a/ 2, tests 1`, from the index's node (`cli.hook_index`)."""
    count, where = node[4], node[5]
    return f"{count} caller{'s' * (count != 1)}: {where}" if count else "no caller in the graph" + _unknown(node)


def _tests(node: list) -> str:
    """`169 tests reach it: tests/migrations/ 150, ...`, from the index's node: what to run."""
    count, where = node[6], node[7]
    return f"{count} test{'s' * (count != 1)} reach it: {where}" if count else \
        "no test reaches it in the graph" + _unknown(node)


def _cut(lines: list[str], what: str) -> list[str]:
    """SHOWN lines at most, the last counting the rest."""
    more = len(lines) - SHOWN + 1
    return lines[:SHOWN - 1] + [f"graphe: and {more} more {what}."] if len(lines) > SHOWN else lines


def answer(looked: list[str], index: dict) -> tuple[list[str], list[str]]:
    """Before a search (T-0178): a line per node a name designates, its file:line and its callers by area; and the
    names the lines kept show, a name cut out left to a later search."""
    rows = [(name, f"graphe: `{name}`: {node[0]} at {node[1]}:{node[2]}, {_callers(node)}.")
            for name in looked for node in (index["nodes"][i] for i in index["names"].get(name, ()))]
    lines = _cut([line for _, line in rows], "nodes (`graphe explain NAME` lists them)")
    kept = rows if len(rows) <= SHOWN else rows[:SHOWN - 1]
    return lines, list(dict.fromkeys(name for name, _ in kept))


def changed(file: str, olds: list[str], text: str, index: dict) -> list[str]:
    """Before an edit of `file` (T-0178): the innermost node of code holding each line of each replaced text, its
    callers by area and the tests that reach it; a test file's nodes left out."""
    bodies = [node for node in index["nodes"] if node[1] == file and node[6] is not None]  # a test: None
    touched = []
    for old in olds:
        at = text.find(old) if old else -1
        if at < 0:  # not in the file: the edit fails
            continue
        first = text.count("\n", 0, at) + 1
        for line in range(first, first + old.count("\n") + 1):
            holding = [node for node in bodies if node[2] <= line <= node[3]]
            if holding and (inner := min(holding, key=lambda n: n[3] - n[2])) not in touched:
                touched.append(inner)
    lines = [f"graphe: this edit changes {n[0]} ({n[1]}:{n[2]}-{n[3]}): {_callers(n)}; {_tests(n)}." for n in touched]
    return _cut(lines, "nodes")


def _memory(session: str | None, output: Path, add: list[str] = ()) -> list[str]:
    """The names and `edit:` files answered in this session, as the output folder remembers them, today's only; `add`
    remembered with them. None without a session; a memory it cannot write forgets."""
    if not session:
        return []
    memory_file, today = output / MEMORY, time.strftime("%Y-%m-%d")
    try:
        memory = json.loads(memory_file.read_text(encoding="utf-8"))
    except (OSError, ValueError):  # none yet, or unreadable: started afresh
        memory = {}
    if not isinstance(memory, dict) or memory.get("day") != today or not isinstance(memory.get("sessions"), dict):
        memory = {"day": today, "sessions": {}}
    done = memory["sessions"].setdefault(session, [])
    if add:
        done += [key for key in add if key not in done]
        # shortcut: two hooks at once may each miss the other's keys, a name then answered twice; to lock if it shows
        try:
            written = memory_file.with_suffix(f".{os.getpid()}")
            written.write_text(json.dumps(memory), encoding="utf-8")
            os.replace(written, memory_file)
        except OSError:
            pass
    return done


def hook() -> int:
    try:
        data = json.loads(sys.stdin.buffer.read())
        event = data.get("hook_event_name", "PreToolUse")
        tool, given = data.get("tool_name"), data.get("tool_input")
        looked = [] if event == "SessionStart" or tool in EDITS else names(searches(tool, given))
        if event != "SessionStart" and tool not in EDITS and not looked:  # before any git call: every Bash command
            return 0
        if "cwd" in data:
            os.chdir(data["cwd"])  # the session's directory, not the one the hook was started in
        from graphe import root as graphe_root  # noqa: PLC0415 - its import runs git: a name, an edit only
        # root() again: ROOT, fixed at import (graphe.cli's, before the chdir), may be the starting directory's.
        root = graphe_root.root()
        output = root / graphe_root.OUTPUT.name
        if event == "SessionStart":
            graph = output / "graphe.json"
            if not graph.is_file():
                return 0
            loaded = json.loads(graph.read_bytes())  # shortcut: the whole graph read for its size (0.5 s on
            lines = [_started(graph, loaded["nodes"], loaded.get("areas"))]  # protobuf's 83 MB); to keep it beside
        else:
            index = json.loads((output / INDEX).read_bytes())  # none (an older build's graph): silent, as any error
            session, done = data.get("session_id"), _memory(data.get("session_id"), output)
            if tool in EDITS:
                path = Path(given["file_path"])
                file = path.resolve().relative_to(root.resolve()).as_posix()
                olds = [e["old_string"] for e in given["edits"]] if tool == "MultiEdit" else [given["old_string"]]
                text = path.read_bytes().decode("utf-8", "replace").replace("\r\n", "\n")
                # an edit that changes no node leaves the file unanswered
                lines = [] if f"edit:{file}" in done else changed(file, olds, text, index)
                shown = [f"edit:{file}"] if lines else []
            else:
                lines, shown = answer([n for n in looked if n in index["names"] and n not in done], index)
            _memory(session, output, shown)
        if lines:
            print(json.dumps({"hookSpecificOutput": {"hookEventName": event, "additionalContext": "\n".join(lines)}}))
    except Exception:  # noqa: BLE001 - fail-open: a hook's error must never stop the agent's tool
        pass
    return 0

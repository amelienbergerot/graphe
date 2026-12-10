"""`graphe hook` (T-0077): Claude Code's PreToolUse and SessionStart hook, which the plugin declares.

When Grep, or grep/rg through Bash or PowerShell, looks for a name a node bears, one line of added context names
`graphe explain` on it, or the nodes it designates when several (T-0085); a line per such name of an alternation
(`a\\|b`, `-e a -e b`), of every grep of a command (T-0123). At a session's start, one line says the graph is there,
its size, its age and the commands (T-0123). When every name a search looks for is a node and it aims at code, the
search is held, once a session, its reason those lines: the agent asks the graph first (T-0124; `[hook] strict = false`
in graphe.toml turns it off). Silent otherwise, and on any error it lets the tool through; it never rebuilds the graph
(a stale one is read as it is).

It runs before every Bash call of the agent: this module imports the standard library alone, `graphe.root` only once
the pattern is a name or the session starts, never networkx nor a reader (T-0084).
"""

from __future__ import annotations

import itertools
import json
import os
import posixpath
import re
import shlex
import sys
import time
from collections import Counter
from fnmatch import fnmatch
from pathlib import Path
from typing import NamedTuple

# `def reset`, `func _ready`, `class Gabarit`: the name, without the language's keyword.
HEAD_WORDS = re.compile(r"^(?:async\s+def|def|static\s+func|func|class|function|const|var)\s+")
# The options of grep and rg whose separate value is not the pattern.
GREP_VALUED = {"-A", "-B", "-C", "-m", "-f", "-g", "-t", "-T", "-j", "--glob", "--type", "--type-not", "--max-count",
               "--file", "--include", "--exclude", "--exclude-dir", "--color", "--colors", "--max-depth", "--context",
               "--after-context", "--before-context", "--replace", "--threads", "-M", "--max-columns"}
# grep's and rg's flags that take no value: the letters of a cluster before a valued one (`-rcm1`: `r`, `c`), so
# `-rnv` is an inverted search and `-tv` (rg's type `v`) is not
FLAGS = "abcEFHhIiLlnoqRrsUuvwxz"
QUIET = {"--count", "--files-with-matches", "--files-without-match", "--quiet", "--silent"}  # as `-c`, `-l`, `-L`, `-q`
SHOWN = 5  # the designations named when a name designates several nodes
HINTED = 5  # the names of one search hinted, a line each (T-0123)
# What `explain` answers in full, its definition and its callers or readers: a field's or a module's name is a word
# grep finds as well (`extension`, `generic`), its search not held (T-0124's replay)
HELD_KINDS = {"function", "method", "abstract", "test", "class", "constant"}
MEMORY = "hook-held.json"  # in the output folder: the names held, by session, today's (T-0124)
HELD = ("\ngraphe: this command is held once, so that the graph answers first: run the query above. A search for "
        "these names again goes through. (`[hook] strict = false` in graphe.toml turns this off.)")
# A heredoc's body: a file's text, no command (T-0124); its first line's rest is kept
HEREDOC = re.compile(r"<<-?[ \t]*(['\"]?)(\w+)\1([^\n]*)\n.*?\n[ \t]*\2[ \t]*(?=\n|$)", re.S)


class Search(NamedTuple):
    """A grep's patterns; the paths and globs it is given, those of the files it reads as a path does, and the
    directory a `cd` before it in its command moved to (None if none); whether it shows the lines it finds in them,
    not a count, a list of files, an exit status, nor lines of its input or of files given elsewhere (T-0124)."""
    patterns: list[str]
    paths: list[str]
    shows: bool = True
    directory: str | None = None


def _searches(command: str) -> list[Search]:
    """Each grep or rg of a shell command that does not filter a pipe (T-0086, T-0123): its patterns, `-e`'s values
    else its first operand; its paths, the other operands, its globs and its types (T-0124)."""
    # shortcut: a value glued to its option (`-eaider`) is missed, PowerShell is split by POSIX rules; widen if agents'
    # real commands go unhinted.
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
        after = words[end:end + 2]
        # its input redirected (`< f`, `<<<`, a heredoc), its files from `xargs`, its output counted (`| wc`)
        shows = not (after[:1] and after[0].startswith("<") or head and words[head - 1] == "xargs"
                     or after[:1] == ["|"] and after[1:] == ["wc"])
        rest = iter(span)
        given, operands, globs, inverted = [], [], [], False
        for w in rest:
            if w == "--":  # its operands follow
                operands += rest
                break
            flags = re.match(f"-([{FLAGS}]*)", w)[1] if re.match(r"-[^-]", w) else ""
            inverted = inverted or w == "--invert-match" or "v" in flags  # `grep -v x` looks for no x
            shows = shows and w not in QUIET and not set(flags) & set("cLlq")
            if w in ("-e", "--regexp"):
                given.append(next(rest, ""))
            elif w in ("-g", "--glob", "--include"):  # narrows the files searched, as a path does
                globs.append(next(rest, ""))
            elif w.startswith(("--include=", "--glob=")):
                globs.append(w.partition("=")[2])
            elif w in ("-t", "--type"):  # rg's type by its name's extension (`py`); shortcut: `rust`, `cpp` reach none
                globs.append(f"*.{next(rest, '')}")
            elif w in GREP_VALUED:
                next(rest, None)
            elif not w.startswith("-"):
                operands.append(w)
        # shortcut: the last `cd` before it, whatever a subshell or a loop does; to follow them if a held grep misleads
        moved = [words[i + 1] for i in range(head - 1) if words[i] in ("cd", "pushd", "Set-Location", "sl")]
        if not inverted:
            patterns = given or operands[:1]
            searches.append(Search(patterns, (operands if given else operands[1:]) + globs, shows,
                                   moved[-1] if moved else None))
    return searches


def _branches(pattern: str) -> list[str]:
    """An alternation's branches at its top level (`a\\|b`, `a|b`), a group around the whole opened (`(a|b)`); a group
    within a branch is no branch (`graphe \\(explain\\|callers\\)` looks for neither) (T-0123)."""
    # shortcut: `(` and `\\(` both open a group, BRE's and ERE's alike, and a `|` in a bracket (`[|]`) splits; to parse
    # by the tool's syntax if agents' patterns go unhinted.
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


def searches(tool: str, tool_input: dict) -> list[Search]:
    """The agent's searches: the Grep tool's, or grep and rg's in a shell command; an unbalanced quote raises."""
    if tool == "Grep":
        given = [p for p in (tool_input.get("path"), tool_input.get("glob")) if p]
        return [Search([tool_input["pattern"]], given, tool_input.get("output_mode", "files_with_matches") == "content")]
    return _searches(tool_input["command"]) if tool in ("Bash", "PowerShell") else []


def names(found: list[Search]) -> list[str]:
    """The names searches look for, once each (T-0123)."""
    return list(dict.fromkeys(name for search in found for pattern in search.patterns for name in _names(pattern)))


def _within(path: str, root: Path, base: str) -> str | None:
    """A path from the directory `base` of the repository `root`, as the repository's (`src/a.py`, `.`); None outside
    it (T-0124)."""
    if os.name == "nt" and (drive := re.fullmatch(r"/([a-zA-Z])(/.*)?", path)):  # Git Bash's `/e/dev`
        path = f"{drive[1]}:{drive[2] or '/'}"
    if Path(path).is_absolute():
        try:
            return Path(path).resolve().relative_to(root.resolve()).as_posix()
        except ValueError:
            return None
    path = posixpath.normpath(posixpath.join(base, path.replace("\\", "/")))
    return None if path.startswith("../") or path == ".." else path


def _aims_at_code(search: Search, code: set[str], root: Path, base: str) -> bool:
    """Showing lines, in the repository, each path or glob it is given reaching a file the graph reads code in;
    none: its whole directory (T-0124)."""
    directory = _within(search.directory, root, base) if search.directory is not None else base
    if not search.shows or directory is None:
        return False
    for path in search.paths or ["."]:
        path = _within(path, root, directory)
        if path is None or not (path == "." or any(f == path or f.startswith(path + "/") or fnmatch(f, path)
                                                   for f in code)):
            return False
    return True


def _held(found: list[Search], nodes: list[dict], session: str, root: Path, output: Path) -> bool:
    """Whether to hold this command (T-0124): each name a function's, a method's, an abstract's, a test's, a class's
    or a constant's, none held before in this session, each search aiming at code. The names held are remembered in
    the output folder, by session, today's only."""
    looked = names(found)
    if not all(any(n["kind"] in HELD_KINDS for n in nodes if name in _keys(n)) for name in looked):
        return False
    code = {n["source_file"] for n in nodes if n["kind"] == "file"}
    base = Path.cwd().resolve().relative_to(root.resolve()).as_posix()
    if not all(_aims_at_code(search, code, root, base) for search in found):
        return False
    memory_file, today = output / MEMORY, time.strftime("%Y-%m-%d")
    try:
        memory = json.loads(memory_file.read_text(encoding="utf-8"))
    except (OSError, ValueError):  # none yet, or unreadable: started afresh
        memory = {}
    if not isinstance(memory, dict) or memory.get("day") != today or not isinstance(memory.get("sessions"), dict):
        memory = {"day": today, "sessions": {}}
    held = memory["sessions"].setdefault(session, [])
    if set(looked) & set(held):
        return False
    held += looked
    # shortcut: two hooks at once may each miss the other's names, a name then held twice; to lock if agents complain
    written = memory_file.with_suffix(f".{os.getpid()}")
    written.write_text(json.dumps(memory), encoding="utf-8")
    os.replace(written, memory_file)
    return True


def _keys(node: dict) -> set[str]:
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


def _holds(data: dict, found: list[Search], nodes: list[dict], root: Path, output: Path) -> bool:
    """Whether to hold, in a session with graphe.toml's `[hook] strict` not false; an error holds nothing, the hint
    stays (T-0124)."""
    from graphe import root as graphe_root  # noqa: PLC0415 - imported already, by hook()

    try:
        strict = graphe_root.configuration(root).get("hook", {}).get("strict", True) is not False
        return bool(strict and data.get("session_id")) and _held(found, nodes, data["session_id"], root, output)
    except Exception:  # noqa: BLE001 - a malformed graphe.toml, a memory it cannot write: the search goes through
        return False


def hook() -> int:
    try:
        data = json.loads(sys.stdin.buffer.read())
        event = data.get("hook_event_name", "PreToolUse")
        found = [] if event == "SessionStart" else searches(data["tool_name"], data["tool_input"])
        looked = names(found)
        if event != "SessionStart" and not looked:  # before any git call: the hook runs on every Bash command
            return 0
        if "cwd" in data:
            os.chdir(data["cwd"])  # the session's directory, not the one the hook was started in
        from graphe import root as graphe_root  # noqa: PLC0415 - its import runs git: a name only
        # root() again: ROOT, fixed at import (graphe.cli's, before the chdir), may be the starting directory's.
        root = graphe_root.root()
        graph = root / graphe_root.OUTPUT.name / "graphe.json"
        if not graph.is_file():
            return 0
        loaded = json.loads(graph.read_bytes())
        nodes = loaded["nodes"]
        if event == "SessionStart":  # shortcut: the whole graph read for its size (0.5 s on protobuf's 83 MB); to
            line = _started(graph, nodes, loaded.get("areas"))  # keep the count beside it if a session's start drags
        else:  # shortcut: the first known names; to rank them if a long alternation's hints drown
            lines = [line for name in looked if (line := hint(name, nodes))]
            line = "\n".join(lines[:HINTED])
            if len(lines) == len(looked) and _holds(data, found, nodes, root, graph.parent):
                print(json.dumps({"hookSpecificOutput": {"hookEventName": event, "permissionDecision": "deny",
                                                         "permissionDecisionReason": "\n".join(lines) + HELD}}))
                return 0
        if line:
            print(json.dumps({"hookSpecificOutput": {"hookEventName": event, "additionalContext": line}}))
    except Exception:  # noqa: BLE001 - fail-open: a hook's error must never stop the agent's tool
        pass
    return 0

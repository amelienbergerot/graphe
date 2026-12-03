"""T-0123: scripts/agent_usage.py counts how agents consult the graph in Claude Code's transcripts."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("agent_usage", REPO / "scripts" / "agent_usage.py")
agent_usage = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(agent_usage)


def _call(name: str, when: str = "2026-12-01T10:00:00Z", **given) -> dict:
    return {"timestamp": when, "message": {"content": [{"type": "tool_use", "name": name, "input": given}]}}


def test_the_measure_counts_searches_queries_and_followed_hints(tmp_path: Path):
    events = [
        _call("Bash", "2026-11-01T10:00:00Z", command="grep -rn old ."),  # before --since
        _call("Bash", command="grep -rn aider ."),
        {"timestamp": "2026-12-01T10:00:00Z", "type": "attachment",  # SessionStart's line: no hint
         "attachment": {"type": "hook_additional_context", "hookEvent": "SessionStart",
                        "content": ["graphe: this repository has a code graph"]}},
        {"timestamp": "2026-12-01T10:00:01Z", "type": "attachment",
         "attachment": {"type": "hook_additional_context", "hookEvent": "PreToolUse",
                        "content": ["graphe: `aider` is in the code graph"]}},
        _call("Bash", command="cd x && uv run graphe explain aider"),  # follows the hint
        {"timestamp": "2026-12-01T10:00:02Z", "type": "attachment",
         "attachment": {"type": "hook_additional_context", "hookEvent": "PreToolUse",
                        "content": ["graphe: `f` is in the code graph"]}},
        _call("Read", file_path="a.py"),  # does not follow it
        _call("Grep", pattern="f"),
        _call("PowerShell", command="Select-String -Pattern f *.py"),
        _call("Bash", command="git status"),
        "not json",
    ]
    (tmp_path / "E--dev-host").mkdir()
    (tmp_path / "E--dev-host" / "s.jsonl").write_text(
        "\n".join(e if isinstance(e, str) else json.dumps(e) for e in events), encoding="utf-8")
    counts = agent_usage.measure(tmp_path, "2026-11-28")
    assert dict(counts["E--dev-host"]) == {"shell grep": 2, "hints": 2, "graphe query": 1, "followed": 1, "Read": 1,
                                           "Grep": 1}

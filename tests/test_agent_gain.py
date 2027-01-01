"""T-0156: scripts/agent_gain.py, the agent-gain harness (mine, run, score), at its seams: the candidate filter, the
test runner's output to FAIL_TO_PASS and PASS_TO_PASS, one run's stream to its record, the records to the report."""

from __future__ import annotations

import importlib.util
import io
import os
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "scripts"))  # agent_gain imports agent_usage, its sibling
_spec = importlib.util.spec_from_file_location("agent_gain", REPO / "scripts" / "agent_gain.py")
agent_gain = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(agent_gain)


def test_a_candidate_fixes_a_ticket_with_tests_and_at_most_five_code_files():
    code = [f"django/db/m{i}.py" for i in range(6)]
    assert agent_gain.is_candidate("Fixed #37499 -- Clarified QuerySet.contains().",
                                   ["django/db/models/query.py", "tests/basic/tests.py", "docs/ref/x.txt"])
    assert not agent_gain.is_candidate("Refs #37373 -- Prevented reusing an alias.",  # no ticket fixed
                                       ["django/db/models/sql/query.py", "tests/queries/tests.py"])
    assert not agent_gain.is_candidate("Fixed #1 -- Docs.", ["docs/ref/x.txt", "tests/basic/tests.py"])  # no code
    assert not agent_gain.is_candidate("Fixed #1 -- No test.", ["django/db/models/query.py"])
    assert not agent_gain.is_candidate("Fixed #1 -- Wide.", [*code, "tests/basic/tests.py"])
    assert agent_gain.is_candidate("Fixed #1 -- Five.", [*code[:5], "tests/basic/tests.py"])


BEFORE = """\
Testing against Django installed in 'E:\\dev\\hosts\\agent-gain\\x\\django'
Found 6 test(s).
System check identified no issues (0 silenced).
test_kept (basic.tests.ModelTest.test_kept) ... ok
test_fixed (basic.tests.ModelTest.test_fixed)
A docstring's first line. ... FAIL
test_skipped (basic.tests.ModelTest.test_skipped) ... skipped 'Database has feature(s) x'
test_broken (basic.tests.ModelTest.test_broken) ... ERROR
test_known (basic.tests.ModelTest.test_known) ... expected failure
test_new (unittest.loader._FailedTest.test_new) ... ERROR

======================================================================
FAIL: test_fixed (basic.tests.ModelTest.test_fixed)
----------------------------------------------------------------------
Traceback (most recent call last):
AssertionError: 1 != 2 ... ok
"""

AFTER = """\
test_kept (basic.tests.ModelTest.test_kept) ... ok
test_fixed (basic.tests.ModelTest.test_fixed)
A docstring's first line. ... ok
test_skipped (basic.tests.ModelTest.test_skipped) ... skipped 'Database has feature(s) x'
test_broken (basic.tests.ModelTest.test_broken) ... ERROR
test_known (basic.tests.ModelTest.test_known) ... expected failure
test_sub (basic.tests.ModelTest.test_sub) ... ok
test_sub (basic.tests.ModelTest.test_sub) (i=2) ... FAIL
test_added (basic.test_new.NewTest.test_added) ... ok
"""


def test_runtests_output_gives_each_test_its_status():
    assert agent_gain.parse_tests(BEFORE) == {
        "basic.tests.ModelTest.test_kept": "pass", "basic.tests.ModelTest.test_fixed": "fail",
        "basic.tests.ModelTest.test_skipped": "skip", "basic.tests.ModelTest.test_broken": "fail",
        "basic.tests.ModelTest.test_known": "pass", "unittest.loader._FailedTest.test_new": "fail"}


def test_fail_to_pass_and_pass_to_pass_come_from_before_and_after():
    before, after = agent_gain.parse_tests(BEFORE), agent_gain.parse_tests(AFTER)
    assert agent_gain.classify(before, after) == (
        ["basic.test_new.NewTest.test_added", "basic.tests.ModelTest.test_fixed"],  # a new module's test included
        ["basic.tests.ModelTest.test_kept", "basic.tests.ModelTest.test_known"])  # a failed subtest fails its test


def _use(name: str, uid: str, parent: str | None = None, **given) -> dict:
    return {"type": "assistant", "parent_tool_use_id": parent,
            "message": {"content": [{"type": "tool_use", "id": uid, "name": name, "input": given}]}}


def test_a_run_s_stream_gives_its_tool_calls_graphe_calls_and_usage():
    hint = '{"hookSpecificOutput": {"hookEventName": "PreToolUse", "additionalContext": "graphe: `x` is known"}}'
    hold = '{"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny"}}'
    refused = [{"id": "t4", "refused_by": "hook", "permission_decision": {"decision": "reject", "source": "hook"}}]
    events = [
        {"type": "system", "subtype": "init", "claude_code_version": "2.1.346",
         "skills": ["graphe:graphe", "debug", "anthropic-skills:pdf"]},
        {"type": "system", "subtype": "hook_response", "hook_event": "SessionStart", "output": "graphe: a graph"},
        _use("Read", "t1", file_path="django/a.py"),
        _use("Read", "t1", file_path="django/a.py"),  # the same block again: counted once
        _use("Read", "t2", file_path="django/a.py"),
        _use("Bash", "t3", command="graphe explain QuerySet.contains && graphe affected"),
        {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "t3", "content":
            "(the graph is older than the code or the tool: rebuilding)\r\nQuerySet.contains: django/db/models/query.py"}]}},
        {"type": "system", "subtype": "hook_response", "hook_event": "PreToolUse", "output": hint + "\r\n"},
        {"type": "system", "subtype": "hook_response", "hook_event": "PreToolUse", "hook_name": "PreToolUse:Edit",
         "output": hint + "\r\n"},  # T-0178: before an edit
        {"type": "system", "subtype": "hook_response", "hook_event": "PreToolUse", "output": hold + "\r\n"},
        _use("Grep", "t4", pattern="contains"),
        {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "t4", "is_error": True,
                                                  "content": "Error: PreToolUse:Grep hook error: graphe: held"}]},
         "tool_result_meta": refused},
        _use("Skill", "t5", skill="graphe:graphe"),
        _use("PowerShell", "t6", parent="t9", command="uv run graphe callers x"),  # a subagent's call
        _use("Bash", "t7", command="ls graphe/ && python tests/runtests.py basic"),
        _use("Bash", "t8", command="cd django\ngraphe affected"),  # a query on its own line
        {"type": "rate_limit_event", "rate_limit_info": {"status": "allowed", "resetsAt": 1796844000, "unifiedWindows": {
            "five_hour": {"utilization": 0.3, "resetsAt": 1796844000}, "seven_day": {"utilization": 0.6, "resetsAt": 1797253200}}}},
        {"type": "rate_limit_event", "rate_limit_info": {"status": "allowed", "resetsAt": 1796844000, "unifiedWindows": {
            "five_hour": {"utilization": 0.32, "resetsAt": 1796844000}, "seven_day": {"utilization": 0.61, "resetsAt": 1797253200}}}},
        {"type": "result", "subtype": "success", "is_error": False, "num_turns": 9, "duration_ms": 61000,
         "total_cost_usd": 0.5, "api_error_status": None,
         "modelUsage": {"claude-sonnet-5-5": {"inputTokens": 10, "outputTokens": 1000, "cacheReadInputTokens": 900_000,
                                              "cacheCreationInputTokens": 90}}},
    ]
    assert agent_gain.measure(events) == {
        "tool_calls": 8, "tools": {"Read": 2, "Bash": 3, "Grep": 1, "Skill": 1, "PowerShell": 1}, "files_read": 1,
        "graphe_calls": 4, "affected_calls": 2, "graphe_skill": 1, "hints": 2, "edit_hints": 1, "holds": 1, "rebuilds": 1,
        "version": "2.1.346", "skills": ["anthropic-skills:pdf", "debug", "graphe:graphe"],
        "turns": 9, "duration_ms": 61000, "total_cost_usd": 0.5, "subtype": "success", "is_error": False,
        "unreached": False, "rate_limited": None, "windows": {"five_hour": [0.32, 1796844000], "seven_day": [0.61, 1797253200]},
        "usage": {"claude-sonnet-5-5": {"input": 900_100, "output": 1000}}}


def test_a_rejected_rate_limit_is_told_apart_from_a_cap():
    events = [{"type": "rate_limit_event", "rate_limit_info": {"status": "rejected", "resetsAt": 1796844000}},
              {"type": "result", "subtype": "success", "is_error": True, "api_error_status": 429, "modelUsage": {}}]
    assert agent_gain.measure(events)["rate_limited"] == 1796844000
    capped = {"type": "result", "subtype": "error_max_budget_usd", "is_error": True, "modelUsage": {}}
    assert agent_gain.measure([capped])["rate_limited"] is None


def _record(task: str, arm: str, dollars: float, resolved: bool, graphe: int = 0, affected: int = 0) -> dict:
    return {"task": task, "arm": arm, "resolved": resolved, "graphe_calls": graphe, "affected_calls": affected,
            "tool_calls": 10, "files_read": 4, "duration_ms": 120_000, "holds": graphe, "hints": 2 * graphe,
            "rebuilds": 0, "version": "2.1.346", "skills": ["debug", *(["graphe:graphe"] if arm == "with" else [])],
            "usage": {"claude-sonnet-5-5": {"input": int(dollars * 500_000), "output": 0}}}  # $2 per MTok in


def test_the_report_pairs_the_arms_by_task_and_sizes_the_full_set_by_miller():
    records = [_record("A", "without", 1.0, True), _record("A", "without", 3.0, False),
               _record("B", "without", 2.0, True), _record("B", "without", 2.0, True),
               _record("A", "with", 1.0, True, graphe=2), _record("A", "with", 1.0, True),
               _record("B", "with", 1.0, False, graphe=1, affected=1), _record("B", "with", 3.0, True)]
    report = agent_gain.summarize(records)
    assert report["arms"]["without"] == {"runs": 4, "cost": 2.0, "cost_sd": 0.8165, "resolved": 0.75,
                                         "tool_calls": 10.0, "files_read": 4.0, "minutes": 2.0,
                                         "graphe_share": 0.0, "affected_calls": 0, "holds": 0.0, "hints": 0.0, "edit_hints": 0.0,
                                         "rebuilds": 0}
    assert report["arms"]["with"]["cost"] == 1.5
    assert (report["arms"]["with"]["holds"], report["arms"]["with"]["hints"]) == (0.75, 1.5)
    # graphe's own skill apart, every run had the same skills and Claude Code: nothing drifted
    assert report["versions"] == ["2.1.346"] and report["skill_sets"] == 1
    assert report["arms"]["with"]["graphe_share"] == 0.5 and report["arms"]["with"]["affected_calls"] == 1
    # Per task, with minus without: A -1, B 0. Within-task variances average 1 in each arm, K = 2 runs, so
    # omega² = max(0, 0.5 - 1/2 - 1/2) = 0 and n = (1.96 + 0.84)² × (1/2 + 1/2) / delta², delta a share of $2.
    assert report["tasks"] == 2 and report["k"] == 2 and report["paired_diff"] == -0.5
    assert report["omega2"] == 0.0 and report["sigma2"] == {"with": 1.0, "without": 1.0}
    assert report["n"] == {0.1: 197, 0.2: 50, 0.3: 22}


def test_the_third_arm_is_paired_with_each_of_the_others(tmp_path: Path):
    """T-0178: the hook arm's runs beside the redone pilot's; each pair the later arm minus the earlier."""
    records = [_record(task, arm, dollars + i, True) for task in ("A", "B")
               for arm, dollars in (("without", 2.0), ("with", 1.5), ("hook", 1.0)) for i in (0, 1)]
    s = agent_gain.summarize(records, "hook", "with")
    assert list(s["arms"]) == ["without", "with", "hook"] and s["paired_diff"] == -0.5, s
    assert s["sigma2"] == {"hook": 0.5, "with": 0.5}
    (tmp_path / "runs.jsonl").write_text("".join(agent_gain.json.dumps(r) + "\n" for r in records), encoding="utf-8")
    text = agent_gain.report(tmp_path)
    assert [line.split("**")[1] for line in text.splitlines() if line.startswith("**")] == [
        "with − without", "hook − without", "hook − with"], text
    assert "| hook | 4 | 1.500 ± 0.577 |" in text, text


def test_a_campaign_runs_its_arms_alternating_with_their_own_graphe(tmp_path: Path, monkeypatch):
    """T-0178: `run --arms` fills the missing (task, arm, rep), the arms' order reversed every other run, each graphe
    arm its copy in bin/<arm>; refused when Claude Code is not the earlier runs' version."""
    (tmp_path / "tasks.jsonl").write_text('{"id": "A"}\n{"id": "B"}\n', encoding="utf-8")
    monkeypatch.setattr(agent_gain, "TASKS", tmp_path / "tasks.jsonl")
    work, graphe = tmp_path / "work", tmp_path / "graphe.exe"
    (work / "skills").mkdir(parents=True)
    graphe.write_text("x", encoding="utf-8")
    # claude stands in a script, copied whole into work/claude/ as run() pins it
    claude = tmp_path / ("claude.bat" if os.name == "nt" else "claude")
    claude.write_text("@echo 2.1.0 (Claude Code)\n" if os.name == "nt" else "#!/bin/sh\necho '2.1.0 (Claude Code)'\n",
                      encoding="utf-8")
    claude.chmod(0o755)
    done = {"task": "A", "arm": "with", "rep": 0, "version": "2.1.0"}
    (work / "runs.jsonl").write_text(agent_gain.json.dumps(done) + "\n", encoding="utf-8")
    calls = []

    def run_one(work_, task, arm, rep, plugin, claude, exe, commit):
        calls.append((task["id"], arm, rep, exe.relative_to(work).as_posix(), commit))
        return {"task": task["id"], "arm": arm, "rep": rep, "resolved": True, "usage": {}, "tool_calls": 0,
                "graphe_calls": 0, "affected_calls": 0, "holds": 0, "hints": 0, "edit_hints": 0, "rebuilds": 0,
                "windows": {}}

    monkeypatch.setattr(agent_gain, "run_one", run_one)
    agent_gain.run(work, 2, 1, tmp_path, graphe, str(claude), 1.0, 1.0, ("without", "hook"))
    assert [c[:3] for c in calls] == [("A", "without", 0), ("A", "hook", 0), ("A", "hook", 1), ("A", "without", 1),
                                      ("B", "without", 0), ("B", "hook", 0), ("B", "hook", 1), ("B", "without", 1)]
    assert {c[3] for c in calls if c[1] == "hook"} == {"bin/hook/graphe.exe"} and (work / "bin" / "hook" / "graphe.exe").is_file()
    assert calls[0][4] is None  # the plugin no git checkout: no commit
    assert (work / "claude" / claude.name).is_file()  # pinned for the campaign
    (work / "runs.jsonl").write_text(agent_gain.json.dumps(done | {"version": "0.0.1"}) + "\n", encoding="utf-8")
    with pytest.raises(SystemExit, match="install"):
        agent_gain.run(work, 2, 1, tmp_path, graphe, str(claude), 1.0, 1.0, ("hook",))


def test_a_run_that_never_reached_the_model_stops_the_campaign_unrecorded(tmp_path: Path, monkeypatch):
    """T-0190: an expired login ends each run at once, $0 and no turn; recorded, they would count as failures."""
    expired = [{"type": "result", "subtype": "success", "is_error": True, "num_turns": 0, "total_cost_usd": 0,
                "result": "Failed to authenticate: OAuth session expired and could not be refreshed", "modelUsage": {}}]
    assert agent_gain.measure(expired)["unreached"] is True
    budget = {"claude-sonnet-5-5": {"inputTokens": 9, "cacheReadInputTokens": 0, "cacheCreationInputTokens": 0,
                                    "outputTokens": 1}}
    capped = {"type": "result", "subtype": "error_max_budget_usd", "is_error": True, "modelUsage": budget}
    assert agent_gain.measure([capped])["unreached"] is False  # a cap reached the model: unresolved, recorded
    midway = expired[0] | {"num_turns": 4, "modelUsage": budget}  # the login expired after some turns
    assert agent_gain.measure([midway])["unreached"] is True
    (tmp_path / "tasks.jsonl").write_text('{"id": "A"}\n{"id": "B"}\n', encoding="utf-8")
    monkeypatch.setattr(agent_gain, "TASKS", tmp_path / "tasks.jsonl")
    work, graphe = tmp_path / "work", tmp_path / "graphe.exe"
    (work / "skills").mkdir(parents=True)
    graphe.write_text("x", encoding="utf-8")
    claude = tmp_path / ("claude.bat" if os.name == "nt" else "claude")
    claude.write_text("@echo 2.1.0 (Claude Code)\n" if os.name == "nt" else "#!/bin/sh\necho '2.1.0 (Claude Code)'\n",
                      encoding="utf-8")
    claude.chmod(0o755)
    earlier = agent_gain.json.dumps({"task": "A", "arm": "without", "rep": 0, "version": "2.1.0"}) + "\n"
    (work / "runs.jsonl").write_text(earlier, encoding="utf-8")
    calls = []

    def run_one(work_, task, arm, rep, *rest):
        calls.append((task["id"], arm, rep))
        return {"task": task["id"], "arm": arm, "rep": rep, **agent_gain.measure(expired)}

    monkeypatch.setattr(agent_gain, "run_one", run_one)
    out = io.StringIO()
    monkeypatch.setattr(sys, "stdout", out)
    agent_gain.run(work, 2, 1, tmp_path, graphe, str(claude), 1.0, 1.0, ("without",))
    assert calls == [("A", "without", 1)]  # the first failure stops the next runs
    assert (work / "runs.jsonl").read_text(encoding="utf-8") == earlier
    assert "log in" in out.getvalue() and "`run` again resumes" in out.getvalue(), out.getvalue()


def test_the_test_labels_are_the_touched_test_modules_or_their_app():
    assert agent_gain.test_labels(["tests/basic/tests.py", "tests/auth_tests/test_views.py",
                                   "tests/gis_tests/geoapp/test_regress.py", "tests/basic/models.py",
                                   "tests/templates/x.html", "django/db/models/query.py"]) == [
        "auth_tests.test_views", "basic", "gis_tests.geoapp.test_regress"]


def test_a_gitea_candidate_is_a_pull_request_with_a_unit_test_and_at_most_five_go_files():
    """T-0187: a squash merge `(#N)`, a `_test.go` outside tests/ (integration tests need a built gitea)."""
    code = [f"services/m{i}.go" for i in range(6)]
    assert agent_gain.is_candidate("fix(api): apply the secret (#40909)", ["routers/api/v1/repo/hook.go",
                                   "routers/api/v1/repo/hook_test.go", "templates/repo/x.tmpl"], "gitea")
    assert not agent_gain.is_candidate("[skip ci] Updated translations via Crowdin",
                                       ["services/x.go", "services/x_test.go"], "gitea")  # no pull request
    assert not agent_gain.is_candidate("fix: x (#1)", ["services/x.go", "tests/integration/x_test.go"], "gitea")
    assert not agent_gain.is_candidate("test: x (#1)", ["services/x_test.go", "services/testdata/a.go"], "gitea")
    assert not agent_gain.is_candidate("fix: wide (#1)", [*code, "services/x_test.go"], "gitea")
    assert agent_gain.is_candidate("fix: five (#1)", [*code[:5], "services/x_test.go"], "gitea")


def test_gitea_s_test_labels_are_the_packages_of_its_touched_unit_tests():
    assert agent_gain.test_labels(["modules/git/repo_test.go", "modules/git/testdata/x", "modules/git/repo.go",
                                   "models/issues/issue_test.go", "tests/integration/a_test.go", "main_test.go"],
                                  "gitea") == [".", "./models/issues", "./modules/git"]


def test_go_test_json_gives_each_test_and_subtest_its_status():
    """T-0187: a package that does not build gives no test; any other line is skipped."""
    lines = [{"Action": "run", "Package": "code.gitea.io/gitea/modules/git", "Test": "TestA"},
             {"Action": "pass", "Package": "code.gitea.io/gitea/modules/git", "Test": "TestA"},
             {"Action": "fail", "Package": "code.gitea.io/gitea/modules/git", "Test": "TestB/case_1"},
             {"Action": "fail", "Package": "code.gitea.io/gitea/modules/git", "Test": "TestB"},
             {"Action": "skip", "Package": "code.gitea.io/gitea/modules/git", "Test": "TestC"},
             {"Action": "output", "Package": "code.gitea.io/gitea/modules/git", "Test": "TestC", "Output": "x"},
             {"Action": "fail", "Package": "code.gitea.io/gitea/models"}]  # a build failure: no test
    output = "\n".join(agent_gain.json.dumps(line) for line in lines) + "\n# code.gitea.io/gitea/x\n42\n"
    assert agent_gain.parse_go(output) == {"code.gitea.io/gitea/modules/git TestA": "pass",
                                           "code.gitea.io/gitea/modules/git TestB/case_1": "fail",
                                           "code.gitea.io/gitea/modules/git TestB": "fail",
                                           "code.gitea.io/gitea/modules/git TestC": "skip"}


def test_a_go_task_s_hidden_tests_must_build_before_the_fix():
    """T-0187: a package with no test before the fix did not build: its tests call what the fix adds."""
    before = {"pkg/a TestOld": "pass", "pkg/a TestFixed": "fail"}
    assert agent_gain.built_before(before, ["pkg/a TestFixed", "pkg/a TestNew"])
    assert not agent_gain.built_before(before, ["pkg/a TestFixed", "pkg/b TestNew"])


@pytest.mark.parametrize("earlier", [None, b"# The host's own\n"])
def test_the_instructed_arm_s_lines_stay_out_of_the_patch(tmp_path: Path, earlier: bytes | None):
    """T-0187: appended to the tree's CLAUDE.md, out of `git status`, a tracked one included; the file as it was
    before the patch."""
    agent_gain.git(tmp_path, "init", "-q")
    claude_md = tmp_path / "CLAUDE.md"
    if earlier is not None:
        claude_md.write_bytes(earlier)
        agent_gain.git(tmp_path, "add", "CLAUDE.md")
    kept = agent_gain.instruct(tmp_path)
    assert kept == earlier and claude_md.read_bytes() == (earlier or b"") + agent_gain.INSTRUCTION.encode()
    assert agent_gain.git(tmp_path, "status", "--porcelain").strip() == (b"" if earlier is None else b"A  CLAUDE.md")
    agent_gain.uninstruct(tmp_path, kept)
    assert (claude_md.read_bytes() if claude_md.exists() else None) == earlier


def test_the_unhinted_arm_is_the_instructed_one_without_the_hook_s_hints(tmp_path: Path):
    """T-0223: the plugin's copy declares no PreToolUse hook, its other files the same; the plugin itself untouched."""
    def files(root: Path) -> dict[str, bytes]:
        return {p.relative_to(root).as_posix(): p.read_bytes() for part in (".claude-plugin", "skills", "hooks")
                for p in (root / part).rglob("*") if p.is_file()}
    before = files(REPO)
    copy = agent_gain.unhint(REPO, agent_gain.unhint(REPO, tmp_path / "plugin"))  # twice: a campaign that resumes
    assert files(REPO) == before and "unhinted" in agent_gain.INSTRUCTED
    made, hooks = files(copy), "hooks/hooks.json"
    declared, kept = agent_gain.json.loads(before.pop(hooks)), agent_gain.json.loads(made.pop(hooks))
    assert made == before
    assert kept["hooks"] == {"SessionStart": declared["hooks"]["SessionStart"]}


def test_a_ticket_trac_returns_no_row_for_is_a_clear_error(monkeypatch):
    """Trac's tab export with its header alone (a ticket it does not serve) names the ticket, not a StopIteration."""
    monkeypatch.setattr(agent_gain.urllib.request, "urlopen", lambda url, timeout: io.BytesIO(b"summary\tdescription\n"))
    with pytest.raises(ValueError, match="ticket 37499"):
        agent_gain.trac("37499")


def test_mining_keeps_one_task_per_issue_and_stops_when_gh_cannot_answer(tmp_path: Path, monkeypatch):
    """T-0187: two pull requests closing one issue make one task; a failing gh is an error, never a candidate out."""
    work = tmp_path / "work"
    work.mkdir()
    monkeypatch.setattr(agent_gain, "candidates", lambda clone, host: [{"commit": c, "subject": "fix (#1)"} for c in "ab"])
    monkeypatch.setattr(agent_gain, "validate", lambda work_, c, host: {"id": "gitea-500", "commit": c["commit"]})
    agent_gain.mine(work, 2, 1, tmp_path / "gitea.jsonl", "gitea")
    assert len((tmp_path / "gitea.jsonl").read_text(encoding="utf-8").splitlines()) == 1
    assert "its issue is already a task" in (work / "mine.jsonl").read_text(encoding="utf-8")
    monkeypatch.setattr(agent_gain, "gh", lambda *args: None)
    with pytest.raises(RuntimeError, match="pull request 7"):
        agent_gain.closed_issues(7)

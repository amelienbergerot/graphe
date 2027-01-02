"""Whether an agent works better with the graph: Django or gitea tasks, an agent with and without graphe (T-0156, T-0162).

    uv run python scripts/agent_gain.py mine  --work E:/dev/hosts/agent-gain [--host django] [--count 10] [--seed 156]
    uv run python scripts/agent_gain.py run   --work E:/dev/hosts/agent-gain [--arms without,with] [--runs 3] [--jobs 1]
                                              [--ceiling 0.5] [--week-ceiling 0.5] [--graphe EXE] [--plugin DIR]
    uv run python scripts/agent_gain.py score --work E:/dev/hosts/agent-gain

A task is a commit "Fixed #N" on Django's main after the model's cutoff, replayed from its parent: the Trac ticket's
text as prompt, its tests hidden until scoring, kept only if one test goes from fail to pass (SWE-bench's recipe).
On gitea (T-0187), a pull request squash-merged on main, closing one issue whose text is the prompt (never the pull
request's, which tells the fix), with a unit test `go test` runs: `tests/`'s integration tests need a built gitea.
Out, a task whose tests do not build before the fix: they call an API the agent would have to guess.
`mine` draws the candidates in a seeded order and validates them until --count pass, into --tasks
(by default the host's: tests/agent_gain/tasks.jsonl, Django's pilot, or gitea.jsonl; T-0175's full set:
tests/agent_gain/full.jsonl); `run` reads the same file, so a gitea campaign passes --host gitea too.
`run` runs Claude Code headless per task, arm and run, in a one-commit checkout of the parent, and scores the patch
by the task's tests (runs.jsonl, transcripts/ under --work). The arms: "without" graphe, "with" it (T-0156), "hook"
(T-0178: graphe from that branch, its hook answering), "instructed" (T-0187: the hook's, told by the tree's
CLAUDE.md to use graphe), "unhinted" (T-0223: the instructed one, its plugin without the hook's hints); a graphe arm takes --graphe and --plugin, so a campaign of "hook" runs after the others
with its own. `score` prints the report: cost per arm (all input tokens at the input
rate, so the cache and run order do not bias it), resolve rate, how often an arm called graphe, and for each pair of
arms the paired Wilcoxon test and Miller's sizing of the full set.

--work holds a clone of Django (`git clone --filter=blob:none https://github.com/django/django.git django`), a venv
with asgiref, sqlparse and tzdata (`venv/`), and everything the runs write; gitea's its clone (`gitea`) and Go's
portable zip unpacked (`go/`, the version of gitea's `go.mod`). One --work per host: `score` pools every run of its
runs.jsonl (T-0187: E:/dev/hosts/agent-gain-gitea). Not in CI: it spends the subscription.
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import math
import os
import random
import re
import shutil
import stat
import statistics
import subprocess
import sys
import tarfile
import threading
import time
import urllib.request
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from agent_usage import QUERY  # the graphe queries, as T-0123 counts them

# shortcut: the venv's Windows layout (`Scripts/python.exe`), to read `bin/python` too if the pilot runs elsewhere
VENV_PYTHON = Path("venv/Scripts/python.exe")

REPO = Path(__file__).resolve().parent.parent
TASKS = REPO / "tests" / "agent_gain" / "tasks.jsonl"
SINCE = "2026-07-01"  # after Sonnet 5.5's cutoff (June 2026): a fix the model cannot remember
MODEL = "claude-sonnet-5-5"  # T-0162: Sonnet 5.5 alone
RATES = {  # dollars per million tokens, in and out (the claude-api skill's table, 2026-11-03)
    "claude-sonnet-5-5": (2.0, 10.0), "claude-haiku-5-5": (0.10, 0.50), "claude-haiku-4-5": (1.0, 5.0),
    "claude-opus-5-5": (4.0, 20.0),
}
FIXED = re.compile(r"^Fixed #(\d+) -- ")
PULL = re.compile(r" \(#(\d+)\)$")  # gitea's squash merge: `fix(api): apply the secret (#40909)`
# The test files, out of the gold patch and applied at scoring: Django's tests/; gitea's `_test.go` beside the code,
# its testdata/ and tests/
# and the YAML fixtures its unit tests load: a row a test adds is the test's, not the fix's
TEST_SPECS = {"django": ["tests"], "gitea": [":(glob)**/*_test.go", ":(glob)**/testdata/**", "tests",
                                             "models/fixtures", "models/migrations/fixtures"]}
CODE_SPECS = {"django": [".", ":(exclude)tests"],
              "gitea": [".", ":(exclude,glob)**/*_test.go", ":(exclude,glob)**/testdata/**", ":(exclude)tests",
                        ":(exclude)models/fixtures", ":(exclude)models/migrations/fixtures"]}
GO = Path("go/bin")  # shortcut: `go.exe`, Windows' name, as VENV_PYTHON's layout
INSTRUCTION = ("\nBefore searching or reading code, use `graphe explain NAME` and `graphe callers NAME`; before an "
               "edit, `graphe affected`.\n")  # T-0187: the "instructed" arm's CLAUDE.md, as a user would write it
INSTRUCTED = ("instructed", "unhinted")  # the arms whose CLAUDE.md has it
MAX_CODE_FILES = 5  # T-0162: out, the PRs touching more code files
HEAD = re.compile(r"^\w+ \(([\w.]+)\)")  # `test_x (app.tests.Case.test_x)`, Python 3.11's form
STATUS = re.compile(r" \.\.\. (ok|FAIL|ERROR|skipped|expected failure|unexpected success)\b")
ARMS = ("without", "with", "hook", "instructed", "unhinted")  # the order a pair is told in: the later minus the earlier
REBUILT = "(the graph is older than the code or the tool: rebuilding)"  # graphe's line when a query rebuilds
OUTCOME = {"ok": "pass", "expected failure": "pass", "skipped": "skip", "FAIL": "fail", "ERROR": "fail",
           "unexpected success": "fail"}


def is_candidate(subject: str, paths: list[str], host: str = "django") -> bool:
    """A commit fixing a Trac ticket, with tests, touching 1 to MAX_CODE_FILES files of django/. On gitea, a pull
    request's squash merge with a unit test (a `_test.go` outside tests/), touching 1 to MAX_CODE_FILES `.go` files
    beside its tests."""
    if host == "gitea":
        code = sum(p.endswith(".go") and not p.endswith("_test.go") and "testdata/" not in p
                   and not p.startswith("tests/") for p in paths)
        unit = any(p.endswith("_test.go") and not p.startswith("tests/") for p in paths)
        return bool(PULL.search(subject)) and unit and 0 < code <= MAX_CODE_FILES
    code = sum(p.startswith("django/") for p in paths)
    return bool(FIXED.match(subject)) and any(p.startswith("tests/") for p in paths) and 0 < code <= MAX_CODE_FILES


def test_labels(paths: list[str], host: str = "django") -> list[str]:
    """runtests.py's labels for the touched test files: a test module by its dotted path, any other module of an app
    by the app (its fixtures and models serve all its tests); not the files outside a .py. On gitea, the packages of
    the touched unit tests, as `go test` takes them."""
    if host == "gitea":
        return sorted({f"./{d}" if (d := p.rpartition("/")[0]) else "." for p in paths
                       if p.endswith("_test.go") and not p.startswith("tests/")})
    modules, apps = set(), set()
    for p in paths:
        parts = p.removesuffix(".py").split("/")
        if p.startswith("tests/") and p.endswith(".py") and len(parts) > 2:
            (modules.add(".".join(parts[1:])) if parts[-1].startswith("test") else apps.add(parts[1]))
    return sorted(apps | {m for m in modules if m.split(".")[0] not in apps})


def parse_tests(output: str) -> dict[str, str]:
    """runtests.py --verbosity 2's progress lines to pass, fail or skip per test id; a docstring puts the status on
    the next line, a failed subtest fails its test. The tracebacks after the first `=====` are not read."""
    statuses, current = {}, None
    for line in output.splitlines():
        if line.startswith("====="):
            break
        if head := HEAD.match(line):
            current, line = head.group(1), line[head.end():]
        for found in STATUS.finditer(line) if current else ():
            status = OUTCOME[found.group(1)]
            if statuses.get(current) != "fail":
                statuses[current] = status
    return statuses


def parse_go(output: str) -> dict[str, str]:
    """`go test -json`'s events to pass, fail or skip per `package Test`, a subtest `Test/case` its own; a package
    that does not build gives none."""
    statuses = {}
    for line in output.splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if isinstance(event, dict) and event.get("Test") and event.get("Action") in ("pass", "fail", "skip"):
            statuses[f"{event['Package']} {event['Test']}"] = event["Action"]
    return statuses


def built_before(before: dict[str, str], fail_to_pass: list[str]) -> bool:
    """T-0187: every Go package of the FAIL_TO_PASS ran a test before the fix. One whose hidden tests call what the fix
    adds does not build: the agent would have to guess that API's names and signatures, which the issue does not give."""
    built = {t.split(" ")[0] for t in before}
    return all(t.split(" ")[0] in built for t in fail_to_pass)


def classify(before: dict[str, str], after: dict[str, str]) -> tuple[list[str], list[str]]:
    """FAIL_TO_PASS: passing after, not before (absent included); PASS_TO_PASS: passing in both."""
    passed = [t for t, s in after.items() if s == "pass"]
    return sorted(t for t in passed if before.get(t) != "pass"), sorted(t for t in passed if before.get(t) == "pass")


def measure(events: list[dict]) -> dict:
    """One run's record from its stream-json events: its tool calls (a subagent's included), its graphe queries
    (`affected` apart) and skill loads, the hook's hints (with --include-hook-events; T-0178's before an edit apart)
    and holds, the graph's rebuilds,
    Claude Code's version and skills, the subscription's windows (utilization, reset) and the tokens per model,
    every input token in `input`."""
    uses, hints, edit_hints, holds, rebuilds, init, windows, resets, rejected = {}, 0, 0, 0, 0, {}, {}, 0, False
    for e in events:
        if e.get("type") == "assistant":
            for block in e["message"].get("content") or ():
                if block.get("type") == "tool_use":
                    uses[block["id"]] = block  # a block repeated by the stream counts once
        elif e.get("type") == "user":
            holds += sum(m.get("refused_by") == "hook" for m in e.get("tool_result_meta") or ())
            rebuilds += sum(REBUILT in str(b.get("content")) for b in (e.get("message") or {}).get("content") or ()
                            if isinstance(b, dict) and b.get("type") == "tool_result")
        elif e.get("type") == "system" and e.get("subtype") == "init":
            init = e
        elif e.get("type") == "system" and e.get("subtype") == "hook_response":
            hinted = e.get("hook_event") == "PreToolUse" and '"additionalContext"' in (e.get("output") or "")
            hints += hinted
            edit_hints += hinted and e.get("hook_name") in ("PreToolUse:Edit", "PreToolUse:MultiEdit")
        elif e.get("type") == "rate_limit_event":
            info = e.get("rate_limit_info") or {}
            resets, rejected = info.get("resetsAt") or resets, rejected or info.get("status") == "rejected"
            windows |= {k: [w.get("utilization"), w.get("resetsAt")] for k, w in (info.get("unifiedWindows") or {}).items()}
    result = next((e for e in reversed(events) if e.get("type") == "result"), {})
    queries = [m.group(3) for b in uses.values() if b["name"] in ("Bash", "PowerShell")
               for line in b["input"].get("command", "").splitlines()  # QUERY's `^` is the command's start
               for m in QUERY.finditer(line)]
    usage = {model: {"input": u["inputTokens"] + u["cacheReadInputTokens"] + u["cacheCreationInputTokens"],
                     "output": u["outputTokens"]} for model, u in (result.get("modelUsage") or {}).items()}
    return {
        "tool_calls": len(uses), "tools": dict(Counter(b["name"] for b in uses.values())),
        "files_read": len({b["input"].get("file_path") for b in uses.values() if b["name"] == "Read"}),
        "graphe_calls": len(queries), "affected_calls": queries.count("affected"),
        "graphe_skill": sum(b["name"] == "Skill" and "graphe" in str(b["input"].get("skill")) for b in uses.values()),
        "hints": hints, "edit_hints": edit_hints, "holds": holds, "rebuilds": rebuilds,
        "version": init.get("claude_code_version"), "skills": sorted(init.get("skills") or ()),
        "turns": result.get("num_turns"), "duration_ms": result.get("duration_ms"),
        "total_cost_usd": result.get("total_cost_usd"), "subtype": result.get("subtype"),
        "is_error": result.get("is_error"),
        # T-0190: an error before any token, or a login expired mid-run: not the agent's failure
        "unreached": bool(result.get("is_error")) and (not any(u["input"] or u["output"] for u in usage.values())
                                                       or "Failed to authenticate" in str(result.get("result"))),
        "rate_limited": resets if rejected or result.get("api_error_status") == 429 else None, "windows": windows,
        "usage": usage,
    }


def cost(usage: dict) -> float:
    """Dollars at API rates, every input token at the input rate: cache-adjusted (T-0162), so the cache a previous
    run left warm does not lower the next one's cost."""
    return sum(u["input"] * RATES[m][0] + u["output"] * RATES[m][1] for m, u in usage.items()) / 1e6


def summarize(records: list[dict], treated: str = "with", base: str = "without") -> dict:
    """Per arm of the records: cost, resolve rate, calls, time, the share of runs that queried graphe. Paired by
    task, `treated` minus `base`: the mean cost difference, Wilcoxon's p, and Miller's n for the full set (arXiv
    2411.00640, eq. 9)."""
    from scipy import stats  # only the report needs it

    by = defaultdict(list)
    for r in records:
        if r["arm"] in (treated, base):
            by[r["arm"], r["task"]].append(cost(r["usage"]))
    arms = {}
    for arm in sorted({r["arm"] for r in records}, key=ARMS.index):
        rs = [r for r in records if r["arm"] == arm]
        costs = [cost(r["usage"]) for r in rs]
        arms[arm] = {"runs": len(rs), "cost": round(statistics.mean(costs), 4),
                     "cost_sd": round(statistics.stdev(costs), 4), "resolved": round(_share(rs, "resolved"), 4),
                     "tool_calls": statistics.mean(r["tool_calls"] for r in rs),
                     "files_read": statistics.mean(r["files_read"] for r in rs),
                     "minutes": round(statistics.mean(r["duration_ms"] for r in rs) / 60_000, 2),
                     "graphe_share": round(sum(r["graphe_calls"] > 0 for r in rs) / len(rs), 4),
                     "affected_calls": sum(r["affected_calls"] for r in rs),
                     "holds": statistics.mean(r["holds"] for r in rs), "hints": statistics.mean(r["hints"] for r in rs),
                     "edit_hints": statistics.mean(r.get("edit_hints", 0) for r in rs),
                     "rebuilds": sum(r["rebuilds"] for r in rs)}
    tasks = sorted({t for a, t in by if ((treated, t) in by and (base, t) in by)})
    diffs = [statistics.mean(by[treated, t]) - statistics.mean(by[base, t]) for t in tasks]
    k = min(len(by[key]) for key in by)  # shortcut: one K for both arms; per arm if a campaign mixes them
    sigma2 = {arm: round(statistics.mean(statistics.variance(by[arm, t]) for t in tasks), 6) for arm in (treated, base)}
    omega2 = max(0.0, round(statistics.variance(diffs) - sigma2[treated] / k - sigma2[base] / k, 6))
    z = stats.norm.ppf(1 - 0.05 / 2) + stats.norm.ppf(0.8)  # alpha 0.05 two-sided, power 0.8
    n = {share: math.ceil(z * z * (omega2 + sigma2[treated] / k + sigma2[base] / k)
                          / (share * arms[base]["cost"]) ** 2) for share in (0.1, 0.2, 0.3)}
    nonzero = [d for d in diffs if d]
    return {"arms": arms, "tasks": len(tasks), "k": k, "paired_diff": round(statistics.mean(diffs), 4),
            "p": float(stats.wilcoxon(nonzero).pvalue) if len(nonzero) > 1 else None,
            "omega2": omega2, "sigma2": sigma2, "n": n,
            # T-0177: one Claude Code and one skill list (graphe's own apart) for every run, or the arms are not alike
            "versions": sorted({r["version"] for r in records}),
            "skill_sets": len({tuple(s for s in r["skills"] if s != "graphe:graphe") for r in records})}


def _share(records: list[dict], key: str) -> float:
    return sum(bool(r[key]) for r in records) / len(records)


def git(cwd: Path, *args: str, data: bytes | None = None) -> bytes:
    p = subprocess.run(["git", *args], cwd=cwd, input=data, capture_output=True)
    if p.returncode:
        raise RuntimeError(f"git {' '.join(args)}: {p.stderr.decode(errors='replace')}")
    return p.stdout


def remove(path: Path) -> None:
    """rmtree, git's read-only pack files included."""
    def writable(function, name, _):
        os.chmod(name, stat.S_IWRITE)
        function(name)
    if path.exists():
        shutil.rmtree(path, onexc=writable)


def checkout(clone: Path, commit: str, tree: Path) -> None:
    """The commit's files as a repository of one commit: no later commit, so the fix is out of the agent's reach."""
    remove(tree)
    tree.mkdir(parents=True)
    stream = [b"commit refs/heads/main\ncommitter agent-gain <agent-gain@localhost> 0 +0000\n",
              b"data %d\n%s\n" % (len(commit), commit.encode())]
    with tarfile.open(fileobj=io.BytesIO(git(clone, "-c", "core.autocrlf=false", "archive", "--format=tar", commit))) as tar:
        for member in tar:
            if member.isfile() or member.issym():
                data = member.linkname.encode() if member.issym() else tar.extractfile(member).read()
                mode = "120000" if member.issym() else "100755" if member.mode & 0o111 else "100644"
                stream.append(b"M %s inline %s\ndata %d\n%s\n" % (mode.encode(), member.name.encode(), len(data), data))
    git(tree, "init", "-q", "-b", "main")
    git(tree, "config", "core.autocrlf", "false")  # the task's patches apply byte for byte
    # One pack, not a loose object per file: git add and write-tree took minutes here, file by file.
    git(tree, "fast-import", "--quiet", data=b"".join(stream))
    git(tree, "reset", "-q", "--hard", "main")


def go_env(work: Path) -> dict[str, str]:
    """T-0187: Go from --work, its modules and builds cached there for every run, no other toolchain fetched."""
    return {"GOTOOLCHAIN": "local", "GOPATH": str(work / "gopath"), "GOCACHE": str(work / "gocache")}


def run_tests(tree: Path, labels: list[str], work: Path, host: str) -> dict[str, str]:
    if host == "gitea":
        env = dict(os.environ, **go_env(work), PATH=os.pathsep.join([str(work / GO), os.environ["PATH"]]))
        p = subprocess.run([str(work / GO / "go.exe"), "test", "-json", "-count=1", "-timeout=40m", *labels], cwd=tree, env=env,
                           capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=3600,
                           stdin=subprocess.DEVNULL)
        return parse_go(p.stdout)
    env = dict(os.environ, PYTHONPATH=str(tree), PYTHONIOENCODING="utf-8")
    p = subprocess.run([str(work / VENV_PYTHON), "tests/runtests.py", "--verbosity", "2", "--parallel", "1", *labels],
                       cwd=tree, env=env, capture_output=True, text=True, encoding="utf-8", errors="replace",
                       timeout=3600, stdin=subprocess.DEVNULL)
    return parse_tests(p.stdout + p.stderr)


def patched_paths(patch: bytes) -> list[str]:
    return re.findall(r"^diff --git a/(\S+) b/", patch.decode("utf-8", "replace"), re.MULTILINE)


def evaluate(tree: Path, task: dict, patch: bytes, work: Path) -> dict[str, str]:
    """The task's tests over the patch, SWE-bench's way: the patch less the test files, then the PR's tests."""
    git(tree, "reset", "-q", "--hard")
    git(tree, "clean", "-fdq")
    test_patch = task["test_patch"].encode()
    if patch.strip():
        git(tree, "apply", "--binary", *(f"--exclude={p}" for p in patched_paths(test_patch)), "-", data=patch)
    git(tree, "apply", "--binary", "-", data=test_patch)
    return run_tests(tree, task["test_labels"], work, task["host"])


# Mining


def candidates(clone: Path, host: str = "django") -> list[dict]:
    log = git(clone, "log", f"--since={SINCE}", "--first-parent", "--format=%x00%H%x09%cs%x09%s", "--name-only",
              "origin/main").decode("utf-8", "replace")
    found = []
    for entry in log.split("\0")[1:]:
        head, *paths = entry.strip().splitlines()
        sha, day, subject = head.split("\t", 2)
        if is_candidate(subject, [p for p in paths if p], host):
            found.append({"commit": sha, "merged": day, "subject": subject, "paths": [p for p in paths if p]})
    return sorted(found, key=lambda c: c["commit"])


def trac(ticket: str) -> str:
    """The ticket's summary and description, never its comments: they quote the fix."""
    url = f"https://code.djangoproject.com/ticket/{ticket}?format=tab"
    with urllib.request.urlopen(url, timeout=60) as response:
        row = next(csv.DictReader(io.StringIO(response.read().decode("utf-8-sig")), delimiter="\t"), None)
    if row is None:
        raise ValueError(f"Trac returned no row for ticket {ticket} ({url})")
    return f"{row['summary']}\n\n{row['description']}".replace("\r\n", "\n").strip()


def gh(*args: str) -> str | None:
    """gh's output, None when it fails."""
    # shortcut: gh off the PATH found at its Windows install only, to take a path if another machine runs this
    exe = shutil.which("gh") or r"C:\Program Files\GitHub CLI\gh.exe"
    p = subprocess.run([exe, *args], capture_output=True, text=True, encoding="utf-8", errors="replace")
    return p.stdout if p.returncode == 0 else None


def pull_request(sha: str) -> int | None:
    out = (gh("api", f"repos/django/django/commits/{sha}/pulls", "--jq", ".[0].number") or "").strip()
    return int(out) if out.isdigit() else None


def closed_issues(pull: int) -> list[int]:
    """The issues a gitea pull request closes, as GitHub reads its `Fix #N`: gitea's own, another repository's
    has no text `issue` can fetch. A failing gh raises: read as no issue, it would reject the candidate for good."""
    query = ('query($n:Int!){repository(owner:"go-gitea",name:"gitea"){pullRequest(number:$n)'
             '{closingIssuesReferences(first:5){nodes{number repository{nameWithOwner}}}}}}')
    out = gh("api", "graphql", "-F", f"n={pull}", "-f", f"query={query}", "--jq",
             '.data.repository.pullRequest.closingIssuesReferences.nodes[]'
             ' | select(.repository.nameWithOwner == "go-gitea/gitea") | .number')
    if out is None:
        raise RuntimeError(f"gh could not read the issues pull request {pull} closes")
    return [int(n) for n in out.split()]


def issue(number: int) -> str:
    """A gitea issue's title and text, never its comments: they discuss the fix, as Trac's."""
    out = gh("api", f"repos/go-gitea/gitea/issues/{number}", "--jq", r'.title + "\n\n" + (.body // "")')
    if out is None:
        raise ValueError(f"gh returned no gitea issue {number}")
    return out.replace("\r\n", "\n").strip()


def validate(work: Path, candidate: dict, host: str = "django") -> dict | str:
    """The task, or why the candidate is out: a gitea pull request closing no single issue, no ticket text, no test
    going from fail to pass. The text first: one request, where the tests take minutes."""
    clone, sha = work / host, candidate["commit"]
    if host == "gitea":
        pull = int(PULL.search(candidate["subject"]).group(1))
        issues = closed_issues(pull)
        if len(issues) != 1:
            return f"closes {len(issues)} issues, not one"
        ticket, text = str(issues[0]), issue(issues[0])
    else:
        ticket = FIXED.match(candidate["subject"]).group(1)
        pull, text = pull_request(sha), trac(ticket)
    if len(text.splitlines()) < 3:
        return "no ticket description"
    parent = git(clone, "rev-parse", f"{sha}^").decode().strip()
    test_patch = git(clone, "diff", "--binary", parent, sha, "--", *TEST_SPECS[host])
    gold = git(clone, "diff", "--binary", parent, sha, "--", *CODE_SPECS[host])
    labels = test_labels(candidate["paths"], host)
    tree = work / "mine" / sha[:12]
    checkout(clone, parent, tree)
    task = {"host": host, "test_patch": test_patch.decode(), "test_labels": labels}
    before = evaluate(tree, task, b"", work)
    after = evaluate(tree, task, gold, work)  # the gold patch scored as an agent's would be
    remove(tree)
    fail_to_pass, pass_to_pass = classify(before, after)
    if not fail_to_pass:
        return f"no test from fail to pass ({len(after)} tests after)"
    if host == "gitea" and not built_before(before, fail_to_pass):
        return "a package does not build before the fix: its tests call what the fix adds"
    return {"id": f"{host}-{ticket}", "host": host, "pr": pull, "ticket": ticket, "commit": sha,
            "parent": parent, "merged": candidate["merged"], "problem_statement": text, "test_labels": labels,
            "FAIL_TO_PASS": fail_to_pass, "PASS_TO_PASS": pass_to_pass, "test_patch": test_patch.decode()}


def mine(work: Path, count: int, seed: int, tasks_file: Path | None = None, host: str = "django") -> None:
    """Draws the candidates in a seeded order and validates them until `count` pass: a seeded random draw among
    the validated candidates, without validating them all. Each verdict goes to mine.jsonl under --work; a commit
    another seed drew there is not drawn again (T-0175: the full set leaves out the pilot's tasks)."""
    tasks_file, log_path = tasks_file or TASKS, work / "mine.jsonl"
    drawn = {e["commit"] for e in map(json.loads, log_path.read_text(encoding="utf-8").splitlines())
             if e["seed"] != seed} if log_path.exists() else set()
    pool = [c for c in candidates(work / host, host) if c["commit"] not in drawn]
    random.Random(seed).shuffle(pool)
    tasks = []
    with open(log_path, "a", encoding="utf-8") as log:
        for c in pool:
            if len(tasks) == count:
                break
            verdict = validate(work, c, host)
            if not isinstance(verdict, str) and verdict["id"] in {t["id"] for t in tasks}:
                verdict = "its issue is already a task"  # two pull requests closing one issue: one id, one task
            print(c["commit"][:12], c["subject"][:70], "->", verdict if isinstance(verdict, str) else "task",
                  flush=True)
            log.write(json.dumps({"seed": seed, "commit": c["commit"], "kept": not isinstance(verdict, str),
                                  "why": verdict if isinstance(verdict, str) else None}) + "\n")
            if not isinstance(verdict, str):
                tasks.append(verdict)
    tasks_file.parent.mkdir(exist_ok=True)
    tasks_file.write_text("".join(json.dumps(t) + "\n" for t in tasks), encoding="utf-8")
    print(f"{len(tasks)} tasks of {len(pool)} candidates ({count} asked), seed {seed}: {tasks_file}")


# Running


def build_graph(tree: Path, graphe: Path) -> float:
    """The run's graph, built in its own checkout: a copy built elsewhere is rebuilt by the agent's first query, the
    graph's file listing holding absolute paths (T-0177). Its seconds kept apart (not the agent's)."""
    start = time.monotonic()
    p = subprocess.run([str(graphe), "build", "--quiet"], cwd=tree, stdin=subprocess.DEVNULL, capture_output=True,
                       # T-0223: a PYTHONPATH to graphe's own sources would build with them, not with the arm's graphe
                       env={k: v for k, v in os.environ.items() if k != "PYTHONPATH"},
                       text=True, encoding="utf-8", errors="replace")  # Django's unparsable test files, told aside
    if p.returncode:
        raise RuntimeError(f"graphe build in {tree}: {p.stderr[-2000:]}")
    return round(time.monotonic() - start, 1)


def arm_env(work: Path, arm: str, config: Path, tree: Path) -> dict[str, str]:
    """A fresh config directory, auto memory off, the venv that runs Django's tests and the Go that runs gitea's
    first; the arm's own graphe, none "without"."""
    path = [d for d in os.environ["PATH"].split(os.pathsep) if d and not any(
        (Path(d) / name).exists() for name in ("graphe", "graphe.exe"))]
    first = [str(work / VENV_PYTHON.parent), str(work / GO)] + ([str(work / "bin" / arm)] if arm != "without" else [])
    return dict(os.environ, **go_env(work), CLAUDE_CONFIG_DIR=str(config), CLAUDE_CODE_DISABLE_AUTO_MEMORY="1",
                DISABLE_AUTOUPDATER="1",  # T-0177: one Claude Code for the whole campaign
                PATH=os.pathsep.join(first + path), PYTHONPATH=str(tree), VIRTUAL_ENV=str(work / "venv"))


def instruct(tree: Path) -> bytes | None:
    """T-0187: the "instructed" arm's lines at the end of the tree's CLAUDE.md, out of `git status` (gitea tracks its
    own); the file's earlier content, None when it had none."""
    claude_md = tree / "CLAUDE.md"
    kept = claude_md.read_bytes() if claude_md.exists() else None
    claude_md.write_bytes((kept or b"") + INSTRUCTION.encode())
    if kept is None:
        with open(tree / ".git" / "info" / "exclude", "a") as exclude:
            exclude.write("CLAUDE.md\n")
    elif git(tree, "ls-files", "CLAUDE.md").strip():
        git(tree, "update-index", "--assume-unchanged", "CLAUDE.md")
    return kept


def uninstruct(tree: Path, kept: bytes | None) -> None:
    """CLAUDE.md as it was before `instruct`, so the lines stay out of the agent's patch."""
    if kept is None:
        (tree / "CLAUDE.md").unlink(missing_ok=True)
    else:
        (tree / "CLAUDE.md").write_bytes(kept)


def unhint(plugin: Path, copy: Path) -> Path:
    """T-0223: the "unhinted" arm's plugin, a copy whose hooks leave PreToolUse out: no hint before a grep or an edit,
    the skill and the session's first line kept."""
    remove(copy)
    for part in (".claude-plugin", "skills", "hooks"):
        shutil.copytree(plugin / part, copy / part)
    hooks_file = copy / "hooks" / "hooks.json"
    declared = json.loads(hooks_file.read_text(encoding="utf-8"))
    del declared["hooks"]["PreToolUse"]
    hooks_file.write_text(json.dumps(declared), encoding="utf-8")
    return copy


def run_one(work: Path, task: dict, arm: str, rep: int, plugin: Path, claude: str, graphe: Path,
            plugin_commit: str | None = None) -> dict:
    """One run: the agent on the task in a one-commit checkout of its parent, then its patch scored: its record, with
    `retry` when the subscription's limit stopped it (to rerun, unscored), `unreached` when it never reached the model
    (unscored, to stop the campaign); a cap (turns, budget) counts unresolved."""
    name = f"{task['id']}/{arm}-{rep}"
    tree, config = work / "runs" / name, work / "config" / name
    checkout(work / task["host"], task["parent"], tree)
    # Before the build: a CLAUDE.md newer than the graph would have the agent's first query rebuild it (T-0153)
    kept = instruct(tree) if arm in INSTRUCTED else None
    build_s = None
    if arm != "without":
        with open(tree / ".git" / "info" / "exclude", "a") as exclude:
            exclude.write("graphe/\n")  # out of the agent's diff and of `git status`
        build_s = build_graph(tree, graphe)
    remove(config)
    config.mkdir(parents=True)
    shutil.copy(Path.home() / ".claude" / ".credentials.json", config)  # T-0162: the subscription, per run
    # T-0177: the account's skills, frozen by run(): a fresh config starts before the account's sync ends
    shutil.copytree(work / "skills", config / "skills")
    transcript = work / "transcripts" / f"{name}.jsonl"
    transcript.parent.mkdir(parents=True, exist_ok=True)
    command = [claude, "-p", task["problem_statement"], "--output-format", "stream-json", "--verbose",
               "--include-hook-events",  # T-0177: the PreToolUse hints, absent from the stream otherwise
               "--model", MODEL, "--max-turns", "100", "--max-budget-usd", "5", "--dangerously-skip-permissions",
               "--strict-mcp-config", "--disallowedTools", "WebFetch", "WebSearch"]  # the web holds the fix
    if arm != "without":
        command += ["--plugin-dir", str(plugin)]
    start = time.monotonic()
    with open(transcript, "w", encoding="utf-8") as out:
        subprocess.run(command, cwd=tree, env=arm_env(work, arm, config, tree), stdout=out, stderr=subprocess.STDOUT,
                       stdin=subprocess.DEVNULL, timeout=4 * 3600, encoding="utf-8")
    events = []
    for line in transcript.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            events.append(json.loads(line))
        except ValueError:
            continue
    record = {"task": task["id"], "arm": arm, "rep": rep, "wall_s": round(time.monotonic() - start),
              "build_s": build_s, "plugin_commit": plugin_commit if arm != "without" else None, **measure(events)}
    if record["rate_limited"] is not None:
        return record | {"retry": True}
    if record["unreached"]:
        return record
    if arm in INSTRUCTED:
        uninstruct(tree, kept)
    git(tree, "add", "-A")
    patch = git(tree, "diff", "--cached", "--binary", "HEAD")
    (transcript.with_suffix(".patch")).write_bytes(patch)
    capped = bool(record["is_error"])  # a cap (turns, budget) or another error: unresolved, its cost kept
    statuses = {} if capped else evaluate(tree, task, patch, work)
    wanted = task["FAIL_TO_PASS"] + task["PASS_TO_PASS"]
    record |= {"capped": capped, "patch_lines": patch.count(b"\n"),
               "fail_to_pass": sum(statuses.get(t) == "pass" for t in task["FAIL_TO_PASS"]),
               "pass_to_pass_broken": sum(statuses.get(t) != "pass" for t in task["PASS_TO_PASS"]),
               "resolved": not capped and all(statuses.get(t) == "pass" for t in wanted)}
    remove(tree)
    remove(config)
    return record


def run(work: Path, runs: int, jobs: int, plugin: Path, graphe: Path, claude: str, ceiling: float,
        week_ceiling: float, arms: tuple[str, ...] = ("without", "with"), tasks_file: Path | None = None) -> None:
    """Every task × arm × run not yet in runs.jsonl, task by task, the arms alternating; a run stopped by the
    subscription's limit waits for its reset and starts over. Gently (T-0177): past `ceiling` of the five-hour window
    the next run waits for its reset, past `week_ceiling` of the week's the campaign stops, to resume later; so does a
    run that never reached the model (T-0190: an expired login), unrecorded. The graphe
    arms of this campaign share `graphe` and `plugin`, each its own copy in bin/ (T-0178). Refused when Claude Code is
    not the version the earlier runs had: the arms would not be alike."""
    tasks = [json.loads(line) for line in (tasks_file or TASKS).read_text(encoding="utf-8").splitlines()]
    records = work / "runs.jsonl"
    earlier = _records(records)
    # T-0177: Claude Code frozen too, its binary copied: another session's update moved the shared one mid-campaign
    pinned = work / "claude" / Path(claude).name
    if not pinned.exists():
        pinned.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(Path(claude).resolve(), pinned)
    claude = str(pinned)
    version =subprocess.run([claude, "--version"], capture_output=True, text=True).stdout.split(" ")[0].strip()
    if earlier and version not in {r["version"] for r in earlier}:
        raise SystemExit(f"Claude Code {version}, the earlier runs {sorted({r['version'] for r in earlier})}: install "
                         "theirs (`claude install VERSION`) and remove --work/claude/ before this campaign")
    for arm in set(arms) - {"without"}:
        (work / "bin" / arm).mkdir(parents=True, exist_ok=True)
        shutil.copy(graphe, work / "bin" / arm)  # the arm's graphe, alone in its folder
    git_head = subprocess.run(["git", "-C", str(plugin), "rev-parse", "HEAD"], capture_output=True, text=True)
    plugin_commit = git_head.stdout.strip() if git_head.returncode == 0 else None  # T-0178: the plugin's branch
    plugins = {arm: unhint(plugin, work / "plugin-unhinted") if arm == "unhinted" else plugin for arm in arms}
    if not (work / "skills").exists():  # T-0177: the account's skills frozen at the campaign's start, for every run
        shutil.copytree(Path.home() / ".claude" / "skills" / "synced", work / "skills" / "synced")
    done = {(r["task"], r["arm"], r["rep"]) for r in earlier}
    todo = [(t, arm, rep) for t in tasks for rep in range(runs) for arm in (arms if rep % 2 == 0 else arms[::-1])
            if (t["id"], arm, rep) not in done]
    lock, windows, stopped = threading.Lock(), {}, []

    def one(job):
        task, arm, rep = job
        with lock:
            five, week = windows.get("five_hour") or [0, 0], windows.get("seven_day") or [0, 0]
            if stopped or (week[0] or 0) >= week_ceiling and (week[1] or 0) > time.time():
                if not stopped:
                    print(f"the week's window at {week[0]:.0%}: stopped, {len(todo)} runs left at most; "
                          "`run` again resumes", flush=True)
                stopped.append(job)
                return
        if (five[0] or 0) >= ceiling and (wait := (five[1] or 0) - time.time() + 60) > 0:
            print(f"the five-hour window at {five[0]:.0%}: waiting {wait / 60:.0f} min for its reset", flush=True)
            time.sleep(wait)
        while True:
            record = run_one(work, task, arm, rep, plugins[arm], claude, work / "bin" / arm / graphe.name,
                             plugin_commit)
            if not record.get("retry"):
                break
            wait = max(60, (record["rate_limited"] or 0) - time.time() + 60)
            print(f"{task['id']} {arm}-{rep}: {record['subtype']}, rate limited {record['rate_limited']}; "
                  f"waiting {wait / 60:.0f} min", flush=True)
            time.sleep(min(wait, 5 * 3600))
        if record.get("unreached"):
            with lock:
                if not stopped:
                    print(f"{task['id']} {arm}-{rep}: never reached the model (an expired login?): stopped, "
                          "unrecorded; log in, then `run` again resumes", flush=True)
                stopped.append(job)
            return
        with lock, open(records, "a", encoding="utf-8") as out:
            out.write(json.dumps(record) + "\n")
            windows.update(record["windows"])
        print(f"{task['id']} {arm}-{rep}: resolved {record['resolved']}, ${cost(record['usage']):.2f}, "
              f"{record['tool_calls']} calls, graphe {record['graphe_calls']} (affected {record['affected_calls']}), "
              f"holds {record['holds']}, hints {record['hints']} (edit {record['edit_hints']}), rebuilds "
              f"{record['rebuilds']}; windows "
              + ", ".join(f"{k} {u:.0%}" for k, (u, _) in record["windows"].items() if u is not None), flush=True)

    with ThreadPoolExecutor(jobs) as pool:
        list(pool.map(one, todo))


def _records(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()] if path.exists() else []


def report(work: Path) -> str:
    """The arms' table, then each pair of arms the records hold, the later in ARMS minus the earlier (T-0178: the
    hook against the redone pilot's two arms), then each task."""
    records = _records(work / "runs.jsonl")
    present = sorted({r["arm"] for r in records}, key=ARMS.index)
    pairs = [(b, a) for i, a in enumerate(present) for b in present[i + 1:]]
    s = summarize(records, *(pairs[0] if pairs else present * 2))  # one arm: its table alone
    lines = ["| arm | runs | cost $ (mean ± sd) | resolved | tool calls | files read | minutes | runs calling "
             "graphe | `affected` calls | holds / run | hints / run | edit hints / run | rebuilds |",
             "|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for arm, a in s["arms"].items():
        lines.append(f"| {arm} | {a['runs']} | {a['cost']:.3f} ± {a['cost_sd']:.3f} | {a['resolved']:.0%} | "
                     f"{a['tool_calls']:.1f} | {a['files_read']:.1f} | {a['minutes']:.1f} | {a['graphe_share']:.0%} | "
                     f"{a['affected_calls']} | {a['holds']:.2f} | {a['hints']:.2f} | {a['edit_hints']:.2f} | "
                     f"{a['rebuilds']} |")
    lines += ["", f"Claude Code {', '.join(map(str, s['versions']))}; {s['skill_sets']} skill list(s) across the runs "
              "(graphe's own apart: 1 when the arms are alike)."]
    for treated, base in pairs:
        s = summarize(records, treated, base)
        p = "n/a" if s["p"] is None else f"{s['p']:.3f}"
        lines += ["", f"**{treated} − {base}**: {s['tasks']} tasks, {s['k']} runs per task and arm. Paired cost "
                  f"difference (mean of per-task means): ${s['paired_diff']:+.3f}, Wilcoxon p = {p}.",
                  f"Variances: ω² = {s['omega2']:.4f} (between tasks), σ²({treated}) = {s['sigma2'][treated]:.4f}, "
                  f"σ²({base}) = {s['sigma2'][base]:.4f} (within a task).",
                  "Miller's n (α 0.05, power 0.8, K = " + str(s["k"]) + "): " + ", ".join(
                      f"{n} tasks for δ = {share:.0%} of the {base} arm's cost" for share, n in s["n"].items()) + "."]
    lines += ["", "| task | arm | runs | resolved | mean cost $ | graphe calls |", "|---|---|---|---|---|---|"]
    by = defaultdict(list)
    for r in records:
        by[r["task"], r["arm"]].append(r)
    for (task, arm), rs in sorted(by.items()):
        lines.append(f"| {task} | {arm} | {len(rs)} | {sum(r['resolved'] for r in rs)} | "
                     f"{statistics.mean(cost(r['usage']) for r in rs):.3f} | {sum(r['graphe_calls'] for r in rs)} |")
    return "\n".join(lines)


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("step", choices=("mine", "run", "score"))
    parser.add_argument("--work", type=Path, required=True,
                        help="the hosts' clones, the venv, Go, the runs' output")
    parser.add_argument("--host", choices=("django", "gitea"), default="django",
                        help="mine: the host of the tasks; mine and run: the default --tasks")
    parser.add_argument("--count", type=int, default=10, help="mine: the tasks to keep (T-0162's pilot: 10)")
    parser.add_argument("--seed", type=int, default=156, help="mine: the draw's seed")
    parser.add_argument("--tasks", type=Path, help="mine: where the tasks go; run: the tasks it runs (by default "
                                                   "the host's, so mining gitea never overwrites Django's pilot)")
    parser.add_argument("--arms", default="without,with", help=f"run: the arms of this campaign, among {', '.join(ARMS)}")
    parser.add_argument("--runs", type=int, default=3, help="run: the runs per task and arm")
    parser.add_argument("--jobs", type=int, default=1, help="run: the runs at once")
    parser.add_argument("--ceiling", type=float, default=0.5,
                        help="run: the five-hour window's share past which the next run waits for its reset")
    parser.add_argument("--week-ceiling", type=float, default=0.5,
                        help="run: the week's window's share past which the campaign stops")
    parser.add_argument("--plugin", type=Path, default=REPO, help="run: the graphe plugin of this campaign's graphe arms")
    parser.add_argument("--graphe", type=Path, default=shutil.which("graphe"), help="run: the graphe they call")
    args = parser.parse_args(argv)
    args.tasks = args.tasks or (TASKS.with_name("gitea.jsonl") if args.host == "gitea" else TASKS)
    if args.step == "mine":
        mine(args.work, args.count, args.seed, args.tasks, args.host)
    elif args.step == "run":
        claude = shutil.which("claude")
        arms = tuple(args.arms.split(","))
        if claude is None or args.graphe is None or not set(arms) <= set(ARMS):
            parser.error(f"run needs `claude` on the PATH, `graphe` on it or --graphe, and --arms among {ARMS}")
        run(args.work, args.runs, args.jobs, args.plugin, args.graphe, claude, args.ceiling, args.week_ceiling, arms,
            args.tasks)
    else:
        sys.stdout.reconfigure(encoding="utf-8")  # ω, σ, δ on a Windows console
        print(report(args.work))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

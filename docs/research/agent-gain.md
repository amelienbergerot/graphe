# How a tool's gain for coding agents is measured, the facts (T-0161)

Researched 2026-12-09, for [T-0161](https://github.com/amelienbergerot/graphe/issues/216), part of the map T-0158; it feeds [T-0156](https://github.com/amelienbergerot/graphe/issues/204) (an agent with and without graphe). Primary sources only: the benchmarks' papers and datasets (arXiv, Hugging Face, swebench.com and its leaderboard data), code.claude.com, anthropic.com/engineering, openai.com, and the hosts' pull requests on GitHub. A claim marked **measured** was counted here (Hugging Face's dataset API, `gh`) rather than read in a document. Quotation marks surround only text quoted from the source; the rest paraphrases it.

## 1. Benchmarks built from merged pull requests

### SWE-bench: how a task is made

- **The recipe.** A task is a merged pull request that "(1) resolve[s] a GitHub issue and (2) make[s] changes to the test files of the repository" (Stage II); then an execution filter keeps only those with at least one test whose status changes "from a fail to pass" (Stage III). The agent gets the issue text and the repository at the PR's parent commit; the PR's own tests are hidden and applied afterwards. 2,294 tasks from 12 Python repositories.
  - Source: Jimenez et al., *SWE-bench*, ICLR 2024, §2.1 and App. A, https://arxiv.org/abs/2310.06770
- **The metric.** "The percentage of task instances that are resolved". A task is resolved when "all tests across FAIL_TO_PASS and PASS_TO_PASS pass": FAIL_TO_PASS are the PR's tests (the fix works), PASS_TO_PASS the tests that passed before, there "to ensure that the revision does not break [...] existing expected behavior". So the broken tests and the regressions of T-0156 are already in the one binary verdict; to count them apart, read the per-test report the harness writes.
  - Source: same paper, §2.2, App. A.4, A.5.
- **The harness** runs each task in Docker; it recommends "an `x86_64` machine with at least 120GB of free storage, 16GB of RAM, and 8 CPU cores", `arm64` being "experimental". The task-mining pipeline is in the repository (`swebench/collect/`, `get_tasks_pipeline.py`), so tasks can be mined from another repository.
  - Source: https://github.com/SWE-bench/SWE-bench (README, `swebench/collect/`)

### Its kin

| Benchmark | Tasks | Languages, repositories | What it adds | Source |
|---|---|---|---|---|
| SWE-bench Verified | 500 | Python, 12 repos | 93 developers screened 1,699 tasks; 68.3% dropped (38.3% underspecified issue, 61.1% unfair tests) | https://openai.com/index/introducing-swe-bench-verified/ |
| SWE-bench Multilingual | 300 | 9 languages, "42 repositories" (the dataset lists 41, **measured**) | Same format and harness as SWE-bench; ~30% of candidate repos dropped as not buildable or testable | https://www.swebench.com/multilingual.html |
| Multi-SWE-bench | 1,632 | Java, TS, JS, Go, Rust, C, C++; 68 annotators | Mini (400) and Flash (300) subsets for cheaper runs | https://arxiv.org/abs/2504.02605, https://github.com/multi-swe-bench/multi-swe-bench |
| SWE-PolyBench | 2,110 (**measured**) | Java, JS, TS, Python; 21 repos | | https://huggingface.co/datasets/AmazonScience/SWE-PolyBench |
| SWE-bench Pro | 1,865 | 41 repos; public, held-out and commercial sets | Contamination-resistant (the held-out and commercial sets are not public); long tasks, multi-file patches | https://arxiv.org/abs/2509.16941 |
| SWE-rebench | 21,000+ | Python | An automated pipeline that keeps mining fresh tasks, for a decontaminated benchmark | https://arxiv.org/abs/2505.20411 |
| SWE-bench-Live | 1,888 (**measured**) | 223 repos | Recent issues, refreshed | https://huggingface.co/datasets/SWE-bench-Live/SWE-bench-Live |

### The trust problems of these benchmarks

- **Contamination.** OpenAI stopped reporting SWE-bench Verified on 2026-02-23: "all frontier models we tested were able to reproduce the original, human-written bug fix", and "models that have seen the problems during training are more likely to succeed".
  - Source: https://openai.com/index/why-we-no-longer-evaluate-swe-bench-verified/
- **Broken tests.** In the same audit, of 138 problems o3 did not solve consistently, "at least 59.4% [...] have flawed test cases that reject functionally correct submissions". OpenAI then recommended SWE-bench Pro, and on 2026-07-08 withdrew that advice: "we estimate that ~30% of SWE-bench Pro tasks are broken".
  - Sources: same page; https://openai.com/index/separating-signal-from-noise-coding-evaluations/
- **Infrastructure noise.** On Terminal-Bench 2.0, "the gap between the most- and least-resourced setups [...] was 6 percentage points (p < 0.01)"; on SWE-bench (227 problems, 10 samples each, RAM up to 5x) 1.54 points. Hence "leaderboard differences below 3 percentage points deserve skepticism", and resources should be "documented and controlled".
  - Source: Anthropic, 2026-02-05, https://www.anthropic.com/engineering/infrastructure-noise

## 2. Running an agent headless, with and without a tool

### Claude Code in print mode

- **Entry point.** `claude -p "<task>"` runs without a terminal; `--output-format json` returns one result, `stream-json` every event.
  - Source: https://code.claude.com/docs/en/headless
- **The result's fields**: `duration_ms`, `duration_api_ms`, `num_turns`, `total_cost_usd`, `usage` (tokens), `modelUsage` (per model), `permission_denials`, `is_error`, `session_id`. **There is no tool-call count**: count the `tool_use` blocks in the `stream-json` events. `total_cost_usd` is a "client-side estimate" that "can differ from your bill".
  - Sources: https://code.claude.com/docs/en/agent-sdk/typescript (`SDKResultMessage`), https://code.claude.com/docs/en/headless
- **Caps.** `--max-budget-usd` stops a run at an estimated spend (it can pass the cap, "leave headroom"); `--max-turns` caps turns. `--tools "Bash,Edit,Read"` restricts the built-in tools and leaves MCP tools alone (`--disallowedTools "mcp__*"` removes them).
  - Source: https://code.claude.com/docs/en/cli-reference
- **`--bare` and hooks: the conflict for graphe.** `--bare` skips "hooks, skills, custom commands, subagents, MCP servers, auto memory, and CLAUDE.md"; hooks do not run even when passed with `--settings` or in a plugin loaded by flag: "Don't use bare mode for a run that needs these hooks." graphe's treatment is a PreToolUse hook and a skill, so the arm with graphe cannot run bare. Without `--bare`, `claude -p` loads `~/.claude`, the project's `.claude/settings.json` and `.mcp.json`. `--bare` also needs `ANTHROPIC_API_KEY`: it never reads the subscription's login.
  - Source: https://code.claude.com/docs/en/headless
- **Isolating the arms without `--bare`.** `CLAUDE_CONFIG_DIR` overrides `~/.claude` ("All settings, session history, and plugins are stored under this path"); `--setting-sources` picks which settings load; `CLAUDE_CODE_DISABLE_AUTO_MEMORY=1` turns auto memory off. A fresh config directory per run, holding the graphe plugin in one arm only, keeps both arms equal apart from graphe.
  - Sources: https://code.claude.com/docs/en/env-vars, https://code.claude.com/docs/en/cli-reference
- **Other harnesses.** The SWE-bench leaderboards' "bash-only" entries run mini-swe-agent, one attempt per task, and publish cost and calls per instance (section 4). SWE-agent is a full harness with its own search and edit tools: an ablation there changes the harness's tools, not Claude Code's.

### Published with/without ablations of code-search and code-graph tools

| Study | Agent, tasks | Arms | Runs per task | Effect on success | Effect on cost |
|---|---|---|---|---|---|
| Sepidband et al., 2026-11 (preprint) | Claude Code, Haiku 4.5; 253 SWE-bench Pro tasks, plus localization, test generation and security tasks (152 to 166 each) | Built-in tools pinned with `--tools`; five map workflows (AST, call graph, module dependencies, docs search, hybrid) added by `--mcp-config`, with "a pre-tool-use hook that forces one map query before native reads" | **1** ("each instance is run once per workflow"); no statistical test | SWE-bench Pro: 44.3 to 50.6% vs 49.0%; localization recall@10 up for all five; call graph best on security patches (34.3 vs 28.9%) | Tokens down 17 to 26% on SWE-bench Pro, 25 to 39% on localization; more tokens and time on test generation; latency up everywhere |
| Xu et al., 2026-08 (preprint) | 3 models incl. Sonnet 4.5; 65 SWE-bench-Live tasks | 6 tool architectures, bash-only as baseline, incl. natural-language search | **10** rollouts per task (11,700 trajectories) | "The overall task resolve rate is similar across tool architectures"; search broadens the files read (+11% relevant files); consistency (pass^k) up to 4.7x with structured tools | CodeAct-style: 41.6% fewer steps, 56.3% fewer tokens |
| Yang, Yu, Desell, 2026-07 (KDD workshop) | Claude Code (Sonnet 4.6) and Codex CLI; 100 SWE-bench Mini tasks + 93 synthetic | baseline, bash-only, a single `execute_code` MCP tool | **3** seeds, fresh config dir per run; Wilcoxon signed-rank on per-task means | Pass rates "statistically tied" in every cell | Cost moves, pass rate does not; cost is "cache-adjusted" since billed cost depends on run order and cache |
| RepoGraph, ICLR 2025 | 4 frameworks (Agentless, AutoCodeRover, SWE-agent, RAG), SWE-bench Lite (300) | With and without the RepoGraph plug-in | Not stated | +2.0 to +2.7 points (e.g. SWE-agent 18.33 to 20.33%) | More: SWE-agent $2.53 to $2.69, 498k to 519k tokens |
| SWE-agent, NeurIPS 2024 | GPT-4 Turbo, SWE-bench Lite | Summarized search, iterative search, no search | 6 runs for the variance study | 18.0 / 12.0 / 15.7%: a badly shaped search tool does worse than none | $4 budget per task |
| Codebase-Memory, 2026-03 (preprint) | 31 repositories, questions about code (not patches) | A tree-sitter graph over MCP vs a file-exploring agent | Not stated in the abstract | Answer quality 83% vs 92% | About 10x fewer tokens, 2.1x fewer tool calls |

Sources: https://arxiv.org/abs/2611.07286 (§IV-C, §IV-D, §VI), https://arxiv.org/abs/2608.11386 (§2.2, §3), https://arxiv.org/abs/2607.10569 (§3, §4.3), https://arxiv.org/abs/2410.14684 (Table 2), https://arxiv.org/abs/2405.15793 (Table 3, §4), https://arxiv.org/abs/2603.27277.

Taken together: a code-structure tool rarely moves the resolve rate beyond noise (Anthropic's 3 points; the studies' gains are 2 to 3 points or ties), while tokens, steps and tool calls move by 15 to 50%, in either direction depending on the task. The closest study to graphe (Claude Code, a graph over MCP, a hook steering to it) ran each task once.

## 3. Runs per task and statistics

- **In practice**: 1 run (Sepidband), 3 (Yang), 6 (SWE-agent), 10 (Xu; Anthropic's RAM study). The SWE-bench leaderboards are single-attempt ("Attempts - 1").
- **Why more than one.** SWE-agent's 6 runs on Lite: 17.94% ± 0.49 overall, but "per-instance resolution can change considerably" (pass@1 17.94, pass@6 32.67). Anthropic: "Because model outputs vary between runs, we run multiple trials"; pass@k is at least one success in k, pass^k all k succeed; "20-50 simple tasks drawn from real failures is a great start"; each trial "isolated" in a clean environment; track turns, tool calls, tokens, latency.
  - Sources: https://arxiv.org/abs/2405.15793 (App. B.5, Table 10), https://www.anthropic.com/engineering/demystifying-evals-for-ai-agents (2026-01-09)
- **How many: the power formula.** Miller (Anthropic, 2024): compare two systems on the question-level paired differences, resample each question K times, and size the eval by power analysis:
  `n = (z_{α/2} + z_β)² × (ω² + σ_A²/K_A + σ_B²/K_B) / δ²`,
  with δ the smallest difference worth detecting, ω² the variance of the paired difference, σ² each arm's within-task variance, K the runs per task. Resampling helps only up to a limit: more runs per task cannot replace more tasks.
  - Source: https://arxiv.org/abs/2411.00640 (§3.1, §4.2, §5, eq. 9)
- **Implication for T-0156 (arithmetic, not a source):** with ~50 tasks and a resolve rate around 50%, the standard error of a rate is about 7 points, far above a 2-to-3-point gain. A resolve-rate gain cannot be shown at that size; paired differences in tokens, time and tool calls per task can, being continuous and measured on every run.

## 4. Cost per run

- **SWE-bench bash-only leaderboard (mini-swe-agent, one attempt; leaderboard data, entries dated 2026-02):**
  - Verified: Claude 4.5 Haiku $0.33 and 66 calls per task (66.6% resolved), Claude 4.6 Opus $0.55 and 29 calls (75.6%), Claude 4.5 Sonnet $0.66 and 48 calls (71.4%), Gemini 3 Pro $0.96; GPT-5 mini $0.05.
  - Multilingual: Claude 4.5 Haiku $0.38, Claude 4.6 Opus $0.66, Claude 4.5 Sonnet $0.67 per task.
  - Source: `data/leaderboards.json` in https://github.com/SWE-bench/swe-bench.github.io (fields `instance_cost`, `instance_calls`), **measured** by reading it.
- **Older harnesses**: SWE-agent with GPT-4 Turbo $1.59 average cost on SWE-bench, averaged over resolved tasks (budget $4; resolved runs median $1.21, failed ones mean $2.52); RepoGraph's SWE-agent $2.53 to $2.69; Agentless $0.34. SWE-bench Multilingual's baseline ran under a $2.50 limit per task.
  - Sources: https://arxiv.org/abs/2405.15793 (Table 1, §5.2), https://arxiv.org/abs/2410.14684, https://www.swebench.com/multilingual.html
- **Implication for T-0156 (arithmetic):** 50 tasks × 2 arms × K runs × $0.33 to $1.00 = $33 to $100 per run of the whole set; K = 3 gives $100 to $300, K = 10 $330 to $1,000, before the graph builds and the Docker test runs (no API cost, machine time). Claude Code's own system prompt and tools weigh more than mini-swe-agent's, so its cost per task is likely higher; not measured.

## 5. graphe's sample hosts as a source of tasks

The local clones in `E:\dev\hosts` are shallow (depth 1, **measured** on Django), so their history says nothing; counted on GitHub instead.

### Tasks already built, at their own parent commits

**Measured** on the Hugging Face datasets:

| Host | Existing tasks |
|---|---|
| Django | SWE-bench 850, Verified 231 (of 500). None in SWE-bench-Live, none in SWE-rebench. |
| gson | Multilingual 9 (2017 to 2023), Multi-SWE-bench 5, SWE-PolyBench 30, Multi-SWE-bench java_verified 5 |
| tokio | Multilingual 9 (2022 to 2025), Multi-SWE-bench 25 |
| fmt | Multilingual 11 (2020 to 2024), Multi-SWE-bench 41 |
| faker (Ruby) | Multilingual 2 |
| guava | SWE-PolyBench 4 |

These come with the SWE-bench-format harness and validated FAIL_TO_PASS and PASS_TO_PASS lists. Each task sits at its PR's parent commit, not at the host's pinned commit in `docs/sample-hosts.md`: the graph must be built per task at that commit. Django's Verified tasks are the most exposed to contamination (above), which would hide a search tool's gain: a model that remembers the fix need not search. The problem statements of Django's tasks are its Trac tickets (`django__django-10097`'s reads "Description (last modified by Tim Bell)", the form of a Trac ticket; not checked against Trac itself).

### Fresh candidates: the last merged pull requests

**Measured** with `gh pr list --state merged` on 2026-12-09: the last 100 merged PRs (the first four hosts) or 50 (the others); "code+tests" = touches a test file and a non-test file, by path; "+issue" = it also closes or names an issue (`Fixes #N`, `Refs #N`, GitHub's closing references).

| Host | Window | Code+tests | Code+tests+issue | Note |
|---|---|---|---|---|
| Django | 100, 2026-10-07..12-08 | 50 | 47 | Issues are Trac tickets ("Fixed #NNNNN" in the title) |
| gitea | 100, 2026-11-19..12-08 | 65 | 18 | 13 of 100 are GiteaBot backports |
| protobuf | 100, 2026-11-18..12-09 | 49 | 1 | 97 of 100 by `copybara-service`: Google's internal changes exported, no issue text |
| libsignal | 100, newest 2022-02-18 | 37 | 0 | No PR merged on GitHub since 2022 |
| efcore | 50 | 28 | 24 | |
| duckdb | 50 | 38 | 6 | |
| fmt | 50 | 35 | 6 | |
| gson | 50 | 28 | 7 | |
| flatbuffers | 50 | 17 | 7 | |
| Newtonsoft.Json | 50, 2022..2026 | 21 | 8 | |
| tokio | 50 | 25 | 6 | |
| Scrutor | 50, 2017..2025 | 21 | 6 | |
| faker (Ruby) | 50 | 10 | 5 | |
| httparty | 50 | 38 | 3 | |
| guava | 50 | 17 | 3 | 50 of 50 by `copybara-service` |
| ktor | 50 | 31 | 1 | |
| rails | 50 | 43 | 1 | 28 of 50 by `rails-bot` (backports) |
| swift-nio, swift-package-manager, okio, anyhow, SnapKit, javapoet | 50 | 2 to 18 | 1 or 2 | |
| moshi | 50 | 2 | 0 | 44 of 50 by Renovate |
| abseil-cpp | 50 | 17 | 0 | 50 of 50 by `copybara-service` |
| bevy | 50 | 0 | 0 | Rust tests inline (`#[cfg(test)]` in `src/`): a path count misses them |

These counts are **candidates by file path**, a lower bound for Rust (tests inline in source files). None is checked by execution: SWE-bench's Stage III (a test going from fail to pass, the host building in Docker) is what turns a candidate into a task, and Multilingual dropped about 30% of its repositories at that stage. A PR without an issue has no problem statement to give the agent, unless one is written from the PR.

So: **Django and gitea** have the most fresh candidates with an issue (47 of 100, 18 of 100), then **efcore** (24 of 50); **fmt, gson, tokio, duckdb, flatbuffers, Newtonsoft.Json** a few per 50, and the first three also have ready-made tasks. **protobuf, guava, abseil-cpp** (Copybara exports, no issue) and **libsignal** (no PR merged on GitHub since 2022) cannot supply tasks this way.

## Uncertain

- **The effect size**, and therefore the runs per task and the number of tasks: no pilot exists. Section 3's arithmetic says a resolve-rate gain of a few points needs hundreds of tasks; whether graphe's effect on tokens and tool calls is large enough for ~50 tasks is unknown until a pilot measures its variance.
- **Claude Code's cost per task** on these benchmarks: the leaderboard figures are mini-swe-agent's.
- **The 2026 ablations** (Sepidband, Xu, Yang, Codebase-Memory) are preprints or a workshop paper, read in their abstracts and method sections; their figures were not checked against their tables in full.
- **Fresh candidates** are counted by path and title, not built nor run: how many survive the fail-to-pass filter per host is not known.
- **Multilingual's repository count**: the page says 42, the dataset lists 41.

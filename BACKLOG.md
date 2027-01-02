# What the graph could not tell

The tool's single backlog, for all its hosts. Each time `graphe` is not
enough and a search is done by hand (grep, sed, reading), an entry here: the
host, what we were looking for, what the graph answered, how we found it.
Material to improve the tool later (the user's request, 2026-11-02).

A settled entry moves to "Settled", with the commit. The entries settled
before T-0003 come from Grid Zero, and their commits are Grid Zero's.

## Open

- **Whether the graph makes an agent's work better is not measured.** [T-0156, T-0175]
  (graphe, a review the user passed on, 2026-12-08) README compares one `explain` with
  one grep; `scripts/agent_usage.py` (T-0123) counts how agents consult
  the graph. Neither says whether an agent with graphe succeeds more, or
  cheaper. The review: about fifty real tasks on several hosts, each run
  with and without graphe, measuring success, broken tests, regressions,
  tokens, time, tool calls. To weigh: the tasks (the sample hosts' merged
  pull requests replayed from their parent), the runs per task, the cost.
  Triage (2026-12-08): `ready-for-human`, the tasks, agent, runs and
  budget being the user's choice.
  Roadmap (T-0167, 2026-12-09): the shape is T-0162's; T-0156
  (`ready-for-agent`) builds the harness and runs the pilot, T-0175
  (`ready-for-human`) the full set on Django and gitea.
  Pilot (T-0156, 2026-12-10): `scripts/agent_gain.py`, 10 Django tasks ×
  2 arms × 3 runs, Sonnet 5.5 headless. Resolved 53% (16/30) in both
  arms; with graphe, $0.205 more per task, cache-adjusted (+43%, paired
  Wilcoxon p = 0.010), dearer on 8 of 10 tasks: the hook's line and the
  skill's description add 1.6k tokens a turn, and the runs take more
  turns and tool calls. Miller's sizing, for a 20% cost difference: 67
  tasks × 2 arms × 3 runs, about 400 runs, $230 cache-adjusted, 7
  five-hour windows of the subscription. T-0175 held until T-0176 is
  answered (the user, 2026-12-10): its answer is a third arm, which the
  full set then measures; budget and size are decided then.
  T-0176 answered (2026-12-14): two of the pilot's flaws bias its cost
  against graphe (the skill list varied between runs, each `explain`
  rebuilt the graph); T-0177 (#234) fixes the harness and redoes the
  pilot, the new reference. T-0175 now waits for T-0178 (#235), then
  runs two arms: without graphe, and T-0178's hook if it merged.
  Pilot redone (T-0177, 2026-12-15; #234's results comment): one skill
  list, the graph built in each run's tree, Claude Code frozen in
  `--work`. Resolved 53% without, 57% with; with graphe, $0.137 more
  per task (p = 0.020), the fixed overhead +231 tokens (not 1.6k).
  Miller's sizing for a 20% cost difference: 15 tasks (not 67).
  Full set (T-0175, 2026-12-15; #230's results comment): 20 new Django
  tasks, without graphe and T-0178's hook, 3 runs each. Without $0.564
  a run, 43% resolved; hook $0.578, 40%, the same tasks resolved;
  paired +$0.014 a task (p = 0.76). Graphe does not win: promotion
  (T-0166) and the incremental build stay set aside. Left: gitea,
  waiting for a Go miner in the harness.
  Grilling (the user, 2026-12-20): the agent's gain leads; recall is
  worked only where it weighs on it. Django is the worst ground (recall
  62%, the test hint wrong on 13 of 17 edited nodes) and the agent called
  graphe in 5 of 60 runs, so the next measure is gitea (recall 100%),
  with a third arm told to use graphe (a `CLAUDE.md`), the ceiling.
  T-0186 (#258): the hook tells an absence with the unattributed calls of
  its name. T-0187 (#259): the harness reads gitea (unit tests, the issue
  as prompt, Go portable) and gains the "instructed" arm. T-0188 (#260):
  20 tasks × 3 arms × 3 runs, about $100, its rule written before the
  runs (p < 0.025 per comparison). The Kotlin reader and the sort of
  Django's 13 nodes wait for its result.
  Result (T-0188, 2026-12-24; #260's results comment): resolved 65% in
  all three arms, the same tasks. Instructed $0.440 a run against $0.544
  without (−19%, p = 0.008), graphe called in every run; hook $0.603
  (+11%, p = 0.021), graphe called in 2 runs of 60. By the rule: the
  graph helps, its adoption is the problem. T-0189 (#264): the agent
  consults the graph unprompted. T-0190 (#265): the harness stops on an
  authentication error (15 empty runs, removed and run again). The
  Django sort becomes the next measure's lever.
- **How right the graph is, nobody measures: neither its false links nor
  its missed ones.** [T-0168] (All hosts, the user's request, 2026-12-07) A
  direction: a benchmark that gives, per reader and per relation (`calls`,
  `imports`, `contains`...), the false positives, the false negatives and
  the share of the host's real relations the graph covers. Today the
  checks are by hand and one-off (the 48 `calls` T-0099 checked on
  Django), and a link's `confidence` says how it was found, not whether it
  is right. To weigh: a ground truth per language, from a compiler-based
  indexer (SCIP, an LSP; "A receiver's type, which a compiler-based
  indexer knows, is not used") or from samples labelled by hand; the score
  kept per host and per commit, so that a reader's change shows what it
  gains and what it breaks; the sample hosts of "Too few hosts measure the
  readers" as its corpus.
  graphe, a review the user passed on, 2026-12-08: a link should say how it was
  resolved, not only how sure: a link T-0148's narrowing chose (the
  caller's class, its file) and one a unique name gave are both
  `INFERRED`; the review proposes an `evidence` per link. It ranks this
  entry first (P0).
  Roadmap (T-0167, 2026-12-09): the shape is T-0160's; T-0168 builds it.
  `evidence` waits on its scores: a ticket if the links narrowing chose
  and those a unique name gave differ by more than 10 points of precision
  on a host, else ruled out.
  Built (T-0168): `scripts/accuracy.py`, 96 labelled sites per host;
  `calls` precision and recall: django 100% and 62%, gitea 100% and
  100%, guava 100% and 17%. No false link; the missed in-host sites
  mostly need a receiver's type (39 of 162), then a framework's link
  (10, all Django's managers), guava's two source trees (11), a star
  re-export (5), a file that does not parse (2). `INFERRED` by
  narrowing 8/8 (guava only), by a unique name 6/6. Left: `imports`, `contains`.
  Measured, final only after the user's audit of the 60 sites drawn (20
  per host; more than 2 disagreements in 20 redo a host's labels,
  T-0160): `evidence` would be ruled out, its halves not differing by
  more than 10 points (guava 8/8 and 1/1; django and gitea have no
  narrowing half). A receiver's type is the largest cause of the missed
  sites, 39 of the 162 in-host (24%; django 13%, guava 58%). A
  framework's link is 16% of django's in-host sites but 6% over the three
  hosts: whether the bar of about 10% is read per host or pooled is the
  user's call.
  Audited (2026-12-16): the 60 sites agree with their labels, so the
  scores are final (`audited: true` in `tests/accuracy/`). Claude did the
  audit at the user's request, so an agent checked an agent's labels.
  `evidence` is ruled out. The receiver's type opens T-0179's grilling
  ("A receiver's type, which a compiler-based indexer knows, is not
  used", below). A framework's link is ruled out, the bar read over
  the three hosts (6%).
  guava's two source trees: T-0180 takes a class path's nearest
  declaration (the longest shared folder, then the shortest source
  root), the user's choice on 2026-12-16, since every class T-0180
  resolves on guava is declared in both trees.
- **What a change probably breaks is not told: only who calls what.** [T-0172, T-0174] (graphe,
  the user's request, 2026-12-03) A direction: an impact graph that gives a
  change's likely consequences, the functions it affects, the tests that
  cover them and the API it may break. `graphe affected [REV]` (T-0075)
  maps a diff to the nodes it touches, the definitions it removes and their
  callers to `--depth`, but tells neither the tests among them (a test is a
  node like another) nor what is public (a host's API, an exported name).
  To weigh: the tests a change reaches, by the callers' files or by a
  language's test conventions, and a signature or a removal that callers
  outside the host would see. The tests: T-0125, by the graph's calls and
  the files' and names' conventions. Left: the API, which needs each
  reader to know what is public (Python's `_`, Go's capital, Rust's `pub`,
  JS's `export`, Java's `public`).
  Widened (the user's request, 2026-12-07): beyond functions and tests,
  the modules and the behaviours a change may affect. `affected` lists
  nodes; it neither groups them by module nor says what the user would
  see change. To weigh: the reached nodes summed per module or community,
  and a behaviour told by what the graph already holds of it: the texts
  displayed and the literals in the reached bodies, the names of the
  tests that cover them.
  Roadmap (T-0167, 2026-12-09, from T-0163): `affected` summed by area,
  T-0172; the texts and literals it reaches, T-0174, held until T-0156's
  pilot shows whether an agent calls `affected`. The API a change may
  break is set aside until a library host (protobuf, guava, libsignal)
  asks what a change breaks for its users.
  Partly settled by T-0172 (05f187b): `affected` opens with a line per
  area, `explain .`'s: the nodes touched, their callers summed by the area
  they lie in, the tests that reach them; the nodes and each one's callers
  with `--all`. Left: the behaviours (T-0174) and the API.
  T-0156's pilot (2026-12-10): no run called `affected` (13 of the 30
  runs with graphe called it, every call an `explain`), so T-0174 goes
  back to triage, its gate unmet.
  T-0174 set aside (#229 closed, the user, 2026-12-16): no `affected`
  call in 150 runs with graphe (both pilots, T-0178's arm, T-0175), and
  the hint before an Edit, the one channel left, changed neither cost nor
  tasks resolved (T-0175). The reach it would build on is mostly empty on
  Django: of the 17 nodes T-0175's agents edited, the hint said "no test
  reaches it in the graph" for 13 and "no caller in the graph" for 7,
  while each of those 13 tasks has a fail-to-pass test through the
  changed code ("A receiver's type... is not used"). It returns as a
  fresh ticket if an agent calls `affected`, or if a measure shows the
  hint gains, once the tests a change reaches are found.
- **The agent consults the graph only when it thinks of it.** [T-0177, T-0178] (graphe, the
  user's request, 2026-12-03) A direction: the agent uses the graph during
  its work, without the developer naming a command. The PreToolUse hook
  (T-0077, `graphe hook`) goes that way: before a Grep, or a `grep` or `rg`
  through Bash or PowerShell, it names `graphe explain` when the pattern is
  a name the graph knows. It covers Claude Code only (BACKLOG.md, "The
  skill reaches Claude Code alone"), and only searches: not a Read of a
  file the graph could have pointed into, nor the moment an agent plans a
  change (`affected` before an edit). To weigh: the other tools a hook can
  precede, and a short context the graph gives at a session's start.
  Set aside (T-0167, 2026-12-09) until T-0156's pilot: a grilling ticket if
  the agent with graphe calls it in fewer than half of its runs, its
  answer then a third arm on the harness.
  The trigger fired (T-0156's pilot, 2026-12-10): the agent with graphe
  called it in 13 of its 30 runs, every call an `explain`; the skill was
  never loaded. T-0176 (#233), a grilling ticket: how graphe reaches the
  agent without a named command, its answer a third arm.
  Answered (T-0176, 2026-12-14): every one of the 13 calls came right
  after a grep the hook held; the plain hints, the session-start line and
  the skill drove none. The third arm, judged on cost: before a Grep on a
  name the graph knows, the hook lets it run and adds the answer (the
  definition's file:line, its callers by area); before a file's first
  Edit, what the change reaches; both from an index computed at build.
  Read, Glob, the session-start line and the skill unchanged. T-0177
  (#234) redoes the pilot first, T-0178 (#235) builds the hook and runs
  the arm; it joins master if it costs no more than the redone pilot and
  resolves no fewer tasks.
  Pilot redone (T-0177, 2026-12-15): the "with" arm $0.748 a run, 57%
  resolved; 13 of its 30 runs called graphe again, all `explain`, the
  skill never loaded; 1.40 holds and 1.83 hints a run (a hint reaches
  the model in `claude -p`: verified).
  T-0178's hook (merged, #238): on the pilot's tasks $0.618 a run, 60%
  resolved, $0.130 less than "with" (p = 0.037). On T-0175's full set
  (2026-12-15): 2.6 hints a run, 0.7 before a first Edit, no hold; the
  agent called graphe in 5 of 60 runs. It costs what no graphe costs
  (+$0.014 a task, p = 0.76) and resolves the same tasks: the hints
  neither save nor hurt.
  T-0189 (2026-12-25): the channel decides, not the words. Of gitea
  tasks run for their first turns (Sonnet 5.5), told to use graphe by the
  session-start line (an order, or a statement as the hooks' documentation
  advises) 1 run of 9 called it, beside the prompt (`UserPromptSubmit`) 0
  of 10; by `CLAUDE.local.md` 5 of 5, by `CLAUDE.md` 60 of 60 (T-0188). A
  plugin's own `CLAUDE.md` is not loaded. So `graphe install` writes the
  lines in `CLAUDE.local.md` (the user's choice: personal, out of git).
  Left: an agent other than Claude Code; a host where nobody ran `graphe
  install`; the hook's hints, which alone cost 11% more (T-0188): T-0223
  (#333, 2027-01-02) measured the instruction with and without them on
  the same 20 tasks: $0.462 a run with, $0.448 without (p = 0.93), the
  same tasks resolved. By its rule they go, in a ticket of its own.
- **The hook points to the nodes of a name, not to where a word is used.**
  (graphe, 2026-12-08, T-0155) Looking for how a contribution's
  `generated` key reaches REPORT.md, a grep for `generated` was held:
  the hook named `explain` on go.py's field `File.generated` and on a
  test's local, neither the answer. `graphe search generated` would have
  given it (`cli._generated`, the string `"generated"` in each
  `contribute`); found by grepping once the hold passed. When a name
  held is also a string literal or a dict key of the graph, the hook could
  name `graphe search` beside `explain`.
  Since T-0178 the hook holds no grep, so the literal is found all the same;
  its hints cost (T-0188), so one more waits for a measure.

- **Windows Defender at times rescans a host's sources: 10 to 16 s a build.**
  (Django, sample host, 2026-11-29, T-0111) In 4 of 27 timed builds, the
  `.py` reads took 9.8 to 16.2 s against 0.5 s, the Python reader's or the
  core's (`enrich` 14.4 s against 3.5), MsMpEng at 33 to 51%, once with
  `graphe/cache` excluded; Defender's recording of one gives 2336 `.py`
  scanned in 10.4 s. A cold build so hit took 52.2 s, its reader 35.2 s:
  the slow cold build of the entry T-0111 settled. What triggers the rescan
  is not measured; excluding the host's folder would avoid it, its files
  then unscanned. A Defender recording around a slow build without a fresh
  cache would tell the trigger.
- **On a large repository, a stale query still waits for the whole
  resolution.** (Django, sample host, 2026-11-25, T-0026) ~68 s per stale
  query on this machine: each Python file's definitions are cached, but the
  resolution across modules is redone in full. Only an incremental build
  (the resolution redone where a change reaches) would cut it: a large
  change, its own ticket if a host of Django's size comes. protobuf's C/C++
  has no cache of its own (the generic reader about 8 s of its build).
  graphify (compared 2026-11-27) re-extracts only the changed files
  (`--update`) and has a watch mode; whether its resolution across files is
  incremental too was not checked. `docs/research/similar-tools.md` (idea 8):
  key each file's cache on its git blob id, and re-resolve only the sites
  whose name's definitions changed (CodeQL's overlay analysis, Glean's
  ownership). Set aside on 2026-11-27 (T-0071) until such a host comes.
  The full build's serial part after the readers (T-0088 runs them at
  once): on protobuf, under load, the communities 11.6 s and the core's
  enrichment 11.1 s of 53.5 s, which T-0090 and T-0091 cut.
  graphe, a review the user passed on, 2026-12-08: ranks an incremental build
  P1, for a graph many agents consult at once; the set-aside stands.
  Set aside (T-0167, 2026-12-09) until the agent-gain measure's first win
  (T-0175): large hosts and many agents come with strangers, who are not
  courted before it. It becomes a grilling ticket then.
  Fired by T-0188's win: T-0218 (#316) asks whether, and how far, a build
  redoes only what a change reaches; it holds the measures, the
  constraints and the limits known on 2026-12-29. Its prototype rebuilds
  Django in 8 s for 23.5, right but for one verdict on 48 commits and 16 edits
  made to defeat it; 14 of the 48 gain little or nothing, and the state it
  keeps adds 7 s to a whole build. On hold until a large Python host is in
  daily use.
  T-0217 (2026-12-29) cut what follows the readers, the floor of a partial
  build: medians of three alternated builds, efcore 18.9 -> 11.8 s, Django
  10.8 -> 6.6; one pair, protobuf 13.8 -> 7.6, bevy 6.1 -> 3.6, gitea 4.6
  -> 2.9. `graphe.json`, REPORT.md and the hook's index are the same. It
  was work done again: a file's path tested for each of its nodes, a line
  read for a language that has no variable, the callers walked node by
  node, a last collection of all the build made. Left on efcore, in
  seconds: the enrichment 3.3, the communities 2.2, the index 2.0,
  `json.dumps` 1.1, the insertion 0.8, the report 0.8, the sort 0.6, spread
  thin. Limits: one machine, Windows; the garbage of a rebuild stays in
  memory until the query that asked for it ends (Django 1.2 GB for 0.3,
  under the build's own peak of 1.4). REPORT.md and the index are not the
  same from one build to the next, before as after: some of their lines
  follow the order of a set.
- **A Go generic method is no node.** [T-0127] (gitea, sample host, 2026-11-19,
  T-0031, T-0039) `tree-sitter-go` 0.25.0, the last on PyPI, knows neither
  `new(expr)` nor generic methods (`func (f *Flash) Error[T ...]`). Since
  T-0039 the 47 files with such syntax are read for their valid part, but
  the 7 generic methods (`Flash.Error`, `Warning`, `Info`, `Success`,
  `Context.JSONError`, `JSONErrorWithField`, `RenderWithErrDeprecated`) are
  lost in their error node: their calls are their file's, their callers
  not linked to them (`f.Error` is `common`, `Info` `ambiguous`, `Success`
  linked to gitea's other `Success`, the others `external`). A newer grammar
  would avoid it. T-0127 closed `wontfix` (2026-12-08): reopen it when a
  `tree-sitter-go` newer than 0.25.0 is on PyPI.
- **A document's name loses its link when another language defines it too.** [T-0134]
  (protobuf, sample host, 2026-11-19, T-0034) The C/C++ definitions made 21
  `names` links of its documents (`cmake/README.md`, `docs/design/editions/*.md`) ambiguous (`has_presence`,
  `check`, `packed`, until then Python's or Java's only): the core links a
  name a document cites only when one node bears it. Preferring the
  language a document's code block or path names would keep them. C# (T-0035)
  made 4 more ambiguous (`docs/design/editions/*.md` naming `Syntax`,
  `Edition`, `IsValid`, `Feature`). Swift (T-0037) made 3 of libsignal's
  ambiguous (`doc/src/net/chat.md` naming `connectAuthenticatedChat`,
  until then TypeScript's; `description`, `metadata`).
  T-0110 prefers the languages a document's fences, else its folders, name
  (two at most): 3 links gained, none of these 28. Their documents
  (`docs/design/editions/*.md`, `cmake/README.md`) have no language folder
  and their fences none (`proto`, `bash`), or C++, which bears the name twice
  (`docs/implementing_proto3_presence.md`: `has_presence` in a `.cc` and a
  `.hpp`), or several (`doc/src/net/chat.md`: Kotlin, Swift, TypeScript,
  both `connectAuthenticatedChat` kept); a name
  in a code block has no backticks, so a block's own fence hints nothing.
  What would: a file name (`cpp-apis-for-edition-zero.md`), the nearest
  fence before the name, or the code a document's blocks call.
  T-0146's hosts (2026-12-08): the names a document cites whose candidates
  span several languages, the ceiling of any hint, are 64 on protobuf and
  flatbuffers, 21 on rails, 12 on libsignal, 10 or fewer elsewhere; the
  nearest fence before the name settles 1 on all 26 hosts. Documents lose
  names within one language instead (rails 2242). T-0134 closed `wontfix`
  (2026-12-08): reopen it if a host loses about a hundred across languages.
- **C#'s generated messages make their methods' names ambiguous.** [T-0135]
  (protobuf, sample host, 2026-11-19, T-0035) Every generated message
  defines `WriteTo`, `Clone`, `CalculateSize`, `MergeFrom` (about 348 each),
  and `output.WriteRawTag` (2449 calls) has 3 definitions
  (`CodedOutputStream`, `WriteContext`, `WritingPrimitives`): 19463 of the
  35466 C# sites are `ambiguous`. The copy of the tests in
  `csharp/compatibility_tests/v3.0.0/` (28 files) accounts for 756 of them
  only. Linking `output.WriteRawTag` needs the receiver's type: a dedicated
  C# reader (ADR 0003). T-0079 (2026-11-27) names its 46 generated `.cs`
  (up to 6685 ambiguous calls on their names each, the methods every
  message defines; 43 in the `exclude` line): it takes `ambiguous` 19499
  -> 2626, but the sites 35466 -> 10169, most of protobuf's C# being
  generated.
  T-0146's hosts (2026-12-08): the hand-written C# hosts have no generated
  message, yet Newtonsoft.Json leaves 55% of its C# sites `ambiguous`,
  efcore 53% (515534 sites): a library's `Assert` and an alias (below), then
  the receiver's type (`Property` 12815 sites over 98 definitions). T-0135
  closed `wontfix` (2026-12-08): protobuf's messages are the host's
  `exclude`; a dedicated C# reader is T-0120's question for C#.
- **Ruby's message classes are built at run time.** [T-0136] (protobuf, sample host,
  2026-11-19, T-0036) A message's fields are read through `method_missing`
  (`m.repeated_string`, 171 sends `external`), and the message class is
  `Class.new(..) do` in `ffi/message.rb`, its 41 methods named `Descriptor`'s
  (`Descriptor.encode`): `TestMessage.encode` is ambiguous between it and
  `Google::Protobuf.encode` (90 sends `encode`, 83 `decode`). Naming a class
  built by `Class.new` after what it is assigned to would need code of its
  own: a dedicated Ruby reader (ADR 0003).
  T-0146's hosts (2026-12-08): rails builds 43 classes by `Class.new`
  assigned to a constant, 18 with a body (most are `X =
  Class.new(StandardError)`), httparty 2, faker none. T-0136 closed
  `wontfix` (2026-12-08): protobuf's runtime is the case.
- **Swift's FFI conformances make their methods' names ambiguous.** [T-0138]
  (libsignal, sample host, 2026-11-19, T-0037) Each of libsignal's 134
  `extension SignalMutPointerX` / `SignalConstPointerX` defines `toOpaque`
  and `const`, each converter `convertReturn` and `emptyFfiReturn` (about
  160 each): `nativeHandle.const()` (475 sends) and `convertReturn` (545)
  are not attributed, 2598 of the 8213 Swift sites `ambiguous`. Linking
  them needs the receiver's type, or the protocol's requirement as a node:
  a dedicated Swift reader (ADR 0003). T-0081 (2026-11-27) makes a protocol's
  `func` requirement a node its conformances override: `const` (475 sites)
  goes to `SignalMutPointer.const`, `emptyFfiReturn` (164) and `convertArg`
  (76) to `NiceReturnConverter`'s and `NiceArgConverter`'s, 1161 Swift call
  sites more, `ambiguous` 2598 -> 1477. Left: `toOpaque` (8), required by
  both `SignalMutPointer` and `SignalConstPointer`, needs the receiver's
  type; `convertReturn` (545), because the test helper `UneraseType`
  (`ChatServiceTestBase.swift`) defines one without conforming to
  `NiceReturnConverter` (its generic parameter does): leaving out a test
  file would settle it, the host's choice.
  T-0146's hosts (2026-12-08): the hand-written Swift hosts have no FFI
  conformance; swift-nio leaves 51% of its Swift sites `ambiguous` (`wait`
  1920 sites, `EventLoopFuture`'s and 3 others), swift-package-manager 36%
  (`appending` 3610 over three path types): the receiver's type. T-0138
  closed `wontfix` (2026-12-08): its rest is libsignal's 8 `toOpaque` and
  the host's choice of a test file.
  T-0206 (2026-12-27): the receiver's type is read (`graphe/swift.py`):
  `self`, `super`, a type, and a property, a parameter or a local with a
  written type or built by `X(..)`. `ambiguous` 21159 -> 15327 on swift-nio,
  25081 -> 20227 on swift-package-manager. Left to the name: what a call
  returns (`let x = f()`, `a.b().m()`, about 2900 `ambiguous` sites on
  swift-nio by the chained form alone), a closure's parameter, `if let x`,
  an implicit member `.m()`, a bare call, an alias's type, and a send whose
  type has an unseen superclass or an outside protocol the host extends.
- **A Kotlin file with a soft keyword used as a name is skipped whole.** [T-0142]
  (protobuf, sample host, 2026-11-19, T-0038) `tree-sitter-kotlin` 1.1.0
  does not read a soft keyword used as a name (`by = "foo"`, the "evil
  names" tests `Proto2Test.kt`, `Proto3Test.kt`, `Proto2LiteTest.kt`): 3 of
  protobuf's 23 Kotlin files are skipped and named at each build. Being
  `tolerant` would turn a test class's methods into functions (the error
  node holds the whole class); a newer grammar, when one is published. Its
  other blind spot, the trailing comma, is settled (T-0109, below). T-0142
  closed `wontfix` (2026-12-08): reopen it when a `tree-sitter-kotlin`
  newer than 1.1.0 is on PyPI.
  The hosts of T-0146 (2026-12-08) show more of its blind spots: ktor
  skips 84 of its 2653 Kotlin files (Kotlin 2.2's context parameters,
  `context(c: CodeGenContext)` before a `fun`, and its `$$"""` strings
  among them), okio 5 of 327, moshi 2 of 99 (`public sealed class
  JsonReader : Closeable`, its first error); each build names them.
- **The skill reaches Claude Code alone, and only for the questions it names.**
  [T-0077] (graphe, the user's request, 2026-11-27) Widen when the skill is used, and
  ship it to the other agents (Codex, Cursor, Copilot, Gemini CLI): today a
  Claude Code plugin, the others a README line to copy `skills/graphe/`
  (T-0053). Preset's plugin carries Codex and Cursor manifests beside Claude
  Code's (T-0049): the same, one manifest per agent, the skill's text kept
  neutral (T-0048).
  graphify (compared 2026-11-27) does both: `graphify install` detects the
  assistant (20+), and on Claude Code its hooks fire before Grep, Read, Glob
  and Bash's `cat`/`head`/`sed -n` to nudge toward the graph (a `--strict`
  mode, `GRAPHIFY_HOOK_NUDGE_CAP` nudges, reset by a `SessionStart` hook on
  `compact`). A PreToolUse hook of ours would reach the questions the
  description does not name: done by T-0077 (`graphe hook`, Grep and
  `grep`/`rg` only, no cap). The other agents: settled by T-0078 on paper, a
  root `plugin.json` (Agent Plugins: Codex, Copilot CLI, Cursor), Codex's
  `.agents/plugins/marketplace.json`, Gemini CLI's `gemini-extension.json`,
  one skill text, each manifest at the package's version (check_release.py).
  Waits on users' reports: whether each installs and triggers the skill
  (README: untested), whether Codex accepts a marketplace entry at its own
  root (`./`, no example in its docs), and Cursor's GitHub import, which wants
  a `.cursor-plugin/marketplace.json` whose root source is undocumented (left
  out: Cursor takes a local clone or `~/.cursor/skills/`). The hook stays
  Claude Code's. The entry stays open until those reports come.
- **A query needs a Bash permission, or it falls back to grep.** (graphe,
  comparison with graphify, 2026-11-27) Without `Bash(graphe *)` and
  `PowerShell(graphe *)` in `permissions.allow`, each query asks for approval
  and a headless `claude -p` greps instead (README). graphify serves its
  graph over MCP (`query_graph`, `shortest_path`, `get_neighbors`,
  `get_node`): an MCP server of ours (explain, callers, path, search) would
  reach the agents that speak MCP. It would still need a rule
  (`mcp__graphe__*`, as CodeGraph's README suggests), one for every OS rather
  than a Bash/PowerShell pair (`docs/research/similar-tools.md`, idea 4). Set
  aside on 2026-11-27 (T-0071) until an agent without a shell needs it.
  graphe, a review the user passed on, 2026-12-08: ranks an MCP or local API P1,
  a structured query (`impact`, a target, a depth, what to include) as a
  contract that does not depend on how an agent phrases its searches;
  the set-aside stands.
  Set aside (T-0167, 2026-12-09) until an agent without a shell is used by
  the user or reported by a user. The agent-gain harness skips
  permissions, so it cannot show this need.
- **A receiver's type, which a compiler-based indexer knows, is not used.** [T-0179]
  (graphe, comparison with similar tools, 2026-11-27) Most open entries on
  receivers (Java's abstract methods, C#, Go's packages, Kotlin's
  extensions) would be settled by a SCIP index (scip-java, scip-go,
  rust-analyzer, scip-dotnet), mapped onto graphe's nodes by file and range
  (`docs/research/similar-tools.md`, idea 9). The indexers need the host's
  build environment, which ADR 0002 set aside for the TypeScript compiler,
  and an index goes stale between runs. A local extension (ADR 0001) first,
  if a host has an index; set aside on 2026-11-27 (T-0071).
  Go's packages and receivers are read without an index since T-0118 and
  T-0119 (the Go reader, on tree-sitter): on gitea, 76588 sends and calls
  linked for sure, 2592 left by name.
  Set aside (T-0167, 2026-12-09) until the accuracy benchmark's first
  scores (T-0168). Sorted by cause, as for the presets above: a grilling
  ticket if a receiver's type covers the most missed or false sites, ruled
  out if it stays under about 10% of the in-host sites.
  Fired (T-0168 audited, 2026-12-16): 39 of 162 in-host sites (24%), the
  largest cause. T-0179 (#242) settles where a receiver's type comes
  from, dedicated readers or a SCIP index, and answers T-0120 with it.
  The tests a change reaches (Django, T-0175's runs, 2026-12-16): of the
  17 nodes the agents edited, the hook's hint named tests for 4; for 13
  it said "no test reaches it in the graph" (7 with no caller), while
  each of those tasks has a fail-to-pass test through the changed code,
  turned green by the agent's edit in 7. Read on one, django-37145:
  `BaseModelFormSet._construct_form`'s one caller is a subclass's
  override; `BaseFormSet.forms` calls `self._construct_form`, linked to
  the base's method, not to the overrides a `self` call may reach. The
  others, unread: the ORM's `self.query.add_ordering(...)` (a receiver
  held in an attribute), `path()` through `partial(_path)`. Sorting the
  13 by cause would say which link would give the hint its tests.
  Answered (T-0179, 2026-12-16): dedicated readers on tree-sitter, not
  SCIP (ADR 0003, amended), each accepted on its host's recall in the
  benchmark. Java first: T-0180 (#244), then T-0181 (#245). Rust and
  Kotlin follow if Java raises guava's recall by 30 points or more.
  Python: once T-0181 is accepted, the 13 nodes above are sorted by
  cause; a ticket if a receiver's type or an override's dispatch covers
  most of them, else ruled out. SCIP returns if a dedicated reader
  plateaus on what only a compiler resolves.
  T-0180 (2026-12-16): the Java reader's imports, package and inheritance
  alone raise guava's recall from 17% to 49% (26/53), precision 100%;
  whether T-0179's trigger fires (30 points, T-0180 and T-0181
  together) is T-0181's closing comment to say.
  T-0181 (2026-12-17): the receiver's type raises it to 94% (50/53),
  precision 100%: 17% -> 94%, 77 points, the trigger fires (tokio joins
  the benchmark, Rust follows; Kotlin behind its own labelled host). The
  3 missed are in files that do not parse (`Preconditions.java`,
  `EqualsTester.java`). Django's graph is identical, so the hook's hint on
  T-0175's 17 edited nodes is unchanged (tests named for 4): the 13 are
  Python's to sort by cause, as above.
  Sorted (2026-12-25), by running each task's fail-to-pass tests under a
  profiler and comparing the real stacks with the graph's calls. The hook
  arm's transcripts name 16 nodes told "no test" (counted by hint, a node
  and its methods apart, where the entry above says 13). The missing
  link nearest each node:
  an override's dispatch 5 (`self.m()` linked to the base's method alone:
  `_construct_form`, `get_prep_lookup`, `resolve_expression_parameter`,
  `_apply_rel_filters`, `_create_test_db`, this last by the simulation,
  no test in its stack); a receiver's type 5 (`clone.query.set_values()`,
  `.add_filtered_relation()`, `.add_ordering()`, a local `compiler`, a
  list's element); a class held in a value 2 (`_iterable_class`,
  `RelatedPopulator` and its `__init__`); a registry, a signal, a
  `partial` 3 (`now`, `rename_permissions_after_model_rename`, `_path`); a
  chain off a manager 1 (`totally_ordered`). The two causes T-0179 names
  are nearest for 10 of 16, but adding their links to Django's graph
  (simulated, `__init__` and `super().m()` apart) gives a test to 5 of 16
  only: 2 by the overrides, 3 by `query`'s and `compiler`'s types. The
  others miss several links, or lie further than `TEST_DEPTH` (4): 8 of
  the real stacks are longer. Over all of `django/`, the overrides raise
  the functions a test reaches from 3314 to 4410 of 9559 (+33%), the two
  types to 3338. So the lever is `overrides` from the Python reader, for a
  concrete base method too (the query side reads the relation since
  T-0081); its cost, callers marked `?` that may never run the override,
  is to measure.
  T-0191 (2026-12-26): the Python reader draws `overrides`. By the name
  alone, 4427 functions reached, but 13 of 40 gained callers drawn could
  run the override (`RequestFactory().get()` never runs `Client.get`,
  `JSONField`'s `self` never `IntegerField`'s method). With the
  receiver's class on each call, 37 of 40, and 4118 reached (+24%); the
  3 false: the override's class overrides the caller too (a file
  session's `asave`). That check draws callers wrongly kept, not callers
  wrongly left out: a review found 10 such cases, 9 fixed. Left: the
  receivers' types, a class held in a value, a registry, `super().m()`
  run in a subclass of several classes.
  T-0202 (2026-12-27): sorted on Django, 16425 sends on an attribute of no
  type bear one of our names: 13954 on an attribute its class does not have
  (a manager, `_meta`, a descriptor: a framework's link), 1435 through a
  parameter with no annotation, 324 a subscript (`connections[alias]`), 240
  an element or an unpacking, 23 a property whose setter hid its getter.
  Some 1000 more were wrongly `external`: 980 on `self.engine`, set by a
  decorator's wrapper, 38 on a clone (`self.__class__()`). Read since: the
  setter, the clone, the wrapper; 1412 `calls` gained, recall 62% to 64%.
  Left: the parameters (their callers' arguments would tell), the
  subscripts, `x = property(get_x)` (168 getters read, no receiver typed),
  `None` first and a class after (`x = None`, then `self.x = C()`; 9 calls),
  `obj.__class__ = C` (tried: some 20 links, but wrong under an `if`, on an
  imported object and in a closure), an attribute another object sets
  (`t.db = F()`, against a wrapper's).
  T-0204 (2026-12-27): star imports are read, by `__all__` (a literal, `+=`,
  another module's) or the public names, in Python's order. On Django the
  sites `absent` go from 9891 to 4001, `models.CharField(..)` and its kin
  for most; 2296 `calls` and 6355 `uses` gained, recall 64% to 74%. Not
  read: an `__all__` built otherwise (`.append`, a comprehension), a star
  import under a `with`, a chain of some 300 of them. Left as before: a model's `categories =
  ManyToManyField(..)` read on an instance is typed as the field, not the
  manager its descriptor gives, so `self.a1.categories.values_list()` is
  `absent`.

## Settled

- **A string two languages share counts in an area's links.** [T-0222] (Grid Zero, 2026-12-30)
  `explain .`, REPORT.md's areas and the page put a `value` node in the area
  of the first Python file that writes the string: a link to `"collapsed"`
  read as `godot/audio/ -> simulation/game/scenario.py`, then
  `fil_de_partie.py` once that file existed, `sons.gd:32` unchanged. Found by
  reading the graphs of both versions, for `graphe diff` (T-0220).
  Settled by T-0222 (2026-12-30): the kinds outside the code are in no area,
  whatever their file (`_area_of`), a document in a tests folder too.
- **A Java send to a library is linked to a Kotlin definition of its
  name.** [T-0139] (protobuf, sample host, 2026-11-19, T-0042) Since Java and Kotlin
  are one entry, protobuf's Java `any.unpack(X.class)`, its generated
  `Any`'s, is a `calls` link to its Kotlin `inline` extension
  `ProtoAny.unpack` (3 links, 8 sites). Reading the receiver's type would
  drop it. Kotlin's standard types in the other direction are settled
  (T-0108, below).
  T-0146's hosts (2026-12-08), read by target: moshi 570 Java-to-Kotlin
  sites, 260 of them false, `reader.getPath()` (Kotlin's property `path`, no
  node) to `JsonScope.getPath()`; okio 13, 10 false (`ByteString.encodeUtf8`
  to a benchmark's helper, its `ByteString.kt` skipped; `channel.position()`
  to `FileHandle.position`); libsignal 140, mostly right. Three causes: a
  Kotlin property read as a Java getter, a skipped Kotlin file (T-0142), a
  JDK receiver. T-0139 `ready-for-human`.
  Settled by T-0181 (#245) when it lands (T-0179, 2026-12-16): a Java
  receiver of a type outside the host is `external`, one of a host type
  without the method gets no link. T-0139 `needs-info` until then.
  T-0181 (2026-12-17): moshi's 260 `reader.getPath()` and its other
  Kotlin properties (269 sites), libsignal's (`bundle.getRegistrationId()`),
  okio's `channel.position()` are `external`; Java-to-Kotlin pairs moshi
  280 -> 937, none false in those read. Protobuf's own case is not
  settled then: `container.getValue().unpack(X.class)` starts from `TestAny`,
  a message generated at build time, absent from the repository, so
  `getValue()`'s type is unread and the send still goes by name to
  `ProtoAny.unpack` (3 pairs, 8 sites, unchanged).
  Settled by T-0139 (2026-12-30), without typing the receiver: a function or
  an extension of a Kotlin file is, to Java, a static method of the file's
  class, so a send on a value never reaches it. On protobuf, moshi, okio,
  libsignal and ktor, 9 sites went to one so, all wrong: protobuf's 8 and
  libsignal's `latch.await(..)`, to `CompletableFuture<T>.await`; they are
  `external`. The 38 others, all on moshi, by the file's class or a static
  import, are unchanged, as every other link. Left: `ByteString.encodeUtf8(..)`
  on okio, an extension a benchmark's object declares.

Settled by tickets (2026-12-28):

- **A C# file with a parameter named `async` is misread.** [T-0207] (efcore,
  sample host, 2026-12-28, T-0205) T-0205 left 12094 `base.M()`
  `ambiguous`, most behind a file with code out of any class. Counting the
  error nodes: 509 of efcore's 5957 files have one, 129 with code out of any
  class, `QueryTestBase.cs` among them. The first error of each is an
  `async` that is a name, EF Core's `bool async`, taken for the keyword.
  Settled by T-0207 (2026-12-28): told by what follows it, and parsed as
  another name (`renamed`, PHP's). 33 files keep an error, none code out of
  a class; `base.M()` still `ambiguous`: 1757. Some 90 right calls linked by
  the name alone are `ambiguous`, the other methods of their name now read:
  41 `base.M()` of a class whose base is in a file of several namespaces
  (`AdHocMiscellaneousQueryRelationalTestBase.cs`), which does not say which
  one it is in, and sends such as `ToPageAsync`. Left too: a lambda whose
  written parameters are generic (`(A a, List<B> b) => ..`), 27 of the 33
  files; a base with a copy in `eng/harness-evaluation` (341 `base.M()`,
  which went to another provider's test).
- **A C# `x.M()` goes by `M` alone, though the type of `x` is written.**
  [T-0208] (efcore, sample host, 2026-12-28) About 119000 `x.M()` of efcore
  are `ambiguous`; by a text reading, 29000 have a written type and 6700 a
  `var x = new C(..)`; on Newtonsoft.Json, 5700 and 230 of 7018.
  Settled by T-0208 (2026-12-28): `x` is its nearest declaration in scope, a
  local's, a parameter's, a field's or a property's, inherited too, and `M`
  is looked for in its type as for `this.M()`. Sites linked: efcore 17576,
  Newtonsoft.Json 5767, protobuf 18685, Scrutor 29; `ambiguous`: efcore
  203227 -> 187848, Newtonsoft.Json 7018 -> 1727, protobuf 17686 -> 2086,
  Scrutor 227 -> 198. Of those Roslyn judged on the first three, no sure one
  is wrong; 30 by name are, an extension method of the host taking the call.
  Left on efcore: 91183 on a name with no written type
  (`var x = f()`, an untyped lambda's), 27771 chained (`x.F().M()`), 19115
  whose text is cut at 60 characters, 14812 on an interface, whose method has
  no node (`IInternalEntry`), 12190 `X.M()`, 6321 bare, 4726 whose class
  has a base outside the host, or one with a copy in
  `eng/harness-evaluation` (`DbContext`), or an abstract `M`, 2133 on such a
  copy itself, 3047 whose path stops on one of these, 1453 on a library's
  type, 620 on a host's extension method. On Newtonsoft.Json, 469 on an
  `M` of the type that is abstract (`JsonReader.Read`) or has several
  overloads of the call's count of arguments (`JsonWriter.WriteValue`).
- **A bare C# call that only `object` or a library's base can answer goes to a
  host's method of that name.** [T-0211] (efcore, Newtonsoft.Json, protobuf,
  sample hosts, 2026-12-28) Against Roslyn's answers for every C# call: 450
  sites were `object`'s (`Equals(a, b)`, `GetType()`), 431 a class's with no
  relation to the caller's. Of the 431, 261 are a `using static`'s (`Assign`,
  `Condition` of `Expression`), 17 a library's base's (`Visit`, `Dispose`), 146
  a delegate's, linked to the property that holds it, as meant, and 7 an
  `x.M()` misread in the count.
  Settled by T-0211 (2026-12-28): `external` when nothing of the host can
  answer. All 450 lost their link, and 274 of the 278 a library's; no right
  link lost. The other 4 are in a class with an `M` of the call's count whose
  types do not suit (`SqlNullabilityProcessor.Visit`), or with a namesake in
  `eng/harness-evaluation`.
  Still wrong by the name in C#, sites on the three hosts, by Roslyn: 4749 of
  an `UnsafeAccessors` class of efcore, whose `extern` methods have no node;
  2051 `x.M()` of an interface, linked to the one class with a body for it
  (`IInternalEntry`); 1321 `x.M()` of a library (`SelectMany`,
  `GetConstructor`, `TryParse`); 198 bare calls of a local function, which has
  no node (`GetMethod` in `EnumerableMethods`); 30 `x.M()` of another class of
  the host, most an extension method; 21 bare ones of a base's overload, told
  by the types only (`JArray.Add`); the 4 above. Left by the name too, 25
  `base.M()` (8 on efcore, 17 on Newtonsoft.Json) whose class extends a
  library's class and is the one of the host with an `M`
  (`base.InsertItem(..)` in `InsertItem`): T-0211 reads a library's answer for
  a bare call only; most name the method they are in, so 2 make a wrong link.
  Settled by T-0213 (2026-12-29) for the first group: an `extern` method is a
  node, and of the classes of one name the file's own is meant, by namespace,
  then by folder (efcore's 14 `DataUnsafeAccessors` are all in
  `TestNamespace`). The 4749 wrong links are gone, 9327 gained, right by
  Roslyn but for 23 in `eng/harness-evaluation`'s copies: 22 it does not
  tell, and one that is right, by reading. Of the 16010 calls of an
  `extern`, 10311 reach theirs. Left: 4100 `X.M(a) = v;`, which the
  grammar reads as a declaration (`X.M` a type, `(a)` a pattern), so no call
  is seen; 1599 on a generic class, `X<int>.M(a)`.
- **A C# send on a call's value goes by its name alone.** [T-0214] (efcore,
  sample host, 2026-12-29) By a count on the tree and Roslyn's answers, 29763
  chained sends (`x.F().M()`) that reach a method of the host are
  `ambiguous`, 4635 of them an abstract or an interface's method, which has no
  node. Nearly every `F` declares a class of the host (25800 sites); one that
  returns its own type parameter is rare (100).
  Settled by T-0214 (2026-12-29): the value has the type `F` declares, through
  a `var`, an `await`, a cast. 8871 of the 29763 now reach it, 6722 sure and
  2149 by name, under the 10000 asked: 12057 start at an untyped lambda's
  parameter (`b => b.Property(..).HasColumnName(..)`), which the ticket left
  out. With the other sends the same types settle, efcore's `ambiguous` go
  from 182774 to 133044. By Roslyn, no sure link gained is wrong on efcore,
  Newtonsoft.Json and protobuf, and 13 by name are, all on efcore.
  Left, of those that have a node: the 12057, by the `Action<C>` of the method
  the lambda is given to, as T-0215 does for Rust, the largest step yet; 4198
  others, most an extension of an interface (`DbSet<T>` is an `IQueryable<T>`:
  `Include`, `ToListAsync`), a value of a type parameter
  (`Fixture.CreateContext()`), a method an interface inherits
  (`IEntityType.FindNavigation`).
- **A C# lambda's parameter without a type has none.** [T-0219] (efcore, sample
  host, 2026-12-30) After T-0214, 46081 of the 133044 `ambiguous` calls start
  at one, `b => b.Property(..)`; by Roslyn, 36278 reach a method of the host
  that has a node. Settled by T-0219 (2026-12-30): `b` has the type the method
  the lambda is given to declares, `Action<C>`, `Func<C, R>`, `Expression` of
  one. 29246 of the 36278 now reach the method Roslyn names, 20729 sure and
  8517 by name; `ambiguous` go to 97825. Of all the links gained on efcore,
  30576 are right and none found wrong: six by name differ from Roslyn, which
  lacks the Cosmos types of their arguments, and it does not judge 5103, of
  which 24 read by hand are right. Nothing is shared with T-0215: Rust reads a
  bound on the tree, C# what each file says of its methods.
  Left, about 7030: 4245 whose method gives a class of the host, 2095 of them
  in a file of several namespaces, which does not say which one a class is in,
  the others, by a sample, by overloads that do not agree (`TestAsync(Action<ModelBuilder>,
  ..)` and `TestAsync(Func<IServiceProvider, IModel>, ..)`) or by a next step
  not read (`context.Set<A>().SingleAsync()`, an interface's extension); 733 a
  type parameter of the method (`Func<TContext, Task>`, its `where` not read);
  604 a method Roslyn does not tell; 411 a library's (`Select`, `Where`); the
  rest a lambda that is no call's argument, or a delegate of another kind.

Settled by tickets (2026-12-27):

- **A Rust send through `Deref` goes by its name alone.** [T-0209] (2026-12-28,
  bevy) 23707 sends are `ambiguous`; by a text reading, 2609 of them are on a
  parameter `Res<T>` or `ResMut<T>` (`meshes.add(..)`): the reader knows the
  type and stops there. Settled by T-0209 (2026-12-28): the send goes to what
  the type derefs to, by an `impl Deref`, a `#[derive(Deref)]` or an `impl` a
  `macro_rules!` of the crate writes, `T` bound by the written type; a type that
  may have the method unseen leaves it to the name. `calls` gained and lost:
  bevy 2645 and 57, tokio 15 and 42, libsignal 6 and 1, the lost all wrong
  before. Left `ambiguous` on bevy, 20390, by the same text reading of the
  receiver: 3310 a `let` of a call's value (`world.resource_mut::<Assets<T>>()`,
  its return type a method's own parameter), 2926 a chained send, 2795 a bare
  call, 1901 a field, 1141 a pattern, 968 a closure's untyped parameter, 808 a
  parameter (a generic `T`, `Single<D>`, whose target is an associated type),
  669 a `for`, 562 a `match` arm; the rest unread by it. Not read: a macro of
  another crate, two `macro_rules!` of a name under `#[cfg]`s (bevy_render's
  `wgpu_wrapper!`), one that a macro writes, a macro's `$x:expr`, `meta`, `vis`
  or `literal`, a guard of a path that is std's or another crate's by a `#[cfg]`
  (bevy_platform's `RwLockReadGuard`), a field reached through `Deref`, an
  alias's own parameter.

- **A Rust send on a pattern's name, or on the value of a call that returns its
  type parameter, goes by its name alone.** [T-0212] (2026-12-28, bevy) 20390
  calls are `ambiguous`. Settled by T-0212 (2026-12-28): the names of a pattern
  are typed by the value it is matched to, a type parameter by the turbofish or
  the receiver's type; read too are `Self::Output`, a constant, a variant, a
  derived `default()`, a field through `Deref`, an alias's parameter. 3801 of
  them reach a host's method, 806 are `external`; 15783 are left. By the
  innermost expression whose type is unknown: 2200 a value of a type outside the
  host (its method's return type is not known, or the host gives such a type a
  method of the name), 2170 a path and no send (`Srgba::from`, several `impl`s),
  1640 a closure's untyped parameter (`|parent| ..`, told by the bound
  `FnOnce(&mut X)` of the function it is given to), 1350 a `for`'s names, 1180 a
  function sent a method (`system.run_if(..)`), 840 a known type that may have
  the method unseen (`QueryIter.count`, an `Iterator`'s), 705 a return type
  unread (`F::Mut<'_>` of `world.entity_mut(e)`, told by the argument's type),
  590 an `Option` of an unknown, 525 an operator, 470 a field of the type of a
  type parameter, 440 a written type unresolved (152 an alias of an associated
  type, `SystemParamItem`), 370 a call of a path unread (`<T as Tr>::f()`, or
  `World::new()` under a block's glob), 370 a path unresolved (133
  `DefaultPlugins`, which a macro writes), 255 a type parameter in scope, 245 a
  type of no form read, 235 an index, 230 `self` in a trait, 220 a method unseen
  on a known type, 170 the value of an `if` or a `match`; the rest, under 210
  each, about 1550. protobuf's Rust gains 9 pairs and loses 12 right ones,
  settled by luck until then: `Mut<'_, T>` is `<T as MutProtoObject>::Mut<'_>`,
  unread, and the `type Mut = ..;` of an `impl` was taken for the module's.
  T-0216 (2026-12-29) reads `<A as Tr>::Out`, its aliases and
  `<A as Tr>::f()` by the one `impl Tr for A` of the host: 7 of the 12 are
  back, sure, with 24 more on protobuf, whose `crate::` was unread for want of
  a `Cargo.toml`. The 5 others (`rust/proxied.rs:495, 522, 542, 565`) are in a
  function of any `T: MutProtoObject`: the method is that of whichever type
  `T` is, and the link to `MyProxiedMut`'s, the test's own, was a guess. On
  bevy 95 calls more reach a host's method, few for the 152 and 370 above:
  most are on a function's own type parameter, or on a type or an `impl` a
  macro writes. Left too: `impl Tr for A<u8>`, not told from `A<u16>`'s, and
  the `T` of `impl<T> Tr<T> for A`.
  T-0215 (2026-12-29) types a closure's parameter by the bound of the function
  it is given to, a `for`'s names by the `Item` of the host's `impl`: 1707 of
  bevy's 15709 `ambiguous` calls are settled, 1553 on a host's method and 154
  `external`, and as many again that were a common name's or a guess. By the
  count before it, 541 hung on the tuple of a `Query<(..)>`, some 500 on a
  host's function, some 200 on an `Option`'s method. Left, about 830 on a
  closure: 540 a send on a value of unknown type (`xs.iter().map(|x| ..)`), 65
  one of a type outside the host, 60 a closure in a field, 50 a bound that
  names a type parameter or no type; and 760 on a `for`: 530 over a value of
  unknown type, 170 over a `Vec`, a slice or an array. The item of these three
  is the next step, if a host's `callers` miss it.

- **A C# `C.M()` on a class of the host goes by `M` alone.** [T-0201] (T-0197's
  measure, 2026-12-27) Taking `C` as the class, as Java's and Rust's sends do
  (T-0080), gains 5060 `calls` more on efcore, 3338 on Newtonsoft.Json, 1697 on
  protobuf, and loses none; but `C` is a property at times, of another type on
  protobuf (`Value.GetHashCode()`, `pair.Value.Clone()`, among 58 such pairs).
  T-0198 reads the members a send sees (`csharp.py`'s `seen`): to use them.
  Settled by T-0201 (2026-12-27): `C` is a class when no name the send sees is
  `C`, and one class of the host, in a namespace the file sees, is. `calls`
  gained on efcore 1973, Newtonsoft.Json 3286, protobuf 333, Scrutor 3, none
  lost; only a static `M` is reached. Fewer than measured above, which took longer
  receivers too (`pair.Value.Clone()`). Left to the name on efcore: 6908 sends
  on a name a property bears (`RelationalModel`), 1552 in a class with a base
  outside the host, 969 in a misread file.
  T-0205 (2026-12-27): `base.M()`, `this.M()` and a bare `M()` are read too, up
  the class's host bases, a bare one then in its outer classes. `calls` gained
  on efcore 11890, Newtonsoft.Json 392, protobuf 3; the 73 and 2 lost went to
  the class's own `M`, or its overloads' group, not to the one called. Left to the name on efcore: 12094
  `base.M()` still `ambiguous`, most behind a file the grammar misreads, whole
  (`QueryTestBase.cs`) or in part (`GearsOfWarQueryTestBase.cs`), some 730
  behind a base with a copy in `eng/harness-evaluation`; and, not read at all,
  `x.M()`, `x` of a declared type: 116331 `ambiguous` sites.
- **A Rust name behind a cycle of globs is unknown.** [T-0200] (libsignal, sample
  host, 2026-12-19, T-0184) T-0184 was to detach libsignal's 12 `impl`s
  for `uuid::Uuid` from its FFI `struct Uuid`; it detached 2. The 10 of
  `rust/bridge/shared/types/src/{ffi,jni,node}/convert.rs` stay joined:
  each file has `use super::*;`, its module `pub use convert::*;` (and
  `use libsignal_protocol::*;`), so looking `uuid` up runs into the cycle,
  which the reader's `cached` cuts as unknown, and an unknown type keeps
  its join. Found by diffing the graphs, then reading the files' globs.
  Reading a glob that cycles back as bringing nothing (a name in the cycle
  is found where it is declared) would settle them, and the calls behind
  such globs too: to measure on tokio's benchmark and on bevy's globs.
  Settled by T-0200 (2026-12-27): the globs are walked, each module once, so
  the answer is the same from any module of the cycle. The 10 `impl`s left the
  FFI `Uuid`; `calls` gained on bevy 2380, libsignal 149, tokio 88, bevy's
  build 4.5% longer (14.55 -> 15.2 s).
- **A Rust bare call is linked to a method, which it never reaches.** [T-0199]
  (libsignal and protobuf, sample hosts, 2026-12-08, T-0148) Reading the
  links T-0148 gained: a closure parameter `context()` went to its `impl`'s
  `context` (libsignal's `Result.with_context`), 1 of 452 sites; T-0148's
  first version also sent std's `drop(x)` to a file's `impl Drop`'s `drop`
  (2) and a closure `run(..)` to the file's `Event.run` (3), which a single
  candidate still does by the name alone. Rust is not `apart` (PHP's: a
  bare call to a function only) because a `fn` nested in a method is
  captured as the `impl`'s method, and a bare call reaches it (17 right
  links of the 452). Capturing a nested `fn` as `@local` (Swift's, T-0104),
  then making Rust `apart`, would leave the methods to the sends.
  Settled by T-0199 (2026-12-27): a nested `fn` is a function, `@local`, and a
  bare call reaches functions only; the Rust reader tells a parameter or a
  closure called `external`. Not `apart`: a send still reaches a function, as
  an `impl dyn Reflect`'s methods are functions to the graph (bevy lost 200
  right links otherwise). Each `calls` lost on the six hosts was read: a
  closure, a parameter, `cfg!`'s `any(..)`, a library's function, but tokio's 7
  `test!(.., set_broadcast(true))`, a send its macro writes.
- **A C# send qualified by a library's class is ambiguous among the
  host's methods of its name.** [T-0198] (efcore, sample host, 2026-12-08, T-0146)
  xUnit's `Assert.Equal` (36359 lines) gives 35855 `ambiguous` sites among
  efcore's 7 `Equal` methods, though efcore declares no `Assert`: a
  qualifier that names no class of the host does not tell the send is a
  library's. Found by counting `unattributed` and grep. When a capitalized
  qualifier names no host class, field or property, the site could be
  `external`; C#'s PascalCase properties are the risk to measure.
  Measured (2026-12-27): of efcore's 108863 sends on one capitalised name, 1660
  name nothing the host declares; some member of the host is named `Assert`
  (68021 sends), so the name must be looked for from the send's own class.
  Settled by T-0198 (2026-12-27): `external` on efcore 61028 sends, 56211 of
  them `Assert`'s, Newtonsoft.Json 1394, protobuf 3184; 40 of 40 drawn on each
  a library's; 3488 `calls` lost over the C# hosts, all by name to a namesake.
  Left to the name: a class with a base outside the host, a file misread (7%
  of efcore's have an error).
- **A C# `using` alias is not followed.** [T-0197] (Newtonsoft.Json, sample host,
  2026-12-08, T-0146) 310 of its files write `using Assert =
  Newtonsoft.Json.Tests.XUnitAssert;`: `Assert.AreEqual` (9445 sites) stays
  `ambiguous` among `XUnitAssert`, `CollectionAssert` and `StringAssert`
  instead of `XUnitAssert.AreEqual`. Reading a file's `using X = Y;` as
  Python's `import Y as X` is read would link them.
  Settled by T-0197 (2026-12-27): 2330 `calls` gained on Newtonsoft.Json, all
  to `XUnitAssert`, 36 on efcore, none lost; 4 false `references` gone.
- **A Kotlin file the grammar misreads without an error loses its
  definitions, and nothing says so.** [T-0196] (ktor, sample host, 2026-12-24, T-0141)
  `WebRtc.kt` has no node but its file: `tree-sitter-kotlin` 1.1.0 reads
  an `annotation class` without a body, a comment, then
  `public object WebRtc { .. }` as one expression, no error node, so the
  file is not among the skipped. Found by reading the tree of a missed
  site's target. A file whose top level holds an expression (no script has
  the suffix `.kt`) could be named as skipped, as one that does not parse.
  Measured (2026-12-27): 21 files hold a declaration in such an expression (ktor
  11, moshi 6, protobuf 3, okio 1); blanking `annotation` before `class` leaves 9.
  Settled by T-0196 (2026-12-27): the cause is not `annotation class` but two
  annotations or more over a top-level declaration, which the grammar takes at
  times for an expression. No `.kt` has one there: its annotations but the last
  are blanked and the file parsed again. All 21 files keep their definitions;
  none of the 94 that do not parse has this cause (T-0142's grammar).

- **A Java file with an annotated varargs is skipped whole.** [T-0195] (guava,
  sample host, 2026-12-08, T-0146) `tree-sitter-java` does not read a type
  annotation before `...` (`@Nullable Object @Nullable ... args`): 13 of
  guava's 3254 Java files are skipped and named at each build, among them
  `Preconditions.java`, `Strings.java` and `Objects.java`. Being `tolerant`
  would keep them; or erasing the annotation before `...`, as C's
  attributes are (`unread`).
  Settled by T-0195 (2026-12-27): the annotation is blanked before the file is
  parsed, by the generic reader and by the Java reader's own parse. No file of
  guava is skipped; 335 nodes, 4974 `calls` more, recall 94% -> 100%, the 7
  other Java and Kotlin hosts identical. Left: an annotation on another line
  than its `...`, or with nested brackets.

- **A module constant's readers are none of its callers.** [T-0194] (graphe,
  2026-12-19, T-0184) Turning `rust.contribute` from a `functools.partial`
  into a function, I needed what relied on a reader being a partial. The
  hook said `SUFFIXES` (`src/graphe/readers.py`) and `Language.apart` had
  "no caller in the graph"; `cli.py:298` reads `SUFFIXES[name]`, and
  `generic._reader_language` tests `isinstance(reader, functools.partial)`.
  Found by a failing test (`KeyError: 'rust'`), then a grep for
  `isinstance(.*partial)`. A read of a module-level name imported from the
  host (`from graphe.readers import SUFFIXES`), linked as a `references`
  to its definition, would have shown both readers before the edit.
  Settled by T-0194 (2026-12-27) for the constants: the core read them by the
  bare name in their own module and by `alias.NAME`, not after `from m import
  NAME`. The Python reader now resolves such a name and the core draws the
  link; `explain SUFFIXES` names `assemble`. Read from the text first, 6 of 40
  links drawn on Django were false (a parameter `connection`, `settings` in a
  docstring); resolved, none of 40. Left: `Language.apart`, a field whose
  reads in `generic.py` the reader does not link, `Language.unread`'s linked.

- **A nested function and a top-level one whose names join alike share an id: one of them is lost.** [T-0193] (graphe, 2026-12-24)
  For T-0190, `graphe explain run_one` gave only the tests' local `run_one`, and
  `graphe explain scripts/agent_gain.py::run_one` "no node": `run`'s nested `one`
  has the id `scripts_agent_gain_run_one`, the one the top-level `run_one`
  would have, and the graph keeps one node; read by hand with sed instead.
  An id that keeps the nesting apart from the name (or a suffix on a collision)
  would have answered.
  Counted (2026-12-27): case loses more than nesting. Django loses 12
  definitions of 44187, all by case (`Atomic` under `atomic`, `Task` under
  `task`), graphe 2 (`Tables` under `tables`, and `run_one`), Grid Zero and
  protobuf none. The Python reader alone: the generic and Go readers make a
  taken id unique.
  Settled by T-0193 (2026-12-27): of two definitions the reader joins
  alike, the second takes a number, as in the generic reader; the
  functions first. The reader's own nodes tell more than the `ast` did:
  14 nodes come back on Django (12 definitions, and the files `_util.py`
  and `~util.py` under `.util.py`), 5 on graphe; Grid Zero and the 10
  other sample hosts with Python files identical, whole graphs built
  before and after. `Atomic` has its 3 links, 18 of `task`'s 44 were
  `Task`'s. Django's communities move as much as when 20 random links
  are dropped, the modularity the same (0.713).

- **A name written as the code writes it, `module.function`, finds no node.** [T-0192] (graphe, 2026-12-17)
  For T-0181, `graphe explain generic.contribute` answered "no node", and
  `graphe search generic.contribute` 0 nodes, where `contribute` lists six
  and `src/graphe/generic.py::contribute` is the one; read by hand in
  generic.py instead. Taking `a.b` as a node `b` whose file or class is `a`
  (`generic.py`'s `contribute`) would have answered at once.
  Settled by T-0192 (2026-12-27): when nothing else bears the name, `a.b.c`
  is `c`, or `b.c`, in the file or the folder `a/b` or `a`:
  `django.urls.path` is `django/urls/conf.py`'s, `issues.GetIssueByID`
  gitea's package's. Left: `graphe search a.b`, and an import's alias.

Settled by a ticket (2026-12-24):

- **A Kotlin extension function of one name on several types is
  ambiguous.** [T-0141] (libsignal, sample host, 2026-11-19, T-0038) Its 40
  `this.toFfiArgType()` (generated test code: `fun MyTestEnum.Unit.toFfiArgType()`
  and its siblings, one per type) are not attributed: linking them needs the
  receiver's type, a dedicated reader's work (ADR 0003).
  T-0146's hosts (2026-12-08), on names only extensions bear: ktor 1510
  `ambiguous` sites (`writeFully` 233, `readText` 218), okio 723 (`toPath`
  677: `String`, `File`, `java.nio.file.Path`), moshi 40; up to 10495 on
  ktor counting names members bear too. Written by hand and frequent: a
  dedicated Kotlin reader, T-0120's question for Kotlin. T-0141
  `ready-for-human`.
  T-0179 (2026-12-16): Kotlin follows Rust's trigger, behind its own
  labelled host (ktor or okio). T-0141 `needs-info` until then.
  T-0185 (2026-12-20): ktor labelled, 96 sites. The generic reader's base:
  precision 86% (30/35), recall 58% (30/52). Of the 22 in-host sites not
  reached (20 with no link, 2 linked wrong): 12 the receiver's type (an
  extension's, a lambda's receiver, one method found on a base interface),
  3 an import or a package, 2 a file the grammar does not parse, 3 a
  capitalised call read as its class (a factory function, a companion's
  `invoke`), 2 a bodiless `expect` declaration, no node; none an override's
  dispatch. 3 more false, labelled `outside`: 2 the receiver's type, 1 an
  import. A Kotlin reader makes the `expect` nodes, or a site in `common`
  stays out of its reach.
  Settled by T-0141 (2026-12-24, ce8a562): a Kotlin reader,
  `graphe/kotlin.py`, types each value and settles a call by Kotlin's
  rules (docs/readers.md). libsignal's 40 `this.toFfiArgType()` reach their
  own receiver's; ktor's recall 58% -> 92% (48/52), its precision 86% ->
  100% (48/48). Of the 4 missed, 3 are declared in a file the grammar does
  not read (T-0142) and `MockEngine { }` is linked to its companion's
  `invoke`, which `accuracy.py`, by the callee's name, does not count.

Settled by tickets (2026-12-18):

- **A Rust path's modules do not tell two types of one name apart.** [T-0131]
  (libsignal, sample host, 2026-11-27, T-0080) A send qualified by a class
  of the host is linked to that class's method (T-0080), but only the
  path's last name is read: `kem::KeyPair::generate` (118 calls) stays
  ambiguous between the 6 `struct KeyPair` of 6 modules, and std's
  `Duration::from_millis` goes to libsignal's own `struct Duration` (about
  42 of its 50 sites: those outside `rust/message-backup`, where its
  `from_millis` is `pub(super)`; grep found 34 of them in files importing
  `std::time::Duration`). `Self::f()` names no class, linked by `f`
  alone. Reading a file's `use` and an `impl`'s type would settle all
  three: the start of a dedicated Rust reader (ADR 0003).
  T-0146's hosts (2026-12-08), each site read by its path or its file's
  `use`: libsignal's `Duration::from_millis` 44 of 51 std's (17 through
  `tokio::time::Duration`), tokio's `Cell::new` 23 of 24 and `Instant::now`
  40 of 206, bevy's `Mutex::new` 39 of 47; 190 of 608 sites on 10 such
  methods. tokio declares 114 of its 827 class names in several files, bevy
  459 of 6665. Blocked by T-0120, whose rule tokio and bevy meet.
  T-0120 answered "not now" (T-0179, 2026-12-16): if the Java reader
  raises guava's recall by 30 points or more, tokio joins the benchmark
  and T-0131 starts the Rust reader. `needs-info` until then.
  T-0183 (2026-12-18): tokio joins the benchmark; the generic reader's
  precision 87% (20/23), recall 35% (20/57). Of the 37 missed, 17 need the
  receiver's type, 9 a definition inside a `cfg_*!` macro (no node), 7 a
  path or a `use`, 4 a trait's dispatch; the 3 false, labelled `outside`
  (`x.checked_add()` on a `usize`, `Box::pin`), the type or the path too.
  T-0131 (2026-12-18): Rust's reader, `graphe/rust.py`, reads a file's
  module, `use`s and `pub use`s, the workspace's crates by their
  `Cargo.toml`, an `impl`'s type and a receiver's type; the items of a
  `cfg_*!` block are nodes. tokio's recall 35% -> 93% (53/57),
  precision 87% -> 100% (53/53). libsignal's three settled by hand
  (docs/sample-hosts.md).

Ruled out by T-0168's audit (2026-12-16):

- **The links a framework creates are outside the graph.** [T-0047] (All
  hosts, 2026-11-18, the user's request) A Django URL to its view, a JSX
  `<Component/>`, a Spring injection, a Rails route: no call carries them.
  Neither the core, nor a reader (one language), nor a local extension (one
  host): a notion to name. Named (2026-11-25): a keyed link (GLOSSARY.md).
  T-0047: the core makes it from the host's `[keys]` patterns (4cast's front
  to its PHP routes: 22 of its 25 front calls linked, not the 3 to
  `session`, answered at `api/index.php`'s top). Left: the frameworks, whose
  key is no string on one line (a decorator, a JSX tag, an injection), with
  the install effort; a route's HTTP method, no part of the key.
  `docs/research/similar-tools.md` (idea 10): `[keys]` presets per framework
  (Flask, Express, Gin, Django's `path()`), as CodeGraph's route table. Set
  aside on 2026-11-27 (T-0071) until a host needs one.
  Set aside (T-0167, 2026-12-09) until the accuracy benchmark's first
  scores (T-0168). The missed and false sites are sorted by cause, and the
  cause covering the most sites makes its direction a grilling ticket.
  The presets also carry routes, events, tables and calls to other
  services (T-0164). Ruled out if framework links stay under about 10%
  of the in-host sites.
  Ruled out (`wontfix`, 2026-12-16): the bar is read over the three hosts
  (amelienbergerot's call), and framework links are 10 of 162 in-host sites (6%;
  django 16%, all of them its ORM managers). It returns only as a fresh effort.

Ruled out by T-0167 (2026-12-09, the roadmap of T-0158):

- **A call across languages by a translated name is not linked.** [T-0167]
  (libsignal, protobuf, sample hosts, 2026-11-25) JNI (`Java_pkg_Class_method` in C),
  FFI (a C function called from Swift), protobuf's generated code: the
  generic reader never links a call by name across languages (ADR 0003).
  Not a keyed link (the name is translated, not shared as a string); split
  from the framework links' entry, none of the user's hosts has one.
  Ruled out (`wontfix`): the accuracy benchmark's corpus (django, gitea,
  guava) has no such call, so no measure could ever bring it back, and a
  set-aside that never fires is a silent "never". It returns only as a
  fresh effort.

Settled by tickets (2026-12-09):

- **The graph's page shows nodes, not an architecture nor a change.** [T-0173]
  (graphe, the user's request, 2026-12-07) A direction: a page on which a
  developer understands quickly a host's architecture or a change's
  impact. `graphe view` draws every node, coloured by community, with a
  search and a card of the picked node's neighbours (T-0046); on a large
  host the map is a cloud, and neither `affected` nor `path` shows on it.
  To weigh: levels of zoom (folders, then communities or modules as boxes
  with their links summed, opened on a click); an impact view
  (`graphe view --affected [REV]`: the changed nodes, their callers by
  depth, the tests reached, the rest faded); a path from A to B drawn;
  filters by kind, relation and confidence. What the page shows should
  follow the answers of "The graph does not tell a host's architecture"
  and "What a change probably breaks", not run ahead of them.
  Roadmap (T-0167, 2026-12-09): T-0173 draws the areas as boxes and
  `--affected`, after T-0171 and T-0172.
  Settled by T-0173 (5351696), 2026-12-09: `graphe view` draws the areas,
  `explain .`'s, as boxes with their links summed, the tests and what is
  not code two boxes more; a click opens a box to `explain FOLDER/`'s
  areas, a file's to its nodes laid out by community; `graphe view
  --affected [REV]` lights the boxes holding a touched node, and those
  nodes. Not built: a path from A to B drawn, the callers by depth,
  filters by kind, relation and confidence.

- **The graph does not tell a host's architecture.** [T-0170, T-0171] (graphe, the user's
  request, 2026-12-03) A direction: detect a host's modules, bounded
  contexts and layers, its circular dependencies and its boundary
  violations, unasked. The communities group nodes for the layout and
  `explain`'s `community:` line only; no command names a cycle between
  modules or a call across a layer. To weigh: cycles from the graph's
  module-level dependencies (cheap), layers and contexts from the folders
  and the communities, and the rules a boundary violation breaks, the
  host's or guessed.
  Widened (the user's request, 2026-12-07): beyond functions and methods,
  the components, the APIs, the events, the databases and the flows
  between services. The graph's nodes are code definitions; an HTTP route,
  an event, a table or a call to another service is at best a literal in
  a body (T-0113's `strings`). To weigh, per kind, the node and the link
  that would carry it: a route to its handler and to the clients that call
  its URL, an event from its emitter to its listeners, a table or an ORM
  model to the code that reads and writes it, a service to another by
  their HTTP, gRPC or queue clients. Several are the framework's links of
  "The links a framework creates are outside the graph" (T-0047).
  Roadmap (T-0167, 2026-12-09, from T-0164): a host's overview by area,
  T-0171; REPORT.md's cycles without re-exports, T-0170. Set aside:
  cycles between areas until a host asks for them; layers and boundary
  violations until a host writes its layers down or asks why a call
  crosses one. Routes, events, tables and services go with the `[keys]`
  presets (the entry below).
  Settled by T-0170 (d2e9c6b) and T-0171 (cdfcbc4), 2026-12-09: REPORT.md's
  cycles skip a package's re-exports (Django 97 to 6); `explain .`,
  `explain FOLDER/`, REPORT.md's `## Areas` and the session-start line give
  a host's areas. The set-asides above stay, each with its trigger.
- **Only its author can install the tool.** [T-0169] (All hosts, 2026-11-18, the
  user's request) The install depends on a local clone, an editable
  `uv tool install` and PowerShell (README); ADR 0001 says "for a single
  user". The direction is other people's repositories: a published package,
  any OS, and ADR 0001 revisited. A separate effort, after the readers; until
  then a reader holds nothing specific to this machine.
  graphe, a review the user passed on, 2026-12-08: Python 3.13 minimum may
  hold its adoption back. Set at T-0003 (2026-11-17), never revisited;
  on 3.12 the first blocker is `PurePath.full_match` (root.py, every
  build; 98 of 241 tests fail), what else fails unknown until it is
  replaced.
  Roadmap (T-0167, 2026-12-09, from T-0166): strangers are a target, not
  courted. The 3.12 minimum is T-0169; the entry moves to Settled when
  it merges. Promotion is set aside until the agent-gain measure's first
  win (T-0175); telemetry is ruled out.
  Settled by ADR 0004 (uv the one promised install, `graphe-code` on PyPI),
  T-0154 and T-0169 (2026-12-09, be55201): Python 3.12 minimum, graphe's
  own glob in place of `full_match` (fb6586c: its classes too), the only
  blocker: on 3.12, the 249 tests pass, Grid Zero's included. pip and pipx install it on a stock 3.12, tolerated, not promised.

Settled by tickets (2026-12-08):

- **A file's definitions of one kind and name are one node: overloads, impl blocks.** [T-0157]
  (graphe, a review the user passed on, 2026-12-08) ADR 0003's rule: Java's overloads,
  Rust's `struct T` and its `impl`s are one node, its line the first one's.
  T-0148 measured its cost on protobuf: 6 Java sites lost (a call to
  another overload of the caller's class is a recursion on one node), 1 to
  the wrong overload's declaration; `explain` and `affected` cannot tell
  overloads apart. The review: a node per physical declaration, grouped
  under their name. To weigh: the ids moved (a Contract section), how a
  call picks an overload without types, the nodes added on guava.
  Decided (triage, 2026-12-08, `ready-for-agent`): a node per declaration;
  the design (ids, the pick among overloads, `explain` of a group) as an
  ADR 0003 amendment first, then a Contract section and a minor bump.
  Settled by T-0157 (2026-12-08, 80f1d68, the user's choice of a group and
  its overloads): the node of a name stays, its id unchanged, and contains
  a node `overload` per declaration; a call goes to the overload of its
  arguments' count when one alone fits, else to the group; a call between
  overloads of a group is drawn. Classes stay merged (Rust's `struct T`
  and `impl T`). guava 8623 nodes more, protobuf 11036; no link lost on
  the 26 hosts read as its group.
- **Checking out a branch runs the Python its graphe.toml declares.** [T-0154]
  (graphe, a review the user passed on, 2026-12-08) The review saw a risk for a CI on
  outside contributions. Closer: `graphe install`'s hooks build on
  `post-checkout`, `post-merge`, `post-commit`, `post-rewrite`, and a build
  runs every `[[extensions]]` the checked-out `graphe.toml` names.
  Reproduced: a branch declaring an extension that writes `MARKER`, checked
  out, writes it, silently, in the background; a query on a stale graph
  likewise. To weigh: an extension run once its path and hash are approved
  outside the repository, a switch to build without extensions, the hooks
  taking it; ADR 0001.
  Decided (triage, 2026-12-08, `ready-for-agent`): trust per extension,
  its path and hash approved by `graphe trust` alone, kept under the git
  common directory; an unapproved one skipped and named on stderr and in
  REPORT.md. The hash covers the declared file, not what it imports.
  Settled by T-0154 (2026-12-08, 18dab10): `graphe trust` approves each
  declared extension's path and SHA-256, kept in the git common directory;
  a build, a query's rebuild and the hooks skip one that is not approved
  as it is, and name it (stderr, `graphe.json`'s `skipped`, REPORT.md).
  The reproduction (a branch whose extension writes `MARKER`, checked out
  with the hooks installed) writes nothing. The hash covers the declared
  file, not the modules it imports.
- **A file a reader skips is named on stderr only.** [T-0155] (graphe, a review the user passed on, 2026-12-08)
  ktor's 84 Kotlin files skipped,
  guava's 13 Java, okio's 5, moshi's 2: none in REPORT.md (checked on
  ktor) nor `graphe.json`; the hooks' builds send stderr to `/dev/null`; a
  `tolerant` language names nothing; `explain` answers "no node" without
  saying the file was skipped. To weigh: the skipped files and their reason
  in `graphe.json` and REPORT.md, `explain` telling a name found in a
  skipped file.
  Decided (triage, 2026-12-08, `ready-for-agent`): the first two; the
  error nodes of a `tolerant` language not counted yet.
  Settled by T-0155 (2026-12-08, cf78d50): a contribution's `skipped` (the
  generic and Python readers), kept in `graphe.json`, listed in REPORT.md
  and `graphe check`; `explain` of a name with no node names the skipped
  files that hold it (okio's `ForwardingFileSystemTest`). Not yet: the
  files with an error node of a `tolerant` language; a Go file that does
  not parse is still named nowhere (go.py's shortcut).
- **A stale graph is taken for fresh after a rename, a deletion or a file with an old time.** [T-0153]
  (graphe, a review the user passed on, 2026-12-08) `load()` rebuilds when the newest
  listed file's mtime is past `graphe.json`'s. Reproduced in a scratch
  repository: after `mv a.py b.py` (a rename keeps the mtime) `explain f`
  still answers `a.py`; after `rm old.py`, `old.py`; a new file copied
  with its old time (`cp -p`) is "no node". An agent renames mid-session;
  the hooks catch up at a commit only. By construction, not reproduced: a
  file edited during a build, after its reader read it, is older than the
  graph. To weigh: the build's listing (or its hash) kept in `graphe.json`
  and compared with the query's (the file nodes cover the files with a
  reader only); the graph stamped with the build's start time. The write is
  atomic already (`_write`), but no lock keeps two builds apart.
  Decided (triage, 2026-12-08, `ready-for-agent`): the listing's hash in
  `graphe.json`, and the graph stamped with the build's start time; a
  content change keeping its mtime and the lock stay out.
  Settled by T-0153 (2026-12-08, cf78d50): the build keeps a hash of the
  paths it read in `graphe.json` (`listing`), which a query compares with
  its own, and the graph takes the time of the build's start. A rename, a
  deletion and a copy with an old time rebuild; a query right after a
  build does not (ktor checked). Left out: a content change that keeps its
  mtime, and two builds at once (no lock).
- **A Ruby bare call to a name the host defines at runtime goes to a namesake.** [T-0152] (rails
  and httparty, sample hosts, 2026-12-08, T-0151) Reading T-0151's links: an
  rspec `let(:encoding)` called bare goes to `Decompressor.encoding` (an
  `attr_reader`), a fixture accessor `taggings(:godfather)` to
  `QueryLogs.taggings`, `day` (`define_method(method)` in a `%w(..).each`)
  to `TimeWithZone.day`; found by reading the caller's file. `let` and
  `subject` could be definitions as T-0151's macros, a fixture accessor
  one of its test class; a computed name has none, its call to leave
  unlinked when its one candidate is in another class and file, or to
  keep as a shortcut. Not measured yet. Decided (triage, 2026-12-08,
  `ready-for-agent`): `let`, `let!` and `subject` with a symbol define
  it; fixture accessors and computed names stay a shortcut.
  Settled by T-0152 (2026-12-08, 93d6b7b): `let(:x)`, `let!(:x)` and
  `subject(:x)` define a function `x`, `@local`, which a bare call reaches
  from its own file only (a Swift nested function likewise). httparty: 95
  functions, 131 `calls` gained, its 14 spec calls to a `lib/` namesake
  (`encoding`) now to their `let`. Left as a shortcut, rails unchanged: a
  fixture accessor (`taggings`) and a computed name (`day`).
- **A Ruby method a macro defines is no node, so a bare call to it goes to a namesake.** [T-0151] (rails and
  protobuf, sample hosts, 2026-12-08, T-0137) Reading T-0137's new links: a
  bare `coder` (`attr_reader :subtype, :coder`) goes to `YAMLColumn.coder`,
  `events` (`cattr_reader`) to a controller's, `day` (`%w(.. day ..).each
  do |method| define_method`) to `TimeWithZone.day`, `destination_root`
  (`class_attribute`) and `base_class` (`attr_reader`) to a test's;
  protobuf's `type` (`attr :name, .., :type`) to `FieldDescriptor.type`:
  6 of 28 read, found by grepping each name's file by hand. Of rails's
  6614 gained links, 1802 go across class and file, where these lie (with
  right ones through an included module: `perform_enqueued_jobs`). A
  method per symbol of `attr_reader`, `attr_writer`, `attr_accessor`,
  `attr`, `cattr_*`, `mattr_*`, `class_attribute` would name them; or a
  bare call linked only within its class and file (T-0148's narrowing).
  Settled by T-0151 (2026-12-08, the user's choice of the third option):
  a method per symbol of these macros and `define_method(:x)`, rails'
  `delegate`. `coder`, `events`, `type` go to their class's,
  `destination_root`, `base_class` ambiguous, `day` (a name computed at
  runtime) still to `TimeWithZone.day`. rails `calls` +6145 -4092; read,
  15 of 18 gained right, 13 of 18 lost wrong before (readers.md).
- **A method declared in another file than its class is contained by its
  file.** [T-0130] (libsignal and protobuf, sample hosts, 2026-11-28, T-0102) Measuring T-0102: a
  method by `@receiver` (Swift's `extension T`, Kotlin's `fun T.f()`, C++'s
  `T::f` in a `.cc`) whose class one other file declares is contained by its
  own file, not by that class: libsignal's Swift 123, its Kotlin and Java
  25, protobuf's C/C++ 3084, its Kotlin 3; found by counting the
  `contains` of the graph. Its calls and references are linked already
  (Swift's extension is no class). Containing it by the class declared once
  under its receiver's name would give `explain T` its methods; to weigh
  against the C++ change it brings.
  gitea's Go (2026-12-03, after T-0119): 285 of its 4535 methods, a type's
  method in another file of its package. Settled for Go by T-0121: its
  package's type contains it too (EXTRACTED), as Go puts a receiver's type
  in its method's package. The entry stays open for C++, Swift and Kotlin.
  T-0146's hosts (2026-12-08): duckdb's C++ 19239 of its 39620 methods,
  protobuf 3316, abseil-cpp 522; swift-package-manager's Swift 629,
  swift-nio 457; ktor's Kotlin 953, okio 65. Scoped to C++ and Swift
  (`ready-for-agent`): an `extension T` and a `T::f` are `T`'s members, a
  Kotlin `fun T.f()` is not, and stays in its file.
  Settled by T-0130 (2026-12-08, a8f1675): C/C++ and Swift set `members`,
  so the one class of the receiver's name contains such a method too
  (INFERRED); `contains` gained, none lost: duckdb 19247, protobuf 3190,
  swift-package-manager 629, abseil-cpp 522, swift-nio 457, libsignal
  124; 30 read, each its class's. Kotlin's stay their file's.
- **Generated Java code repeated in a host makes its names ambiguous.** [T-0132]
  (protobuf, sample host, 2026-11-19, T-0033) 11 of protobuf's 293 Java
  files are one generated file, `Proto3GencodeTestProto.java`, as 9 old
  versions generated it (`compatibility/smoke/v*/`): with their 2 tests,
  13 files hold 56581 of the 117968 Java call sites. Each copy defines the
  same `TestMostTypesProto3`, `Builder`, `getDescriptor`, `parseFrom`, so
  57518 calls are `ambiguous`; without that folder, 19863. A `graphe.toml`
  `exclude` would drop them; telling a generated file (`// Generated by the
  protocol buffer compiler.  DO NOT EDIT!`) from the code would be the
  generic reader's own. T-0079 (2026-11-27) names the 11 copies, the most
  ambiguous of protobuf's 204 generated files (21786 to 26761 calls on
  their names each), and gives the `exclude` line: with it, `ambiguous`
  57624 -> 20009 of the Java sites (the sites 118387 -> 62041). Kept, they
  stay ambiguous: what is left
  is the host's choice.
  T-0146's hosts (2026-12-08): the hand-written Java hosts hold no generated
  code but guava's `PublicSuffixPatterns.java` (a data table, twice).
  flatbuffers' flatc output (94 of 124 `.java`, 42 of 69 `.kt`, and its C#,
  Swift, Rust, TypeScript, Python, PHP) is not named: `GENERATED` does not
  know `// automatically generated by the FlatBuffers compiler, do not
  modify`. Decided: the exclusion stays the host's `exclude` (T-0079);
  T-0132 re-scoped to naming flatc's files.
  Settled by T-0132 (2026-12-08, a8f1675): `GENERATED` knows flatc's
  header; flatbuffers names 407 generated files (its Java, Kotlin, C#,
  Swift, Rust, Go, PHP, C++), its graph identical. Its TypeScript and
  Python are not named: their readers look for no marker.
- **A Ruby bare call is missed, as a variable is.** [T-0137] (protobuf, sample host,
  2026-11-19, T-0036) `b` alone may be a local variable: the query captures
  `b()`, `c arg`, `x.c` only, so at least 17 bare calls to protobuf's
  methods (`inspect`, `reset_allocations`) are missing from `callers`. The
  grammar's `locals.scm` tells a variable apart, a pass the generic reader
  does not make (`docs/research/similar-tools.md`, idea 12; set aside on
  2026-11-27, T-0071, until a Ruby host needs it). A class reopened in several files is one class per file
  likewise (12 names: `Descriptor`, `RepeatedField`), a reference to it
  ambiguous.
  T-0146's hosts (2026-12-08), estimated as a `locals.scm` pass would: rails
  17861 bare identifiers naming a host method and no local (6019 a name one
  method bears), httparty 403, faker 220; 25 of rails's read at random, all
  calls. About 5% of rails's 323917 Ruby sites. rails declares 367 of its
  7494 class names in several files (modules reopened as namespaces). T-0137
  `ready-for-agent`.
  Settled by T-0137 (2026-12-08, a8f1675): Ruby's `locals`, the grammar's
  `locals.scm` and four patterns of ours: a bare name no local binds is a
  call. `calls` gained, none lost: rails 6614 (its Ruby sites 323917 ->
  348335), faker 187, httparty 131, protobuf 78; 28 read, 22 right, the
  6 others a method a macro defines (`attr*`, `class_attribute`,
  `define_method`), linked by name to a `def` elsewhere (Open). The class
  reopened in several files stays a shortcut of readers.md.
- **Too few hosts measure the readers: four public ones, all large.** [T-0146] (All
  hosts, the user's request, 2026-12-03) A direction: test graphe on more
  projects, of every size and every language. The public sample hosts
  (`docs/sample-hosts.md`) are four large repositories: Django (7104
  files), gitea (6431), protobuf (3795) and libsignal (1852). Graphe itself
  (Python), Grid Zero (GDScript) and 4cast (PHP) are the user's own. So:
  - no small or medium host, where a build's fixed costs and a reader's
    misses weigh differently;
  - several languages are measured only as a minority, mostly generated
    code: protobuf's C# (224 files), Ruby (54) and PHP (158), libsignal's
    Kotlin (125) and Swift (218). Several open entries come from that
    generated code (C#'s messages, Ruby's built classes, Java's repeated
    classes), not from code written by hand;
  - JavaScript and TypeScript are measured on two front ends (gitea's,
    libsignal's), Svelte and Vue on none of the sample hosts.
  To do (T-0146, 2026-12-08): hosts of varied sizes (about 50, 500 and
  5000 files), written by hand or generated, so that each language is
  measured where it is a major one, each pinned to a commit in
  `docs/sample-hosts.md`; a script that clones and builds them all, and
  diffs each graph against the last one, so that a reader's change is
  measured on every host. Eleven tickets wait on it (`needs-info`, blocked
  by T-0146): T-0120, T-0130, T-0131, T-0132, T-0134 to T-0139, T-0141.
  Since T-0146, 22 hosts more, pinned in `docs/sample-hosts.md`: each of
  C#, Ruby, Swift, Kotlin, Rust, Java and C++ at about 50 files, 500, and
  the largest a public repository of it reasonably holds (efcore's 5957
  `.cs`, rails's 3504 `.rb`, swift-package-manager's 1915 `.swift`, ktor's
  2653 `.kt`, bevy's 2054 `.rs`, guava's 3254 `.java`, duckdb's 5138 C/C++
  files), and flatbuffers, whose documents cite code of several languages
  (T-0134); all under MIT, Apache-2.0 or BSD. `scripts/sample_hosts.py`
  clones and builds them all, the four above too, and diffs each graph
  against the last one kept: their first build, 0 dangling on each, the
  26 builds 212 s in all. Svelte and Vue still have no sample host.
- **Go's promoted methods are merged three ways.** [T-0150] (gitea, sample
  host, 2026-12-08, T-0128's review) `member` (5 levels, level by level),
  `method_set` (depth over 4 gives None) and `implementing` (memoised,
  depth first, no depth cap) each walked a type's embedded fields their own
  way; `implementing`'s `shortcut:` said it: `T{A; B}` kept `A`'s embedded
  `C.m` over `B.m` where Go takes `B.m`, and two methods of one name at one
  depth were not left out. Found by the review of PR #187, not on a host.
  Since T-0150, one walk (`embedding`), level by level as Go's selector
  rule, serves all three: the shallowest wins, two at one depth leave the
  name out, a field hides a method, no depth cap (a type already reached
  is not walked again); an embedded interface gives its whole method set
  at its depth, a union, its own embedded interfaces' included (a send
  too, since the review), and nothing deeper than an embedded type
  outside the host is taken; it gives `implementing` its names without
  ids, so no spec overrides another. On gitea, nodes,
  links and sites identical, no `overrides` nor `calls` gained or lost:
  its embeddings never reached the cases that differ.
- **A C++ call qualified four levels deep is no use.** [T-0147] (protobuf, 2026-12-08)
  Measuring T-0133: `::google::protobuf::Arena::DefaultConstruct<T>(a)`
  gives no send nor call, where `google::protobuf::Arena::Create<T>(a)`
  does: the C++ query spells a qualified name three levels deep, and a
  leading `::` is a level of its own. About 2500 such calls on protobuf
  (grep), most to namespace functions (`::google::protobuf::internal::
  TSanWrite`, 1079); their callers lose them in `callers` and `affected`.
  Found by reading the query, not the graph. A query that takes the
  innermost `qualified_identifier` at any depth would read them.
  Since T-0147, the C++ query spells 8 levels (7 for a type): on protobuf, C/C++ `calls`
  pairs 27348 -> 29913 (2565 gained, none lost, 2932 sites; `TSanWrite`
  1079, `TSanRead` 331), and 15 deep base classes and `new` referenced.
- **A C++ bare call is ambiguous between its own class's or file's
  function and a namesake elsewhere.** [T-0148] (protobuf, sample host, 2026-12-08,
  T-0143) Once T-0143 read `generated_message_reflection.cc`'s
  `Reflection::MutableField` and its file-local `AlignTo`, 5 calls of
  `TcParser`'s methods to `MutableField` (its own) and 3 of `map.cc` to
  `AlignTo` (its file's) became `ambiguous`, so did 3 calls of `Reflection`'s
  methods to `GetRepeatedPtrField` (`message.h` and a specialization in the
  `.cc`, one class). Found by reading the links T-0143 lost. Preferring the
  caller's class, then its file, among the candidates would link them.
  Since T-0148, a bare call of every generic language prefers its caller's
  class, then what it can reach in its caller's file (its functions, the
  methods of its class or of an enclosing one): the 11 linked; on
  protobuf, 26975 `calls` pairs gained (C/C++ 18166 sites, Java 15641, C#
  433), 201 lost (Java's declarations left for the caller's class's
  override); on libsignal, 390 gained (Rust 443 sites), 2 lost; each
  language's read by hand or sampled (ADR 0003).
- **A Go interface's embedded interfaces are not in the graph.** [T-0149] (gitea,
  sample host, 2026-12-08, T-0128) Measuring T-0128, I looked for which
  interfaces `RunStdError` and `gitcmd.Context` embed (why their
  implementations overrode nothing at first): `graphe explain RunStdError`
  lists its two specs, not `error`; I read `modules/git/gitcmd/error.go`.
  A struct's embedded field is a `references` use, an interface's embedded
  `type_elem` none. Read as a reference too, `explain` would show what a
  host interface embeds (one outside the host, as a struct's, would stay
  unshown).
  Since T-0149, an interface's embedded type is a `references` use: on
  gitea, 73 read, 37 `references` links gained (`Logger` to `BaseLogger`
  and `LevelLogger`, `GothProvider` to `Provider`, the auth sources'
  `assert_interface_test.go` to `auth_model.Config`), none lost; the 36
  outside the host (`io.Reader`, `context.Context`, `error`) unshown, so
  `RunStdError` and `gitcmd.Context`, which embed only such, show none.
- **A gtest wrapper is known by its name alone.** [T-0144] (protobuf, sample host,
  2026-12-02, T-0117) The C++ query takes an upper-case macro named `TEST`,
  `TEST_F` or `TEST_P`, alone or after an underscore, for a test
  `Suite.Name`. Two risks, neither seen on a sample host: a wrapper named
  otherwise (`MY_CASE(S, N) { .. }`, a lower-case or CamelCase one, a
  suffixed `PB_TEST_WITH_PARAM`) stays one function per file, as
  `PB_TEST` was before T-0117; and a host's macro so named that defines no
  test (`MY_TEST(A, B) { .. }` building something else) is taken for one, its
  `A.B` a function no call reaches, as is the constructor of a class so
  named (`struct FOO_TEST { FOO_TEST(A, B) {} };`). Found by reviewing T-0117's pattern, not
  by a host. A list of the host's test macros in `graphe.toml`, beside or in
  place of the pattern, would avoid both.
  Since T-0144, `[c] test_macros` of `graphe.toml` names a host's test
  macros in place of the pattern; without it, nothing changes. On
  protobuf, its seven macros give the graph the pattern gives, gtest's five
  alone T-0117's 10 functions `PB_TEST*` back.
- **34 of protobuf's gtest tests are behind a macro only a preprocessor
  reads.** [T-0143] (protobuf, sample host, 2026-12-03, T-0115) Of its 4950 tests
  (4876 gtest, 74 wrapped), 4916 are functions `Suite.Name`. 32 are in an
  error node that opens at a macro whose argument is a type or a statement:
  `text_format_unittest.cc`'s `EXPECT_BOOL_FIELD(bool, true, "true");` (28),
  `conformance/test_environment_test.cc`'s `EXPECT_DEATH(.. env({}), ..)`
  (3), `extension_set_unittest.cc`'s
  `TEST_REPEATED_EXTENSIONS_SPACE_USED(int32, ..)` (1); 2 are written in a
  `#define`'s body (`testing/protobuf_test_test.cc`). Their calls are their
  file's or the enclosing definition's. Found by finding the ERROR node that
  holds each unread test. Expanding the host's own macros, a preprocessor's
  pass, would read them; erasing a statement-like macro call would read the
  32. Since T-0143, a file with an error node has its statement-like macro
  calls (`NAME(..);` after a statement or an `#include`) that do not parse
  alone in a body erased, lines kept: the 32 are read, with 18 definitions of
  `generated_message_reflection.cc` a false function `HANDLE_TYPE` held; the
  files with an error node 331 -> 318. The 2 in a `#define`'s body stay a
  preprocessor's.
- **A Go send on an interface is linked by its name alone.** [T-0128] (gitea, sample
  host, 2026-12-03, T-0119) T-0119 links a send by its receiver's type, but
  an interface's method specs are no nodes (T-0031: each would make its
  implementations' name ambiguous), so `x.m()` on a declared interface
  stays by name: 697 sends on gitea, measured by classifying every send's
  receiver (`ours?`, `ambiguous` or `common` as before). Making the specs
  `abstract` nodes, as Java's (T-0081), would link them for sure to the
  declaration; Go's implementations are implicit (a method set), so which
  methods override it would be found by comparing method sets.
  Since T-0128, a spec is an `abstract` node and a send on an interface
  goes to it, sure, through an embedded interface too; a type whose methods
  (its own and promoted) hold an interface's method set overrides its specs.
  On gitea, 502 specs, 1514 `overrides`; 5587 Go sites more `ours` (1949
  from `ambiguous`, 1251 from `ours?`, 1209 from `common`, 1138 from
  `external`), far more than the 697 direct receivers counted: most come
  through an embedded interface (`db.GetEngine(ctx).ID` by `SQLSession`)
  or a chain through a spec's result (`sec.Key(..).MustString`). `external`
  74098 -> 75281: xorm's chains through `db.Engine`'s specs. Of the 579
  `calls` pairs lost, all by name, 418 reached again through a spec their
  method overrides, 159 false (xorm's `OrderBy`, `Exist`, `FindAndCount`,
  `GetColumn` to gitea's functions of those names), 2 others false too.
  Left: a spec settles no tie of a send by name, as T-0081's does.
- **A C++ class declared with a macro that takes arguments is lost.** [T-0133]
  (protobuf, sample host, 2026-11-19, T-0034; an `#ifdef` cut it too until
  T-0115) `class PROTOBUF_EXPORT` / `#ifdef
  __clang__` / `ABSL_ATTRIBUTE_WARN_UNUSED` / `#endif` / `Arena final {`:
  the grammar reads neither the class nor its methods' owner, so
  `Arena::Create` (310 calls) is linked to a function `Create`, and
  `explain Arena` finds hpb's, upb's, PHP's and Ruby's `Arena` classes, not
  `src/google/protobuf/arena.h`'s. The macros are erased
  by a regex (`C.erased`, upper case with an underscore, no arguments): a
  constant so named is erased in an expression too (765 files with an error
  node, 557 without erasing), a macro with arguments is not. Erasing a
  preprocessor branch, or the preprocessor's own pass, would read them.
  T-0115 (2026-12-03): the `#ifdef` lines are blanked now and a constant is
  kept (334 files with an error node), but `Arena` is still a function: the
  declaration's `PROTOBUF_ALIGNAS(8)`, a macro with arguments, is not
  erased. Erasing it, a known attribute with its arguments, would read it.
  Since T-0133, `PROTOBUF_ALIGNAS(8)` is erased with its arguments and
  `Arena` is a class (its 22 methods, 6 nested classes); a C++ send is
  sent on its innermost scope, as Rust's and Java's (T-0080), so
  `Arena::Create` (356 sites) reaches it: 2299 C/C++ sites more linked by
  name, none lost. The "linked to a function `Create`" above was stale: at
  7a0f4c9 the function `Create` and `FeatureResolver.Create` made it
  `ambiguous`.
- **Kotlin's standard types are a hand-kept list, right or wrong by name
  alone.** [T-0140] (libsignal and protobuf, sample hosts, 2026-12-02, T-0108) A
  bare call to a standard type is no reference (`_KT_NOT_STANDARD`: the
  arrays, `Pair`, `Triple`, `String`, `Char`, `Any`, `Regex`, the ranges).
  The list errs both ways, unmeasured: none of these occurs on either host.
  A standard name outside it (`Exception`, `IllegalStateException`,
  `StringBuilder`, `ArrayList`, `HashMap`, `Result`, `Lazy`) is still
  referenced when the host has a class of that name. A host's own Kotlin
  class of a listed name (`Pair`) is no longer referenced by a bare
  `Pair(..)`. And `kotlin.ByteArray(n)`, qualified, is still a reference.
  Reading a Kotlin file's imports would settle all three: a name imported
  from the host is the host's; otherwise it is the standard library's.
  Since T-0140, a Kotlin file references a class of the host it sees
  only: imported (an alias by its original name), of its own package
  (Java's too) or a star import's; `Outer.C` if `Outer` is seen, `a.b.C` if
  a host's class. On libsignal, 2 `references` gained, its supertypes
  `: SignalByteArray(..)` (`SvrKey`, `UsernameHash`), none lost; on
  protobuf, 2 false ones lost, its supertypes `Collection<E>` and
  `Map.Entry<K, V>` to its Java `FieldType.Collection` and
  `SmallSortedMap.Entry`, none gained; nothing else changed.
- **PHP's generic reader misses a few uses.** [T-0044, T-0045, T-0145] (4cast,
  protobuf, 2026-11-20) PHP's names are case-insensitive, the links by the exact name. protobuf's
  `php/tests/generated_previous/Previous/readonly.php` (`class readonly`, a
  keyword since PHP 8.1) does not parse: skipped. A router's `case "x":` in
  double quotes is no action. The `shortcut:`s of docs/readers.md's PHP.
  Since T-0145, the names are linked whatever their case, `class readonly` is
  parsed `renamed`, `case "x":` is an action, and the stale `shortcut:` of a
  caught type (a reference since 964eca9) is gone. On protobuf, `readonly.php`
  read (3 nodes, 3 links, none lost); the folding moved no site there nor on
  Grid Zero, whose 8 actions are single-quoted: 4cast's gains, not a sample
  host, are unmeasured.

- **A Go receiver from an index, a `range` or a type assertion has no type.** [T-0129]
  (gitea, sample host, 2026-12-03, T-0119) `xs[i].m()`, `for _, r := range
  repos { r.m() }` and `x.(T).m()` stay by name: 2068 sends on gitea (713
  `ambiguous`, 643 `ours?`, 316 `common`), measured by the form of each
  send's receiver. A slice's, a map's and a channel's element type, and an
  assertion's `T`, would type them, with the types T-0119 already reads.
  Since T-0129, an element is typed by its container: on gitea, 750 sites
  more linked for sure (411 `ours?`, 286 `ambiguous`, 53 `common`), 105
  `external` (a library's element: xorm's `table.GetColumn`), 13 false
  links by name gone. Left by name: a type switch's case and `<-ch`.

Settled by tickets (2026-12-07):

- **A call to an attribute holding an instance of our class is guessed by its name, not sent to its `__call__`.**
  [T-0126] (Django, sample host, 2026-11-28, T-0099) Checking the 48 `calls`
  T-0099 gained: `tests/auth_tests/test_middleware.py`'s `self.middleware(self.request)`,
  `self.middleware = AuthenticationMiddleware(...)` in `setUp`, goes by the name
  alone to `SecurityMiddlewareTest.middleware`, a method of another test
  (9 links); ambiguous before, a nested `middleware` beside it. Seen by reading
  the lines. The Python reader types the attribute (`type_of` gives
  `("instance", AuthenticationMiddleware)`), but `_call` has no branch for an
  instance and falls to `by_name`: linking it to the class's `__call__`
  through its bases (`MiddlewareMixin.__call__`), or leaving it unlinked when
  the class has none, would avoid the guess.
  Since T-0126, an instance called calls its class's `__call__`, for sure:
  the 9 links go to `MiddlewareMixin.__call__`.
- **The graph does not say which string values a field takes in the code.**
  [T-0113] (graphe, 2026-11-27, T-0074) Looking for every verdict a reader
  gives a call site (`"ambiguous"`, `"member"`, `"absent"`...), to map each
  to a cause: `graphe search ambiguous` gives the comments that name the
  word, not the `verdict = "ambiguous"` lines; grep found them in the four
  readers. The string constants a function assigns or returns, kept as its
  notes or searchable like its displayed texts, would have avoided the search.
  Since T-0113, a body's and a module variable's string literals are its
  `strings`, and `search ambiguous` lists the five readers' verdict functions
  and cli.py's `CAUSES`.

Settled by tickets (2026-12-03):

- **A Rust call inside a macro is not seen.** [T-0112] (libsignal, sample host,
  2026-11-19, T-0032) tree-sitter-rust leaves a macro's arguments as tokens:
  `assert_eq!(f(x), y)`, `vec![g()]`, `format!("{}", h())` hold no call.
  libsignal has 8604 macro invocations (`assert_eq!` 1624, `vec!` 1155,
  `assert!` 716); `Timestamp::from_epoch_millis(` has 81 grep lines, 64 calls
  the graph sees, most of the 17 others inside a macro. Parsing a token tree
  as expressions when it parses would recover them.
  Since T-0112, a token tree is parsed again as an expression: 90% of
  libsignal's 7405 invocations (outside `target/`), 734 `calls` pairs
  gained, `from_epoch_millis`'s callers 57 -> 65.
- **The generic reader cannot tell a Go package's function from another's.**
  [T-0118] (gitea, sample host, 2026-11-19, T-0031, measures of T-0039)
  `pkg.F()` was a send linked by the name alone: 29123 calls `ambiguous`
  (`t.Context` 4178, `MakeRequest` 2261, `NewRequest` 1850, `ctx.Tr` 851)
  and 24888 `common` (`t.Run`, `fmt.Errorf`, `log.Error`, `filepath.Join`),
  against 58121 linked by name. The Go reader, dedicated, reads the imports
  and the package: 51425 calls link sure, 59511 are `external` (`strings.Join`
  out of the host's `Join`), 3504 `local`. The sends on a receiver of unknown
  type (`ctx.Tr`, `t.Run`) stay by name, 18657 linked, 17092 `ambiguous`,
  14086 `common`: T-0119.
- **The core takes a gtest test's `Name` for its name.** [T-0116] (protobuf,
  sample host, 2026-11-29, T-0105) The generic reader reaches a function by
  its whole name, so no call reaches a test `Suite.Name`; but the core and
  the CLI take a node's last name (cli.py's `_unattributed`, `_missed`,
  `_called`, the generated files' report; core.py's `bearers`). On protobuf,
  `explain` of a test `S.TestAny` counts the 36 Python calls to the
  generated `TestAny` as "calls named `TestAny` the graph could not
  attribute" (5 names, 50 sites, `outside`), `_called` says such a test is
  called, and `testing/protobuf_test.md`'s `NoArena` (a parameter's value)
  `names` `FieldWithArenaTest.NoArena`. Found by diffing `unattributed` and
  the `names` links before and after T-0105. The core giving a function its
  whole name, as the generic reader does, would avoid it (no other
  reader's function has a dot in its name; a method `C.m` keeps `m`).
  T-0116: the premise was wrong, the Python reader names a nested function
  `A.g.f` (230 on protobuf, 26 on Grid Zero), reached by `f`. The core takes
  a function's label, the name a call writes (`Suite.Name()` for a test,
  `f()` for the nested one), a method's or a class's last name, as before
  (`core.called_name`). On protobuf, the 5 names (50 sites) leave
  `unattributed` and the `names` link is gone, nothing else changed;
  Django's, gitea's, libsignal's and Grid Zero's graphs identical.

- **141 of protobuf's gtest tests are no function of their name.** [T-0115]
  (protobuf, sample host, 2026-11-29, T-0105) Looking for each
  `TEST*(Suite, Name)` grep finds as a node `Suite.Name`: 4735 of 4876 are
  functions; 7 are methods `MapFieldStateTest.MapFieldStateTest.Clear`...
  (`map_field_test.cc`: the grammar's recovery puts them in that class's
  body), 134 are no definition (in an error node, among them
  `arena_unittest.cc` 29, `text_format_unittest.cc` 28, `map_field_test.cc`
  7, `memory_align_test.cc` 13). T-0117 added 3 of its 74 `PB_TEST*` (2 in a
  `#define`'s body, 1 read as an `#undef`'s argument), PR #136's review 9
  `TEST(GENERATED_MESSAGE_TEST_NAME, X)` whose suite `erased` blanked.
  T-0115: the first error node of the 26 files holding such a test was
  mostly `erased` itself, blanking a constant: in a directive in 11
  (`#if PROTOBUF_RTTI`, `#if GTEST_HAS_DEATH_TEST` 4, `#if UPB_FASTTABLE`,
  `#define PY_SSIZE_T_CLEAN`), after `::` or in an expression in 7
  (`unittest::FOREIGN_LITE_BAZ`, `UnknownField::TYPE_VARINT`), an enum's in
  1 (`map_field_test.cc`), a test's suite in 1 (`compiler/cpp/unittest.cc`);
  the 6 others opened at no macro (`memory_align_test.cc` and
  `repeated_field_unittest.cc` at their first lines, a `;` missing before a
  `TEST` in 3 and at `text_format_unittest.cc`'s `MATCHER_P2`). A name made
  like a macro is
  kept where only a constant stands (after `::`, `(`, `,`, `=`, `case`,
  `return`, `#define`, `#undef`; before `,`, `=`, `)`), and a conditional
  directive is blanked whole, as C#'s. On protobuf, the files with an error
  node 765 -> 334, functions and methods 30761 -> 31133; 4844 of the 4876
  gtest tests are functions (the 7 methods among them), 72 of the 74
  wrapped; the 34 left are an open entry. 0 dangling; libsignal's and Grid
  Zero's graphs identical.

Settled by tickets (2026-12-02):

- **A host's own gtest wrapper is one function per file.** [T-0117]
  (protobuf, sample host, 2026-11-29, T-0105) protobuf's
  `PB_TEST(Suite, Name)` and `PB_TEST_F` (51 and 23,
  `src/google/protobuf/testing/protobuf_test.h`) wrap gtest's: the generic
  reader names gtest's five macros only, so each file's `PB_TEST` tests are
  one function `PB_TEST`, as gtest's were before T-0105. Found by counting
  every `*TEST*(` grep finds at a line's start. A host setting naming its
  test macros (`graphe.toml`) would avoid it.
  T-0117: no setting; the C++ query takes any upper-case macro ending in an
  underscore and `TEST`, `TEST_F` or `TEST_P`. 71 of the 74 are `Suite.Name` (10 functions
  `PB_TEST*` gone, their 123 call sites owned by the tests, no target lost);
  2 are in a `#define`'s body, 1 the grammar reads as an `#undef`'s
  argument; nothing else changed, 0 dangling; libsignal's and Grid Zero's
  graphs identical.

- **Kotlin's `ByteArray(32)` is a reference to a Java class of its name.**
  [T-0108] (libsignal, sample host, 2026-11-19, T-0042) Since Java and
  Kotlin are one entry, Kotlin's `ByteArray(32)`, the standard library's, is
  a `references` link to libsignal's Java `zkgroup.internal.ByteArray` (24
  links; libsignal's Kotlin imports its own as `SignalByteArray`). A
  capitalised call is taken for a type of the host by its last name: a list
  of Kotlin's standard types never referenced would drop it.
  T-0108: the Kotlin query references no standard type a bare call builds
  (`ByteArray`, the other arrays, `Pair`, `String`...); 19 of the 24 links
  gone (23 sites), the 5 left right (`DonationPermit.kt`'s supertypes write
  `org.signal.libsignal.zkgroup.internal.ByteArray`), nothing else changed,
  0 dangling; protobuf's graph identical.

- **A C amalgamation makes every name it repeats ambiguous.** [T-0107]
  (protobuf, sample host, 2026-11-19, T-0034)
  `php/ext/google/protobuf/php-upb.{c,h}`
  and `ruby/ext/google/protobuf_c/ruby-upb.{c,h}` are upb's sources
  concatenated: each upb function is defined 3 times, so
  `upb_Arena_Malloc`'s 197 calls are not attributed (grep: 212 lines).
  Without those 4 files, `ambiguous` 79088 -> 56664 and `ours?` 36523 ->
  48720 of the C/C++ sites. A `graphe.toml` `exclude` would drop them; telling a
  generated or concatenated file from the code would be the generic reader's
  own, as Java's repeated generated file. T-0079 (2026-11-27) does not name
  them: their header is `/* Amalgamated source file */`, no marker it
  knows, and protobuf marks no `linguist-generated`. With 34 of its 44
  generated `.pb.h`/`.pb.cc` dropped (the line's), `ambiguous` 79092 ->
  66005 of the C/C++ sites; a marker for upb's amalgamator would name its
  4 amalgamation files.
  T-0107: that marker, a whole line in the leading comments, names the 4
  among the generated files (204 -> 208), 10276 to 12643 ambiguous calls on
  their names each, and `check`'s `exclude` line holds them. Kept, they
  stay ambiguous: what is left is the host's choice.

Settled by tickets (2026-11-29):

- **The Python reader sometimes takes three times as long on Django.**
  [T-0111] (Django, sample host, 2026-11-27, measured for the parallel build)
  Of six builds at `9e2e5a3`, four took 36 to 42 s (the Python reader 15.9 s
  warm, 22.5 s cold), one warm build 65.9 s (the reader 45.7 s), one cold
  57.3 s (35.4 s); the cause is not found. T-0026 saw the first reads of a
  fresh cache take 16 to 29 s (the antivirus, probably). Timing the cache's
  reads apart from the ast walk on a slow run would tell; it weighs more
  than a parallel build would save on Django. T-0087 saw it again, warm:
  three builds of the same code 65.2, 73.8 and 41.9 s, then 41.5 to 45.5 s
  once alternated with the new code's.
  T-0111: Windows Defender scans each cache entry when the build after its
  writing first reads it: 20 to 64 s against 0.3 s, 4 of 4 such builds;
  `graphe/cache` excluded, 0.3 to 0.7 s (docs/sample-hosts.md). The README
  says what to exclude. A single cache file would be one scan, not 2943: not
  built. The sources' rescans are an entry of their own (Open).

- **A Kotlin file with a trailing comma in type parameters is skipped
  whole.** [T-0109] (protobuf, sample host, 2026-11-19, T-0038)
  `tree-sitter-kotlin` 1.1.0 does not read `T : Any,` then `>`:
  `ExtendableMessageExtensions.kt` and its lite twin, 2 of the 5 Kotlin
  files skipped and named at each build. Erasing the trailing comma
  (`erased`) would read them.
  T-0109: the JVM entry erases a comma before `>`, columns kept; both files
  read, 2 files and 6 methods more, their 6 calls ambiguous, 0 dangling; the
  Java links identical on protobuf and libsignal.

- **A file's gtest tests are one function.** [T-0105] (protobuf, sample host,
  2026-11-19, T-0034) `TEST_F(Suite, Name) { .. }` parses as a function
  `TEST_F`: protobuf's 4824 tests are one `TEST_F`, `TEST`, `TEST_P` or
  `TYPED_TEST` per file, so `callers` says `TEST_F` where grep says the test
  name. Naming a test by its suite and name (`Suite.Name`) would take a
  query of its own for a macro call with a body.
  T-0105: such a definition is the function `Suite.Name` (`@suite`), owning
  its calls; on protobuf the 259 functions `TEST*` give way to 4735
  functions `Suite.Name` and 7 methods, 0 dangling; the 134 others, in error
  nodes, are an entry of their own (Open).
- **A Swift nested function is no definition.** [T-0104] (libsignal, sample
  host, 2026-11-19, T-0037) A `func` inside a function (`check` in
  `ChatServiceTests.swift`) is not captured, its calls its enclosing
  method's; operators (`static func ==`) and subscripts likewise. The query
  takes a type's or an extension's direct children only, the one way to
  tell an extension's method from a type's. T-0104: a `func` in any
  function's statements is a `@local` definition (no send reaches it), an
  operator the method `T.==`, a subscript `T.subscript`; on libsignal 39
  definitions more, 64 call sites moved to them, 4 wrong links lost.
- **Java's anonymous classes lose their methods to the enclosing class.**
  [T-0103] (protobuf, sample host, 2026-11-19, T-0033) The 325 methods of an
  anonymous class (`new Runnable() { public void run() {..} }`) are the
  enclosing class's (`A.run`). Making the anonymous body a class would keep
  them apart. Java's nested classes are `Outer.Inner` since T-0043 (Settled).
  T-0103: the body is the class `A.Runnable`, Kotlin's `object :` too; on
  protobuf its 326 declarations are 186 methods of 139 classes (a class's
  bodies of one type merged), 151 call sites from them, none lost.

Settled by tickets (2026-11-28):

- **A Rust type's `impl` in another file than its `struct` is another class
  node.** [T-0102] (libsignal, sample host, 2026-11-19, T-0032) The classes
  of one name are merged per file only: 506 of libsignal's 2053 class names
  have nodes in several files (`Error` 26, `Redact` 16), so 605 of its 3250
  `T { .. }` are `ambiguous` and not linked. `impl<T> Tr for T` draws a class
  `T` (15 files), `impl Tr for Vec<X>` a class `Vec` (10). Swift's
  extensions (T-0037) take the same shape: merging a class's nodes across
  files, or a `@class` that only extends, is the generic reader's own ticket.
  T-0102: an `impl T` joins the `struct T` one other file declares; the
  names in several files 510 -> 306, the ambiguous `T { .. }` 605 -> 403,
  the rest declared in several files (`Error`). Swift's extension was no
  class already; its methods' containment is open above.

- **A dict's `.get(...)` is linked by its name to a nested function `get` of the tests.** [T-0099]
  (graphe, 2026-11-28, T-0095) `explain assemble` lists `calls` to
  `tests/test_issues.py: _github.get:67?`: cli.py's `declaration.get(...)`
  on a dict of graphe.toml, linked by the name alone to the fake `get` the
  test defines inside `_github`; seen by reading the line. `get` is a
  common name for the generic reader (GLOSSARY.md); the Python reader
  linking a call on an untyped receiver to a function nested in another
  (never a method) would not happen if a nested function were no candidate
  for `x.get()`, or if `get` were a common name there too. T-0099: a
  nested function is no candidate for `x.f()` any more.

- **A Python import through a leading folder without `__init__.py` resolves to nothing.** [T-0100]
  (Django, sample host, 2026-11-28, T-0096) Comparing Django's links before
  and after the import names: `tests/sphinx_tests/testdata/package/module.py`
  lost its import of `wildcard_module`, found by diffing the two
  `graphe.json` and reading the file. It imports
  `tests.sphinx_tests.testdata.package.wildcard_module`, through `tests/`,
  which has no `__init__.py` (a namespace package, PEP 420), so the import
  name `sphinx_tests...` does not match. Keeping a leading folder as a
  second key when an import names it would link it; one link in Django.
  T-0100: a module is also found by its path when no import name is that
  name; the link is back, Django's other links, graphe's and Grid Zero's
  unchanged.

- **The generic reader reads its files one after the other.** [T-0092] (protobuf,
  sample host, 2026-11-27, measured for the parallel build, T-0088)
  `read()` of protobuf's 1363 C/C++ files: 6.26 s serial, 1.92 s over 4
  processes, 1.60 s over 8 (x3.9, the results equal to the serial run's); the linking
  stays serial. T-0088 runs one process per reader, Django having nothing
  to gain from this split; to take it when a host's build is dominated by
  one generic language. Since T-0088 the readers run at once, so the
  largest one is the readers' critical path (protobuf's C/C++, gitea's Go):
  T-0092 splits its files.
  T-0092: a language's files of 4 MB or more are read over 8 processes of
  their own, the linking on the results in their order (ADR 0005): gitea
  9.62 -> 7.16 s, protobuf 15.47 -> 12.93 s, libsignal unchanged;
  `graphe.json` identical.

- **The Python reader does not link `module.f()` when the module comes by `from package import module`.**
  [T-0096] (graphe, 2026-11-28, T-0095) Checking that `issues.tickets` had its
  caller: `callers tickets` said nothing calls it, and so did `callers
  enrich` (cli.py's `core.enrich(...)`) and `callers listing` but for one
  call from root.py itself (cli.py's `graphe_root.listing()`); found by
  reading core.py and cli.py. The cause is wider: the reader names a module
  by its path (`src.graphe.core`), so in a `src/` layout no `graphe.*`
  import resolves (`callers run_reader`: nothing either).
  T-0096: a module resolves by its import name, its leading folders that are
  no package left out (`graphe.core`); `callers run_reader`, `enrich` and
  `tickets` name `assemble`, `assemble` and `_link_documents`.

Settled by tickets (2026-11-27):

- **A Java call to an abstract method is linked to none of its
  implementations.** [T-0081] (protobuf, sample host, 2026-11-19, T-0033) An abstract
  method has no node, so `input.pushLimit(n)` (407 calls) is `ambiguous`
  between `ArrayDecoder.pushLimit` and `StreamDecoder.pushLimit`, the nested
  implementations of `CodedInputStream.pushLimit`. Linking the call to the
  abstract method needs its node and the receiver's type: a dedicated Java
  reader (ADR 0003).
  T-0081: an abstract method is a node, which a method of its class or of a
  direct base overrides (`overrides`, by name); a call whose candidates all
  override one declaration goes to it, by name (ADR 0003's amendment), the
  receiver's type unread: `pushLimit` 420 sites, `writeUInt32NoTag` 688,
  `getBytesUntilLimit` 608. On protobuf, 3802 Java call sites linked more
  (20214 -> 24016), none lost or moved, 0 dangling; `ambiguous` 54023 ->
  50237.

- **A Rust `Type::f()` path is not linked when `f` is a common name.** [T-0080]
  (libsignal, sample host, 2026-11-19, T-0032) `T::f()` is a send, like
  `x.f()`: `DeviceId::new` (183 calls), `ProtocolAddress::new` (132),
  `TestStoreBuilder::new` (64) are `common`, never linked, though the path
  names the type; 14660 sends are `common`, 8944 calls `ambiguous`
  (`KeyPair::generate` 118, defined in 6 `struct KeyPair`), against 6702 linked by
  name. Linking `T::f` to the method `T.f` when `T` is a class of the host
  would link most of them, and Java's `C.f()` too: outside "by the name
  alone" (ADR 0003), to decide.
  T-0080: a send qualified by a class of the host has that class's methods
  for candidates, a common name too, linked by name when one is left
  (ADR 0003's amendment): `DeviceId::new` 184 sites, `ProtocolAddress::new`
  132, `TestStoreBuilder::new` 64; Java's and Kotlin's `C.f()` too. On
  libsignal, 2629 `calls` links more; on protobuf, 3112; none lost, 0 dangling. What is left is open below (a Rust
  path's modules).

- **Vue is not read.** [T-0082] (graphe, the user's request, 2026-11-27) README's
  "Not read" row: a Vue host gets no graph of its components, nor of the
  calls in their template. `.jsx` and `.tsx` are read since T-0076 (the
  JavaScript grammar, the TSX one); what is left is Vue (T-0082): a `.vue`
  file's `<script>` and template would take Svelte's path. A JSX
  `<Component/>` as a link is the framework entry's (T-0047).
  T-0082: a `.vue` file's script and template take Svelte's path, the
  script in the grammar its `lang` names.

- **A module variable holding a multi-line string runs to the end of its
  file.** [T-0083] (graphe, 2026-11-27, T-0075) `graphe affected` listed
  `tests/test_host.py::GRID_ZERO_TOML` as touched by lines added at the end of
  the file: its extent ran to the end. The cause: `core.extent` counted the
  parentheses of the regex on its first line as a signature never closed.
  T-0083: the parentheses inside a string do not count, the lines of a string
  over several lines are the block's; GRID_ZERO_TOML reads 405-419, and the
  other extents it changed on this repository end where their statement does.

- **What a diff reaches takes one `callers` per function.** [T-0075]
  (graphe, comparison with graphify, 2026-11-27) `graphe affected [REV]`
  maps `git diff REV` to the nodes it touches, the definitions it removes,
  then their callers to `--depth`.

Settled by tickets (2026-11-25):

- **On a large repository, a stale query waits for a whole build.** [T-0026,
  T-0046] (Django, sample host, 2026-11-18, T-0016) 48 s per build. T-0026:
  each Python file's parse and definitions cached (about 4.6 s less), the
  graph identical; T-0046: the layout out of `build`, made by `graphe view`
  on demand: a stale query 81.0 -> 67.7 s (medians, cache warm), the graph
  identical but for `x`/`y`. What remains is in Open.

Settled by tickets (2026-11-19):

- **PHP's pattern reader reads no class nor method.** [T-0044, T-0045]
  (4cast, Grid Zero, protobuf, 2026-11-19) `graphe_php.py` read 5 functions
  of protobuf's PHP, the generic entry 156 classes and 1723 methods; on 4cast
  both link the same 81 calls. Since T-0045 the generic entry is the `php`
  reader, with the PHP reader's `case 'x':` actions (`@action`): Grid Zero's
  8 actions, 2 `dispatches` and its extension's 6 `sends` kept, its graph the
  same but for the ids (`_php`), the calls' lines and confidence (`INFERRED`).
- **Java's nested classes lose their outer name.** [T-0043] (protobuf,
  sample host, 2026-11-19, T-0033) A nested class was named by its own name:
  each generated message's `Builder` of one file was one class, their
  methods of one name one method; C#'s `Types` likewise (T-0035). A class in
  a class is `Outer.Inner` since T-0043, in every language of the generic
  reader: protobuf's Java `Builder` 29 -> 74 classes, C#'s `Types` apart in
  10 files, Kotlin's sealed `Success` in libsignal (34). The price: longer
  names in the answers (`callers ByteString.copyFromUtf8` 9569 -> 11526
  bytes, `Proto3GencodeTestProto.TestMessage.Builder.getXBytes`), and a
  method declared outside its nested class is `Inner.m` (C++'s
  `Outer::Inner::m`, 108 on protobuf; Kotlin's extensions, 29 on libsignal;
  `shortcut:`).
- **Kotlin's calls to its host's Java are not linked.** [T-0042] (libsignal,
  sample host, 2026-11-19, T-0038) 488 of the 1822 Kotlin sites `external`
  named a definition of libsignal's Java (`nativeHandle` 71, `makeCancelable`
  69, `fakeConnect` 58, `guardedMap` 48). Java and Kotlin are one entry,
  `java`, since T-0042: 401 Kotlin sites linked (`fakeConnect` is ambiguous,
  three Java classes define it), `callers NativeHandleGuard.nativeHandle` 30
  -> 99. A name both define is ambiguous where each language's was linked
  (`filterExceptions`, 246 sites, a Kotlin twin of the Java one).
- **A C# property is no definition.** [T-0041] (protobuf, sample host,
  2026-11-19, T-0035) The calls of a property's `get`, `set` and `=> expr`
  belonged to its class: `callers ProtoPreconditions.CheckNotNull` listed
  generated classes (`Person:56`, 98 of its 138 callers). A property is the method
  `C.P` since T-0041: 270 callers, the setters (`Person.Name:109`). Its name
  among the definitions makes `JsonToken.Name` ambiguous (27 sites, a
  `shortcut:`).
- **A Rust file with `dyn 'a + Trait` is skipped whole.** [T-0040] (libsignal,
  sample host, 2026-11-19, T-0032) `tree-sitter-rust` 0.24.2 rejects a
  lifetime first in a trait object (`Box<dyn 's + FnOnce(..)>`):
  `rust/bridge/shared/types/src/net/tokio.rs`, 1 of 612 files. Rust is
  `tolerant` since T-0040: the error is the one `'`, the file's 20
  definitions are read, `TokioAsyncContext.run_future_boxed` among them.
- **A Go file in Go 1.26's syntax is skipped whole.** [T-0039] (gitea, 2026-11-19,
  T-0031) 47 of gitea's 3199 Go files were skipped (`new(expr)`, generic
  methods), their definitions lost everywhere (`ctx.ServerErrorAuto`
  `external` at its 1226 calls). Go is `tolerant` since T-0039: the files are
  read for their valid part, `ctx.ServerErrorAuto` linked at its 1234 calls.
  What remains, the generic methods, is open above.
- **A host in another language gets no graph.** [T-0030] (All hosts, 2026-11-18,
  the user's request) Only Python, GDScript, PHP and JS/TS/Svelte have a
  reader: a Java, C#, Go, Rust... host is grep only. Decided in a grilling
  session: a generic reader first, every link by name, for many languages
  at once; a dedicated reader for one language only when this backlog shows
  the generic one falls short on a real host (as ADR 0002 does for the
  TypeScript compiler). First languages: Java, C#, Go, Rust, Ruby, C, C++,
  Swift, Kotlin, by queries of ours, specified per language in
  `docs/readers.md`; their grammars pinned in the main dependencies. A call is
  linked only when its name has a single definition, the others counted as
  not attributed. A language is done on a public sample host: builds, 0
  dangling, `check` coverage, 3 queries compared with grep (ADR 0003). The
  sample hosts, pinned, in `docs/sample-hosts.md`, summed up in the README:
  protobuf, libsignal, gitea (and Django). T-0030; Go is read since T-0031
  (gitea), Rust since T-0032 (libsignal), Java since T-0033 (protobuf), C and
  C++ since T-0034 (protobuf), C# since T-0035 (protobuf), Ruby since
  T-0036 (protobuf), Swift since T-0037 (libsignal), Kotlin since T-0038
  (libsignal).

Settled by tickets (2026-11-18):

- **The tests that compare a whole message** stay outside the graph. [T-0029, wontfix]
  (Grid Zero) The tests are excluded from it.
- **A "where does X work" question needs a bench, not a query.** [T-0028, wontfix]
  (Grid Zero, 2026-11-02, prévisionniste) To know in which scenarios the aid
  acts, every scenario had to be played. The graph says who reads
  `PREVISIONNISTE`, not which data make it active (a weather window that
  contains line incidents). To be kept outside the graph.
- **The translation files are outside the graph.** [T-0027, wontfix] (Grid Zero, 2026-11-02)
  - `godot/i18n/*.po` are read by grep. Probably to be kept that way:
    `tools/i18n.py etat` already says what is missing.
- **`explain` does not say what it misses.** [T-0025] (Django, sample host,
  2026-11-18, T-0016) `explain query.py::QuerySet.filter` gives 3 callers,
  but grep finds hundreds of `.filter(` calls: a manager
  (`Model.objects.filter`) is a receiver whose type the reader does not
  know. The graph could count the unresolved calls by name in each body
  (the `check` sites have them) and show "plus N `.filter()` not
  attributed" so that the agent knows when to grep.
- **A function named with its arguments is not linked.** [T-0024] (4cast,
  2026-11-18, T-0015) Issue 48 writes `` `ndviRecent(geometrie, aujourdhui)` ``:
  the core's backticks take `name` and `name()` only, so `explain
  ndviRecent` names no issue. 4 such citations in 4cast. Taking any
  `(...)` would change Grid Zero's links (its snapshot).
- **A PHP file's top-level calls belong to nothing.** [T-0023] (4cast, 2026-11-18,
  T-0015) `api/index.php` routes at the top of the file (`route_zones($db,
  ...)`, `match` on `$chemin`): the PHP reader reads calls only in bodies, so
  `explain route_zones` shows no caller. The JS reader gives them to the
  file node; the PHP reader could do the same.
- **The calls in a Svelte component's markup are not read.** [T-0022] (4cast,
  2026-11-18, T-0015) Only the `<script>` goes to the grammar; the markup is
  blanked out. About 213 calls in the markup of 17 components
  (`onclick={() => rafraichir(1)}`, `{jourCourt(j.date)}`) are missed: 36 of
  the 77 component functions have no caller. The reader could parse each
  `{...}` of the markup as an expression, its calls belonging to the file.
  A component used as `<Mini />` is only an `imports` link, never a call.
- **A call in a test's callback belongs to the file.** [T-0021] (dpe, 2026-11-18, T-0014)
  `test('...', () => { compute(...) })`: the caller is `compute.test.mjs`,
  not the test, which is not a node. `explain compute` lists 20-odd test
  files rather than the tests.
- **The test harness's methods are linked by the name.** [T-0020] (4cast,
  2026-11-18, T-0015) `faux.de()`, `faux.vider()`... in `tests/api` (31
  sites, `ours?`): the right method, but INFERRED. Same cause as the methods
  of an object literal (dpe, above).
- **The methods of an object literal are not nodes.** [T-0020] (dpe, 2026-11-18, T-0014)
  dpe's UI tests build a page object (`return { async saisir(id, v) {...} }`)
  and call `p.saisir()`, `p.clic()`, `p.ep()`, `p.stocke()`: about 150 member
  calls classified `member`, linked to nothing. The imports would not catch
  them (the object is returned, not exported); the types would (ADR 0002).
  The JS reader could make a node of such a method, then link `x.m()` by the
  name as it does for class methods.
- **A Svelte prop called is `unknown`.** [T-0019] (4cast, 2026-11-18, T-0015)
  `let { onouvrir } = $props()` declares it at the top of the component,
  which `_declared` does not see (functions only): `onfini()`, `onouvrir()`,
  `onchoix()`, about ten sites. Nothing missed, the verdict only.
- **A re-exported npm name is `absent`, not `external`.** [T-0018] (dpe, 2026-11-18,
  T-0014) `ui_helpers.mjs` re-exports `VirtualConsole` from `jsdom`;
  `new VirtualConsole()` in `ui.test.mjs` follows the import to a name of
  ours that is not defined. One site; nothing missed.

Settled together (2026-11-05, T-0354):

- **A value exchanged between the two languages.** (T-0351) `"coupee"`,
  written by `InterconnectionFleet.settle_severed` and compared by
  `texte_d_interconnexion`; `"reparer_liaison"`, from the game's thread to
  the debrief. A `value` node per string written in Python and in GDScript:
  `search coupee`, `explain '"coupee"'`. Also covers the keys of the other
  messages (`"tiree"`, `"defi"` of the catalogue).
- **A field written by keyword.** (T-0351) `EngineState(...,
  interconnection_unavailable_reason=...)`: `Engine.step` writes it.
- **The scenarios' hints.** (T-0337) A `hint` node per `[[hints]]`, linked
  to the functions whose text it cites between « ».
- **The Moonshot journal.** A node per iteration, linked to the tickets it
  cites (« T-0350 à T-0352 » included).

Settled together (2026-11-03, commit « graphe : champs, clés de l'état,
alias d'import, tickets »):

- **A class has its extent, and its fields are nodes.**
  `explain GenSpec --source` prints the class; `explain
  EtatDeJeu.manque_prevu_tranche` says who writes it (`_prevoir_le_manque`)
  and who reads it, on the Python side when the receiver's type is known.
- **The keys of the state lead to the client.** `state.get("demand_mw")` or
  `state["demand_mw"]` in a GDScript script reads the field (by the name):
  the field `manque_prevu_tranche` leads to `_manque_prevu_text`.
- **A Python import alias is sure.** `aides_de_camp.PREVISIONNISTE`
  reads the constant of `simulation/game/aides.py` as EXTRACTED.
- **Tickets are nodes.** The code that cites `T-0307` leads to it by
  `cites`; a ticket leads by `names` to the functions it writes between
  backticks. `explain _rafales` says T-0307 and T-0328. They form their own
  community, so as not to merge those of the code.

- **Accents came out as « D?fi » when a program reads the output.**
  (2026-11-02, T-0310) `explain envoyer_defi` printed « D�fi du
  jour »: Python writes cp1252 into a pipe. The output switches to UTF-8
  outside a terminal.

- **A Python `X.name` read a GDScript variable.** (2026-11-02,
  tempête) `explain ecrire_le_catalogue` said it reads `graine` of
  `godot/menu/fond_menu.gd` "by name", for an `examen.graine`. The link by
  name now stays within its language.

Settled together (commit « graphe : variables, source, PHP, textes et
commentaires »):

- **Module variables and constants are not nodes.** `variable` and
  `constant` nodes, `reads` and `writes` links; `explain _tirage` says who
  writes it and who reads it.
- **The graph says where the code is, not what it contains.** Each body has
  its end line; `explain X --source` prints its lines.
- **`search` takes a name, not a line of code.** `def`, `func`, `class`,
  `function`, `const` and `var` at the head are removed.
- **The online service's PHP is outside the graph.** `tools/graphe_php.py`:
  functions, actions, calls; the client's `{"action": ...}` lead to the
  actions by `sends`.
- **A name written through its preload constant is not recognised.**
  `callers Progress.record` finds `godot/settings/progress.gd`.
- **A displayed text does not lead to its code.** The texts of `I18n.t`
  are stored on their function; `search "Réseau stable"` leads to
  `_update_ui_from_state`.
- **A concept said in French in the comments cannot be found.** The
  comment above each function is stored on it; `search clarte` finds the
  functions of daylight.

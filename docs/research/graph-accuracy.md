# How a code graph's accuracy is measured, and the ground truth each host language can get (T-0159)

Researched 2026-12-09, for [T-0159](https://github.com/amelienbergerot/graphe/issues/214), part of the map [T-0158](https://github.com/amelienbergerot/graphe/issues/213). It serves the backlog entry "How right the graph is, nobody measures". Primary sources only: the papers themselves (arXiv, the ISSTA 2024 preprint, the conferences' and publishers' abstract pages), the indexers' own READMEs and docs, the SCIP schema, the LSP specification, and language servers' own documentation. No indexer was installed or run. Where a host's own files say something, they were read in the clones under `E:\dev\hosts` (the commits pinned in `docs/sample-hosts.md`). A claim marked **not verified** is one no primary source answered.

## 1. How tools and research measure a call graph's accuracy

### The three approaches

Helm et al. define the two measures: "Precision is the percentage of calls in the static CG that can be executed at runtime. Recall is the percentage of calls executable at runtime that occur in the static CG." A true ground truth "would entail capturing all possible program executions which is an undecidable problem", so research uses three substitutes ([Helm et al., "Total Recall? How Good Are Static Call Graphs Really?", ISSTA 2024](https://sse.cs.tu-dortmund.de/storages/sse-cs/r/Publications/Preprints/dyncg-issta-2024.pdf), §1 and §2):

- **Micro-benchmarks**: "small programs that exercise individual language features and respective hand-crafted CGs." They find sources of unsoundness "but do not provide any indication of what the concrete recall and precision of CG analyses are."
- **Call-graph size**: comparing how many edges two tools find. "A smaller CG is not necessarily more precise—the smaller size could also be a result of lower recall."
- **Dynamic baselines**: run the program, record the calls, and use them as the reference. Their choice of entry points and inputs biases the result. A high-coverage baseline from other entry points lowers measured recall, and a low-coverage one lowers measured precision. The paper's own method fixes the entry points and grows the input corpus (manual inputs, then coverage-guided fuzzing) on four Java programs.

### The studies, and what each takes as ground truth

| Study | Language | Ground truth | Per what | Result |
|---|---|---|---|---|
| PyCG ([Salis et al., ICSE 2021](https://arxiv.org/abs/2103.00587)) | Python | A micro-benchmark "containing small Python programs" and macro-benchmarks of "popular real-world Python packages". Helm et al. add that the reference graphs were made "by hand in a time-consuming process". | Language feature (micro), package (macro) | "precision ~99.2%, and adequate recall ~69.9%". Helm et al.: it "passes 103 of 112 (92%) micro-benchmark tests, yet the recall measured on five real-world applications is only 70%". |
| PyCG, 2026 restart ([README](https://github.com/vitsalis/PyCG)) | Python | "60 real packages with hand-written call graphs" | Edges inside and outside the package | Inside the package: precision 0.936, recall 0.884. Against pyan3, PyCG 2021 and JARVIS, recall 0.884 vs 0.503, 0.436, 0.416. |
| [Sui et al., ICSE 2020](https://2020.icse-conferences.org/details/icse-2020-papers/47/On-the-Recall-of-Static-Call-Graph-Construction-in-Practice) | Java | "an oracle of actual program behaviour recorded from executions of built-in and synthesised test cases" | Program | Recall only: "the median recall is 0.884", 0.935 with dynamic-feature support. "built-in tests are significantly better to expose dynamic program behaviour than synthesised tests." |
| Judge ([Reif et al., ISSTA 2019](https://conf.researchr.org/details/issta-2019/issta-2019-Technical-Papers/24/Judge-Identifying-Understanding-and-Evaluating-Sources-of-Unsoundness-in-Call-Grap)) | Java | "an extensive test suite related to sources of unsoundness" | Language feature or API ("capability profiles" of Soot, WALA, DOOP, OPAL) | Support for soundness-relevant features "differs vastly". Comparing the same algorithm across frameworks is "bogus". |
| [Antal et al., SCAM 2018](https://arxiv.org/abs/2405.07206v1) | JavaScript | The edges the five tools found, as a union. How each edge was judged true is not in the abstract (**not verified**). | Tool, on 26 SunSpider programs and 6 Node.js modules | ACG and TAJS "together covered 99% of the true edges found by all algorithms" at 98% precision. The two tools that read real modules agreed on "almost 60%" of edges. |
| [Pruijt et al., Software: Practice and Experience 47(2), 2017](https://research-portal.uu.nl/en/publications/the-accuracy-of-dependency-analysis-in-static-architecture-compli/) | Java | A hand-built benchmark of 34 dependency types, plus FreeMind | **Dependency type** (call, import, inheritance...): the only study here scored per relation | Ten tools reported on average 77% of the benchmark's dependencies and about 72% in FreeMind. It lists 10 hard-to-detect dependency types. |

### What the indexers themselves test

Indexers check fixed cases written by hand. None of the sources found publishes a precision or recall on real repositories, per relation or otherwise.

- **Kythe's verifier** reads goals written in comments of the source (`//- @foo ref Bar`) and checks them against the indexer's facts. It can assert absence too: "Negated goal groups" start with `!` ([Kythe verifier](https://kythe.io/docs/kythe-verifier.html)). It is a per-case oracle for false links and missed links alike.
- **SCIP's CLI** has `scip test`, which "Validates whether the SCIP data present in an index matches that specified in human-readable test files", and `scip snapshot` for golden files ([CLI.md](https://github.com/scip-code/scip/blob/main/docs/CLI.md)).

### What this means for graphe

- Precision can be estimated by sampling the graph's own links and judging each. Recall cannot. It needs a reference set drawn independently of the graph: a hand-labelled sample of call sites, another tool's output, or a run's trace.
- Another static tool as reference brings its own misses. Judge and Antal et al. show tools disagree widely. A disagreement between graphe and the reference has to be judged, on a sample, before it is counted as graphe's error.
- A dynamic trace only gives `calls`, and only those the run reaches. It bounds recall from below and says nothing about `imports` or `contains`.
- A micro-benchmark per language feature (Judge, PyCG's micro suite) is what graphe's tests already resemble. Helm et al.'s PyCG figures (92% of features passed, 70% recall on real code) show why it does not stand in for a measure on a host.

## 2. What SCIP gives for graphe's relations

From [`scip.proto`](https://raw.githubusercontent.com/scip-code/scip/main/scip.proto):

- An `Occurrence` has a range, a `symbol` and `symbol_roles`: `Definition`, `Import` ("Is the symbol imported here?"), `WriteAccess`, `ReadAccess`, `Generated`, `Test`, `ForwardDefinition`.
- **No role or field tells a call from another reference.** The closest is `SyntaxKind.IdentifierFunction`, "Function references, including calls". It is a highlighting class and optional.
- `typed_enclosing_range` holds the "Half-open source range of the nearest non-trivial enclosing AST node". It is optional, and whether each indexer fills it is **not verified**.
- `Relationship` has `is_reference`, `is_implementation`, `is_type_definition` and `is_definition`. `SymbolInformation.Kind` names `Function`, `Method`, `AbstractMethod`, `StaticMethod`, `TraitMethod`, `ProtocolMethod` and others.

Per graphe relation:

- **`contains`**: the symbol's descriptors already nest (namespace `/`, type `#`, method `().`; see similar-tools.md), so a definition's container is read off its symbol. This is the cheapest relation to check.
- **`imports`**: occurrences with the `Import` role, but only where the indexer sets that role (**not verified** per indexer).
- **`calls`**: a reference to a `Function`/`Method` symbol inside a definition's range. That over-counts: a function passed as a value, or a method named in a decorator, is a reference too. Joining on graphe's own call-site position keeps only references that are calls. The caller comes from graphe's node ranges when the indexer emits no enclosing range. SCIP then judges the target, and graphe's tree-sitter parse says the site is a call.
- **`inherits` / `overrides`**: `Relationship.is_implementation` (similar-tools.md's `Dog#sound()` example).
- **Reading the index from Python**: SCIP lists no Python binding (similar-tools.md). `scip print --json` and `scip expt-convert` (to SQLite) read it without one. In SQLite, occurrences "are stored opaquely as a blob" ([CLI.md](https://github.com/scip-code/scip/blob/main/docs/CLI.md)), so JSON is the readable path.

**The LSP alternative for calls.** Call hierarchy has been in the protocol "Since version 3.16.0". `callHierarchy/outgoingCalls` returns `CallHierarchyOutgoingCall { to, fromRanges }`, "The range at which this item is called" ([LSP 3.17](https://microsoft.github.io/language-server-protocol/specifications/lsp/3.17/specification/)). It is a call relation, not a reference, but it costs one request per function, through a running server. Servers differ:

- gopls: "Dynamic calls are not included" ([gopls navigation](https://go.dev/gopls/features/navigation)).
- clangd: outgoing calls only since 20.1.0 ([release notes](https://releases.llvm.org/20.1.0/tools/clang/tools/extra/docs/ReleaseNotes.html)).
- Pyright: "View call hierarchy information" ([features.md](https://raw.githubusercontent.com/microsoft/pyright/main/docs/features.md)).
- Ruby LSP: does not list call hierarchy, and "only constants are currently supported" for find references ([Ruby LSP](https://shopify.github.io/ruby-lsp/)).

## 3. The ground truth each sample-host language can get

Hosts and file counts are from `docs/sample-hosts.md`. "Pin" is what the host's own files at its pinned commit require, read in the clones.

| Language | Sample hosts | Compiler-based source | What it needs (its docs) | Platforms (its docs) | Pin at the host's commit |
|---|---|---|---|---|---|
| Python | django (2943), graphe, protobuf (105), flatbuffers (129) | [scip-python](https://github.com/sourcegraph/scip-python), a pyright fork. LSP: Pyright, call hierarchy listed. | Python 3.10+, Node 16+, "activate your virtual environment" with the host's packages, pip (or a hand-written `--environment` file). OOM advice: `--max-old-space-size=8192`. | Not stated | django: `pyproject.toml` (its deps installed into a venv) |
| Go | gitea (3199), flatbuffers (54) | [scip-go](https://github.com/scip-code/scip-go): uses "a few different `go` commands". [`callgraph`](https://raw.githubusercontent.com/golang/tools/master/cmd/callgraph/main.go) gives a call graph outright: `-algo` `static` ("static calls only (unsound)"), `cha`, `rta` (needs "a whole program (main or test)"), `vta`. gopls call hierarchy excludes dynamic calls. | The `go` toolchain. Module download is not mentioned (**not verified**). | Not stated | gitea `go.mod`: `go 1.27`, `toolchain go1.27.4` |
| Rust | libsignal (612), anyhow, tokio, bevy, protobuf (128), flatbuffers (169) | rust-analyzer's `scip` command: `scip <path> [--output] [--config-path] [--exclude-vendored-libraries] [--num-threads]` ([flags.rs](https://raw.githubusercontent.com/rust-lang/rust-analyzer/master/crates/rust-analyzer/src/cli/flags.rs)). It has no `--disable-build-scripts` or `--disable-proc-macros`; `analysis-stats` has both. | Cargo and the host's toolchain. Whether `scip` runs build scripts and proc macros by default is **not verified**. | Not stated | libsignal `rust-toolchain`: 1.98.1. bevy `rust-version = "1.100.0"`. tokio 1.85. |
| Java | guava (3254), gson, javapoet, libsignal (344), protobuf (293) | [scip-java](https://scip-code.github.io/scip-java/docs/getting-started.html): "a Java compiler plugin that runs as part of your regular compilation". Maven, Gradle, sbt, Bazel and Mill are supported; Ant, Buck and Android Gradle are not. | A full compile. Java 11, 17 and 21 (17 and 21 with `--add-exports`); "Java 7 and 8: not supported". It may clean "the compile cache before indexing". | Not stated (its launcher instructions include Windows commands) | guava `pom.xml`: `maven.compiler.release` 8; gson `release` 11. Whether a release-8 target blocks indexing on a JDK 11+ is **not verified**. |
| Kotlin | moshi (99), okio (327), ktor (2653), libsignal (125), flatbuffers (75) | scip-java, Gradle only: "The Kotlin support in scip-java is less mature compared to the Java and Scala support". LSP: [kotlin-lsp](https://github.com/Kotlin/kotlin-lsp) is "in the Alpha state", "partially closed-source", and lists Call Hierarchy. | A Gradle build | Not stated | Gradle 9.5.1 (moshi), 9.8.2 (okio), 9.9.1 (ktor). okio and ktor are multiplatform builds; scip-java says nothing of multiplatform (**not verified**). |
| C# | Scrutor (45), Newtonsoft.Json (951), efcore (5957), protobuf (224), flatbuffers (79) | [scip-dotnet](https://github.com/sourcegraph/scip-dotnet): `scip-dotnet index` "at the root of your project". | ".NET 8.0". It says nothing about restore or choosing a solution (**not verified**). | Not stated | Scrutor `global.json`: SDK 10.0.100. protobuf: 8.0.100. efcore: a preview SDK, `12.0.100-alpha.1.26557.102`, with Arcade SDKs and "run ./restore.sh or .\restore.cmd". |
| TS/JS | gitea (276 TS), libsignal (176), flatbuffers (198 TS, 91 JS), django (111 JS) | [scip-typescript](https://github.com/sourcegraph/scip-typescript). LSP: TypeScript's server (call hierarchy **not verified**). | Node 22 or 24, `npm install`/`yarn install` first, a `tsconfig.json`, or `--infer-tsconfig` for JS. "You may experience OOM issues when indexing large codebases." | Not stated | gitea, flatbuffers: `tsconfig.json` at root |
| C/C++ | fmt (75), abseil-cpp (885), duckdb (5138), protobuf (1363), swift-nio/SwiftPM (C parts), flatbuffers (216) | [scip-clang](https://github.com/sourcegraph/scip-clang), "Status: Beta". LSP: clangd, outgoing calls since 20.1.0. | A `compile_commands.json` (CMake `-DCMAKE_EXPORT_COMPILE_COMMANDS=ON`, Bear for Make). It "should preferably run after building", for generated headers. "2GB RAM per core". "pre-compiled headers is not supported". | Binaries for "x86_64 Linux (glibc 2.16 or newer) and arm64 macOS" only, so not this Windows machine without WSL or Docker | fmt, abseil, duckdb: CMake. abseil, protobuf: Bazel too. |
| Objective-C | protobuf (85) | scip-clang names "C, C++ and CUDA", not Objective-C. SourceKit-LSP covers "Swift and C-based languages". | None verified | None verified | None |
| Ruby | httparty (87), faker (567), rails (3504), protobuf (54) | [scip-ruby](https://github.com/sourcegraph/scip-ruby), Sorbet-based, "Experimental". Untyped files are indexed "on a best-effort basis", and a file without a sigil is "implicitly being `# typed: false`". | Bundler or a release binary; `sorbet/config` is optional | "x86_64 Linux and arm64 macOS" | None of the three Ruby hosts has a `sorbet/` directory, and rails has no `# typed: true` file. So scip-ruby would index them best-effort only. |
| PHP | protobuf (158), flatbuffers (44), 4cast (the user's) | [scip-php](https://github.com/davidrjenni/scip-php) | `composer.json` and `composer.lock` at the root, "an up-to-date autoloader", dependencies "installed in the vendor directory" | Not stated | flatbuffers: `composer.json` at root (lock **not verified**) |
| Swift | SnapKit (43), swift-nio (558), swift-package-manager (1915), libsignal (218), duckdb (47), flatbuffers (108) | **No SCIP indexer**: the SCIP README lists none, and a search found none. [SourceKit-LSP](https://github.com/swiftlang/sourcekit-lsp) indexes while building. Background indexing "is enabled by default in Swift 6.1 toolchains", "only supported for SwiftPM projects", and "The initial indexing might take 2-3x more time than a regular build" ([background indexing](https://github.com/swiftlang/sourcekit-lsp/blob/main/Documentation/Enable%20Experimental%20Background%20Indexing.md)). | SwiftPM or `compile_commands.json` | Not stated | `swift-tools-version` 6.0 (SnapKit, libsignal), 6.1 (swift-nio, SwiftPM) |
| GDScript | Grid Zero (the user's) | No SCIP indexer listed. Godot's own language server is **not verified**. | | | |

**Dynamic baselines.** Sui et al. and Helm et al. use runtime traces as the reference, recording the calls a test run makes. For Python, `sys.monitoring` ("Added in version 3.12") has `CALL` and `PY_START` events, so a test run can record caller-callee pairs ([sys.monitoring](https://docs.python.org/3/library/sys.monitoring.html)). Equivalents in the other languages (Go, Ruby's TracePoint, JVM agents) were not researched.

## 4. The cost

**Setup.** Each SCIP indexer needs the host to build, or at least resolve its dependencies, at its pinned commit:

- django needs a venv with its dependencies, and Node.
- gitea needs Go 1.27.4.
- libsignal and bevy need Rust 1.98.1 and 1.100.
- Java needs a JDK 11 to 21 and Maven or Gradle 9.x.
- C# needs three SDKs: .NET 8, 10, and efcore's 12 alpha through its restore script.
- TypeScript needs Node 22 or 24 and `npm install`.
- C/C++ and Ruby need Linux or macOS (scip-clang, scip-ruby), and C/C++ a configured build that leaves `compile_commands.json` and the generated headers.

ADR 0002 already set the TypeScript compiler aside because it "would depend on each host's `tsconfig`" (similar-tools.md). Every row above carries that dependency, per language.

**Run time.** No README read here gives an indexing time (**not verified** for every indexer). The only ratios found:

- SourceKit-LSP's initial index takes "2-3x more time than a regular build".
- scip-java's Docker image "has slow performance because it needs to download all external dependencies of your codebase on every invocation".
- scip-clang's resource advice is "2GB RAM per core" and about 2 MB of temporary space per translation unit.

**Labels by hand.** Precision of one relation in one language is a proportion estimated from n sampled links. At 95% confidence, and assuming the worst case of a proportion near 0.5, the margin is 1.96·√(0.25/n):

- n = 96 gives ±10 points.
- n = 385 gives ±5 points.
- T-0099's 48 Django calls give about ±14 points.

Recall needs a second sample of the same size, drawn from the source, not from the graph: random call expressions, each resolved by hand, then looked up in the graph. So per language and per relation:

- about 2 × 96 = 192 labels at ±10 points;
- about 2 × 385 = 770 labels at ±5 points.

`contains` is close to mechanical to check, so `calls` and `imports` carry most of the labelling. How long one label takes was not measured.

## Uncertain

- How Antal et al. judged an edge "true", beyond the union of the tools' edges.
- Whether each SCIP indexer sets the `Import` role and `enclosing_range`. That decides whether `imports` and the caller can be read from the index alone.
- Whether any indexer runs on Windows. Only scip-clang and scip-ruby state their platforms, both Linux x86_64 and macOS arm64.
- Whether rust-analyzer's `scip` runs build scripts and proc macros. Whether scip-java handles guava's release-8 target, and Kotlin multiplatform (okio, ktor).
- Whether efcore's preview SDK restores outside Microsoft's own build.
- No indexer documents a run time. Run times would have to be measured on the hosts, which this ticket did not do.
- Objective-C and GDScript: no compiler-based source was confirmed.

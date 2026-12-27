# The sample hosts

Public repositories on which the readers are measured (T-0030): each pinned to a commit, so that any measure can be replayed. They are cloned outside this repository, shallow; they are measures, not automated tests. The README's "Tested on" table sums up the first four.

To replay a measure, clone at the pinned commit, then build:

```powershell
git init <host>; cd <host>
git config core.longpaths true   # Windows: gitea's paths reach 190 characters
git remote add origin <URL>
git fetch --depth 1 origin <commit>; git checkout FETCH_HEAD
graphe build; graphe check
```

`scripts/sample_hosts.py` does it for every host, or for those it is given by name: it clones each at its commit into `hosts` beside this repository (`--into` otherwise), or moves a clone without changes to that commit, builds it with this checkout's graphe, and diffs its graph against the last one kept: nodes, links gained and lost per relation, links whose end is no node, the build's time. Then it keeps the new graph in place of the last, unless `--keep`: a baseline built once on master serves the branches measured after it.

```powershell
uv run python scripts/sample_hosts.py               # every host
uv run python scripts/sample_hosts.py rails okio --keep
```

`scripts/accuracy.py` measures how right the graph's `calls` are on django, gitea and guava (T-0160, T-0168). It scores the graph against 96 labelled sites per host, kept in `tests/accuracy/<host>.jsonl` beside the labelling prompt (`prompt.md`). Each site is drawn without graphe's readers, and an agent without graphe's access names its target. A reader's pull request quotes the scores of its hosts before and after. A new host needs `draw`, then `label`, which spends the user's subscription.

```powershell
uv run python scripts/accuracy.py score             # the three hosts, their graph built
uv run python scripts/accuracy.py draw gitea; uv run python scripts/accuracy.py label gitea
```

## Django

- **URL**: https://github.com/django/django
- **Commit**: `9e2e5a31e2ef2e8673d3c2a38d2a391dbf42cf23` (2026-11-17). T-0016 and T-0026 recorded no commit: this one, cloned on 2026-11-19, gives their graph exactly (49936 nodes, 153089 links).
- **License**: BSD-3-Clause.
- **Languages**: Python (2943 of its 7104 files), JavaScript (111).
- **`graphe.toml`**: none. `tests/test_runner_apps/tagged/tests_syntax_error.py` does not parse on purpose: skipped (T-0016).
- **Measured by**: T-0016 (the cost and the scale), T-0025 (`explain` says what it misses), T-0026 (the rebuild of a large repository), T-0031 (its row in the README), T-0087 (the host listed once, each file parsed once: the build 44.6 -> 35.8 s, medians of three alternated runs; `graphe.json` identical), T-0088 (the readers in processes: its 111 JavaScript files beside the Python keep it in one process, the build unchanged, 91.7 -> 91.3 s under load; `graphe.json` identical), T-0090 (the leaves folded before Louvain: 49928 nodes -> 41778, `communities()` 12.7 -> 13.2 s, no gain; the build 98.0 -> 89.6 s, medians of three alternated runs on a machine at 57 to 90% load, too noisy to tell; the modularity 0.7484 -> 0.7535, 913 -> 911 communities; `graphe.json` identical but the communities), T-0091 (the core's enrichment in less time: `enrich` 5.6 -> 3.6 s in the build, the build 37.9 -> 36.7 s, medians of three alternated runs on a machine at 5 to 27% load, a first series 35.0 -> 38.9 s, its runs spread over 31 to 42 s: no conclusion on the build; `graphe.json` identical), T-0096 (a Python module resolves by its import name: 2034 of its 2943 modules renamed, no name borne by two; its nodes identical, 727 links more (401 `calls`, 154 `references`, 123 `imports`, 35 `inherits`, 13 `uses`, 1 `reads`, all sure), 26 reads by name become sure (`from pr_quality import check_pr`), 1 lost: `from tests.sphinx_tests.testdata.package.wildcard_module import *`, through `tests/`, a leading namespace package; the walk up from a file's own folder, also tried, renamed as many but gave `apps` and `0001_initial` to two files each and lost 5 more; then a submodule through its package, `import a.b` and `a.b.f()`: 172 links more (46 `uses`, 43 `references`, 35 `calls`, 32 `imports`, 16 `inherits`, all sure), 9 calls by name become sure, none lost, the nodes identical; then `import a.b.c` importing `a.b` too: 31 `imports` more, nothing else changed), T-0093 (on an idle machine, 0 to 6% load: the build 39.62 -> 38.10 s, the code before T-0088 against T-0096's, medians of three alternated runs; its 111 JavaScript files keep it in one process at the new threshold, 200; the time is T-0088's to T-0096's work: the old code's graph has 153112 links, the current one's 153984), T-0111 (the Python reader three times as long at times: Windows Defender's real-time scan; 27 builds timed by part, on a machine at 7 to 14% load, Django on a SATA disk; a steady warm build 32.5 to 34.3 s, its reader 16.5 to 17.7 s (the entries unpickled 6.2 to 6.9 s, the resolution 9.2 to 10.1 s, the cyclic collector's full passes about 8 s over the build), a cold one 38.1 to 41.4 s (`ast.parse` 4.5 to 5.1 s, the walk 3.7 to 3.8 s, the entries written 4.5 to 5.9 s); the first build after the cache is written read its 2943 entries in 20.3 to 63.7 s against 0.3 s, 4 of 4 (the build 54.5 to 97.9 s; once the next build too, 21.6 s), the disk 0 to 5% busy, MsMpEng at 35 to 51% (1 to 8% in the steady builds); Defender's recording of a cold-then-warm cycle: 2942 `.pickle` scanned in 23.2 s, 2336 `.py` in 10.4 s; `graphe/cache` excluded, 4 such first builds of 5 read it in 0.3 to 0.7 s (the build 32.5 to 33.6 s), the fifth in 20.5 s, the first after adding the exclusion, unexplained; in 4 builds of 27, once with the cache excluded, the sources' reads took 9.8 to 16.2 s against 0.5 s (BACKLOG.md); the README says what to exclude; no code changed), T-0116 (the core reaches a function by its label: `graphe.json` identical), T-0118 (the Go reader: `graphe.json` identical), T-0119 (a Go receiver's type: `graphe.json` identical), T-0112 (Rust macros: `graphe.json` identical), T-0121 (Go's methods: `graphe.json` identical), T-0145 (PHP's names folded, `class readonly`, `case "x":`: nodes and links identical), T-0140 (Kotlin's imports: no Java nor Kotlin file, nodes and links identical), T-0128 (Go's interfaces: `graphe.json` identical), T-0149 (a Go interface's embedded types: nodes and links identical), T-0147 (a C++ name qualified up to 8 levels: no C/C++ file, nodes and links identical), T-0148 (a bare call prefers its caller's class, then its file: no generic language, nodes and links identical), T-0150 (Go's promoted methods by the selector rule: no Go file, nodes and links identical), T-0170 (REPORT.md's import cycles without a package's re-exports: 97 cycles of length 4 at most -> 6, all a database backend's `base.py` and its parts; 16 of the 20 shown went through an `__init__.py`). T-0146 built it again with `scripts/sample_hosts.py`, graphe 0.10.0: 49936 nodes, 168109 links, 0 dangling, T-0131 (the Rust reader: `graphe.json` identical), T-0191 (a Python method's overrides: `overrides` +3771, nothing else gained or lost; the functions of `django/` a test reaches 3314 -> 4118 of 9559; 37 of 40 gained callers read by hand can run the override).

## gitea

- **URL**: https://github.com/go-gitea/gitea
- **Commit**: `c376d5d8b126a28781fffb4c8c3fc3b9deab8469` (2026-11-18).
- **License**: MIT.
- **Languages**: Go (3199 of its 6431 files), TypeScript (276), JavaScript (3).
- **`graphe.toml`**: none. The Go grammar does not parse 47 files (Go 1.26's `new(expr)`, generic methods): read all the same since T-0039, their 7 generic methods lost (BACKLOG.md).
- **Measured by**: T-0031 (the generic reader, Go), T-0039 (Go `tolerant`: 0 dangling, no file skipped), T-0043 (nested classes: its graph identical, Go nests no type), T-0092 (its 3199 Go files, 16.5 MB, read over 8 processes: on an idle machine, 0 to 19% load, the build 9.62 -> 7.16 s, medians of three alternated runs, the code before against this one; `graphe.json` identical; 8 workers against 4, 12 and 16, in a series of their own: 7.05 against 7.33, 7.16 and 7.46 s; the split's threshold measured on its first k Go files, in a host of their own, the split off then on: 100 files 0.75 -> 1.31 s, 400 0.99 -> 1.48 s, 800 (2.94 MB) 2.02 -> 2.11 s, 1200 (4.58 MB) 2.95 -> 2.73 s, 2400 5.78 -> 4.46 s, medians of seven runs up to 400, of five otherwise), T-0116 (the core reaches a function by its label: `graphe.json` identical), T-0118 (the Go reader: nodes identical, `calls` pairs 38540 -> 44715, 6735 gained all sure, 560 false ones lost; `references` 5212 -> 9237, 200 lost to a library's type; Go sites `ours` 51425, `ours?` 58121 -> 18657, `ambiguous` 29123 -> 17092, `common` 24888 -> 14086, `external` 52143 -> 59511, `local` 3504; 0 dangling; the build 3 to 5% longer, medians of five alternated runs), T-0119 (a receiver's type: nodes identical, `calls` pairs 47006 -> 52318, 5582 gained all sure, 270 false ones lost; Go sites `ours` 51425 -> 76588, `ours?` 18657 -> 2592, `ambiguous` 17092 -> 3304, `common` 14086 -> 3789, `external` 59511 -> 73999, `local` 3504 -> 4003; block scopes alone: 28 sites `ours` more, 4 pairs gained, none lost; 0 dangling; the build 8.02 -> 8.77 s, medians of five alternated runs), T-0112 (Rust macros: `graphe.json` identical), T-0121 (a method in another file than its type contained by it too: 285 `contains` links more, all EXTRACTED, no other link changed; nodes identical, 0 dangling; 309 of 358 communities the same; the build 8.73 -> 8.91 s, medians of five alternated runs, their ranges overlapping), T-0145 (PHP's names folded, `class readonly`, `case "x":`: nodes and links identical), T-0140 (Kotlin's imports: no Java nor Kotlin file, nodes and links identical), T-0128 (an interface's specs `abstract` nodes, the sends on them sure: 502 `abstract` nodes, 502 `contains`, 1514 `overrides`; `calls` pairs 52547 -> 55603, 3635 gained all sure, 579 lost all by name (418 reached again through a spec their method overrides, 159 false, xorm's, 2 false too); Go sites `ours` 77341 -> 82928, `ours?` 2160 -> 752, `ambiguous` 2970 -> 615, `common` 3692 -> 684, `external` 74098 -> 75281, `local` 4014 -> 4015; its tests reaching code 3009 -> 3011 of 3151; 0 dangling; the build 8.26 -> 8.87 s, medians of five alternated runs), T-0149 (an interface's embedded types `references` uses: 73 read, 37 `references` links gained, each read by hand, all to the host interface embedded (`Logger` to `BaseLogger` and `LevelLogger`, `internal.Indexer` across packages, 16 from the auth sources' `assert_interface_test.go`), none lost; the 36 outside the host (`io`, `context`, `http`, `fs`, `proto`, xorm's `convert.Conversion`, testify's `TestingT`, `error`, `comparable`), each read by hand, unlinked, `RunStdError` still showing none; nodes identical, 0 dangling), T-0147 (a C++ name qualified up to 8 levels: no C/C++ file, nodes and links identical), T-0148 (a generic reader's bare call prefers its caller's class, then its file: Go and TypeScript have their own readers, nodes and links identical), T-0150 (a type's promoted methods merged level by level as Go's selector rule, shared by the sends and the `overrides`: nodes, links and the Go sites identical, no `overrides` nor `calls` gained or lost; the Go contribution 6.14 -> 6.19 s in process, medians of five alternated runs). Its build took 31.4 s in T-0031, before T-0087 to T-0093. T-0146 built it again with `scripts/sample_hosts.py`, graphe 0.10.0: 25043 nodes, 89057 links, 0 dangling, T-0131 (the Rust reader: `graphe.json` identical).
## libsignal

- **URL**: https://github.com/signalapp/libsignal
- **Commit**: `956e1cab1d68291c92f2fcca3c29ec6c3b367e28` (2026-11-17).
- **License**: AGPL-3.0, the only copyleft host.
- **Languages**: Rust (612 of its 1852 files), Java (344), Swift (218), TypeScript (176), Kotlin (125).
- **`graphe.toml`**: none. The Rust grammar does not parse 1 file (`dyn 's + FnOnce`): read all the same since T-0040, it loses no definition.
- **Measured by**: T-0032 (Rust), T-0033 (its Java: 0 dangling, no file skipped), T-0034 (its 2 C headers, `swift/Sources/SignalFfi/*.h`: 544 structs, nothing else changed), T-0037 (Swift: 0 dangling; 10 of its 218 files have an error node, read all the same), T-0038 (Kotlin: 0 dangling, every file parses), T-0040 (Rust `tolerant`: 0 dangling, no file skipped), T-0042 (Java and Kotlin one entry: 0 dangling, its nodes identical, 368 links more), T-0043 (nested classes: 0 dangling, 74 classes more, coverage identical), T-0080 (a qualifier naming a host class: `calls` links Rust 5524 -> 7854, Java 1259 -> 1451, Kotlin 1371 -> 1478, none lost, 0 dangling; the Rust sites linked 6749 -> 9616, the Java/Kotlin ones 3655 -> 4024; `DeviceId::new` 184 sites), T-0081 (declarations: 206 `abstract` nodes, 948 `overrides`; Swift call sites linked 2348 -> 3509, Java 2093 -> 2097, none lost or moved, 0 dangling; `const` 475 sites, `convertReturn` still ambiguous), T-0087 (the host listed once, each file parsed once: the build 10.9 -> 9.1 s, medians of three alternated runs; `graphe.json` identical), T-0088 (the readers in processes, six at once: the build 25.3 -> 17.8 s, medians of three alternated runs on a machine at 85% load; `graphe.json` identical; the pool's threshold measured on its first Rust and Java files, k of each in a host of their own: 200 each 4.03 -> 4.29 s, 300 each 6.20 -> 5.81 s; the pool's cost on a host of 4 files 0.64 s, Grid Zero and that host staying in one process, unchanged), T-0090 (the leaves folded before Louvain: 22780 nodes -> 13562, `communities()` 4.4 -> 3.1 s, the build 16.9 -> 14.5 s, medians of three alternated runs on a machine at 84% load; the modularity 0.9135 -> 0.9145, 344 -> 334 communities; `graphe.json` identical but the communities), T-0091 (the core's enrichment in less time: `enrich` 1.40 -> 0.88 s in the build, the build 6.34 -> 5.81 s, medians of three alternated runs on a machine at 7 to 35% load; `graphe.json` identical), T-0093 (on an idle machine, 0 to 12% load, medians of three alternated runs: the build 8.03 -> 4.79 s, the code before T-0088 against T-0096's; the pool alone, forced off then on, 7.43 -> 4.80 s; the threshold measured again on its first k Rust and k Java files, in a host of their own, the pool off then on: 100 each 0.94 -> 1.07 s, 150 each 1.44 -> 1.52 s, 200 each 1.68 -> 1.65 s, 250 each 1.95 -> 1.94 s, 300 each 2.23 -> 2.18 s, 344 each 2.70 -> 2.61 s (medians of seven runs from 150 to 250, of three otherwise; 200 and 250 within the noise); the pool's cost on a host of 5 files, the `python` and `go` fixtures, 0.18 s, medians of five), T-0092 (its Rust, 7.8 MB, read over 8 processes: the build 5.24 -> 5.26 s, no gain, its Rust not the critical path, medians of three alternated runs on an idle machine; `graphe.json` identical; the code before took 4.79 s in T-0093, idle too: the machine's day, not the code), T-0102 (an `impl` joins the class one other file declares: the Rust class names in several files 510 -> 306, 22804 -> 22362 nodes, the ambiguous `T { .. }` 605 -> 403, `references` 1069 -> 1247, 625 `contains` by name, 204 classes with `also` (614 blocks); `calls` identical but for 2 moved to the same function's id without its `_2`; 2 `names` more from its documents; of the 633 joins, 29 inherent `impl`s, 365 trait `impl`s by a bare name, 239 by a path (`proto::` 88, `libsignal_net_chat::` 73, `uuid::` 10, the only other crate's); the inherent `impl`s alone would give 605 -> 584; Swift unchanged, 8 class names in several files, 18 ambiguous references, 0 dangling), T-0103 (an anonymous class is a class: 19 bodies, 4 of them Kotlin, 16 class nodes, 30 methods, 27 method nodes gone from their enclosing class; 1 call site from them, the call sites linked identical, 0 dangling), T-0105 (a gtest test is `Suite.Name`: no gtest test, `graphe.json` identical), T-0104 (Swift's nested functions, operators and subscripts: 24 functions and 15 methods more, 64 of the 3509 Swift call sites linked moved to them, 7 gained, 4 wrong ones lost (`check`), 0 dangling; the other languages' nodes and links identical but the communities), T-0109 (a Kotlin trailing comma before `>` erased: no Kotlin file has one, `graphe.json` identical), T-0110 (a document's name goes to the languages the document names: 1 `names` link gained, `rust/message-backup/README.md` to Rust's `Store`, none lost; `doc/src/net/chat.md`'s `connectAuthenticatedChat` stays ambiguous, its fences Kotlin, Swift and TypeScript), T-0108 (Kotlin's standard types no reference: 19 `references` links from Kotlin to `zkgroup.internal.ByteArray` gone, 23 sites, the 5 left `DonationPermit.kt`'s supertypes, its own; nodes and other links identical, 0 dangling), T-0117 (a host's gtest wrapper is a test: no C++ test, `graphe.json` identical), T-0115 (a constant named like a macro kept, a conditional directive blanked: its 2 C headers' 544 structs unchanged, `graphe.json` identical), T-0116 (the core reaches a function by its label: `graphe.json` identical), T-0118 (the Go reader: `graphe.json` identical), T-0119 (a Go receiver's type: `graphe.json` identical), T-0112 (a Rust macro's arguments parsed again: 6657 of its 7405 invocations; Rust sites `ours?` 9616 -> 10903, `ambiguous` 8293 -> 9377, `common` 12458 -> 14093, `external` 20897 -> 24267; `calls` pairs 14666 -> 15400, none lost; nodes identical, 0 dangling; the build 6.65 -> 6.64 s, medians of five alternated runs), T-0121 (Go's methods: `graphe.json` identical), T-0145 (PHP's names folded, `class readonly`, `case "x":`: nodes and links identical), T-0140 (a Kotlin file's imports: 2 `references` gained, `SvrKey` and `UsernameHash`'s supertype `: SignalByteArray(..)`, an alias of its Java `zkgroup.internal.ByteArray`; none lost, T-0108's 19 `ByteArray(32)` still none; nodes and other links identical, 0 dangling), T-0133 (a known attribute macro with arguments erased, a C++ send on its innermost scope: its 2 C headers' `graphe.json` identical), T-0128 (Go's interfaces: `graphe.json` identical), T-0143 (a statement-like macro call erased: its nodes and links identical), T-0144 (a host's gtest macros in `graphe.toml`: without the key, its nodes and links identical), T-0149 (a Go interface's embedded types: nodes and links identical), T-0147 (a C++ name qualified up to 8 levels: its 2 C headers' nodes and links identical), T-0148 (a bare call prefers its caller's class, then its file: nodes identical, `calls` pairs 2 lost and 390 gained, 0 dangling; sites linked Rust 443 more (`ambiguous` 9377 -> 8911), Java 88, Swift 6, Kotlin 3, all read but Rust's (its 18 to a method read, 17 right, 1 wrong: a closure parameter `context()`; its 32 to a function beside a method of that name read, right; 15 other functions sampled, right); 3 Swift sites moved from a test's `LogToNSLog.log` and `flush` to `LibsignalLogger`'s requirements, right), T-0150 (Go's promoted methods by the selector rule: no Go file, nodes and links identical). The JS reader read it first there: a comment among the names of `import { }` (`node/ts/NativeNice.ts`) made it fail, fixed in T-0032. T-0146 built it again with `scripts/sample_hosts.py`, graphe 0.10.0: 22420 nodes, 43038 links, 0 dangling, T-0130 (124 Swift methods contained by their class too), T-0152 (1 Swift call gained, a closure parameter `check(..)`, wrong), T-0157 (1426 overloads, 104 call pairs between overloads of a group, 610 to an overload, no link lost read as its group), T-0131 (the Rust reader: `kem::KeyPair::generate` to `rust/protocol/src/kem.rs`'s `KeyPair`, `Duration::from_millis` `external` under `use std::time::Duration` and `message-backup`'s own under `use crate::backup::time::Duration`, `Self::new` to its `impl`'s type, read by hand; nodes +13, items of `cfg_*!` blocks; `calls` pairs 17100 -> 20255 (3344 gained, 189 lost, all Rust and by name: `Result.check_exceptions`'s namesake on a JNI result, `u64::from_be_bytes`, `uuid::Uuid::from`, `serde_json::to_string_pretty`); the other languages' links identical; Rust sites `ours` 13970, `external` 24267 -> 30505, `ambiguous` 8911 -> 4306, `ours?` 11369 -> 1898; 0 dangling; the Rust reader 4.5 -> 6.9 s), T-0184 (an `impl` of another crate's type joins no host type: 2 classes, the `uuid::Uuid` `impl`s of `rust/core/src/address.rs` and `rust/net/src/cdsi.rs`, the FFI `struct Uuid` keeping the 10 of `ffi/`, `jni/` and `node/convert.rs` behind a cycle of globs; `calls` identical, 0 dangling; 10 `references` gone, generated protobuf `Message { .. }`s to `ws.rs`'s `impl` for `tungstenite::Message`), T-0141 (the Kotlin reader: 18 declarations; `calls` pairs 20255 -> 20525 (290 gained, 20 lost, 1227 by name now sure, all Kotlin), its 40 `this.toFfiArgType()` each to its receiver's, read by hand; the other languages' links identical; 0 dangling).

## protobuf

- **URL**: https://github.com/protocolbuffers/protobuf
- **Commit**: `e08e1e7efe5b5e0c1a64fa3f9dbfffe400cf5190` (2026-11-18).
- **License**: BSD-3-Clause.
- **Languages**: C/C++ (1363 of its 3795 files: 636 `.h`, 576 `.cc`, 143 `.c`, 6 `.hpp`, 2 `.cpp`), Java (293), C# (224), PHP (158), Rust (128), Python (105), Objective-C (85), Ruby (54), Kotlin (23), Go (4), Swift (3).
- **`graphe.toml`**: none. 11 of its Java files are one generated file, `Proto3GencodeTestProto.java`, as 9 old versions generated it (`compatibility/smoke/v*/`, full and lite): read as they are (BACKLOG.md). Its C/C++ holds two amalgamations of upb (`php/ext/google/protobuf/php-upb.{c,h}`, `ruby/ext/google/protobuf_c/ruby-upb.{c,h}`): read as they are, named generated files since T-0107. Its C# tests are copied in `csharp/compatibility_tests/v3.0.0/` (28 of its 224 `.cs` files): read as they are (BACKLOG.md). Its 158 `.php` files are read, `class readonly` (a keyword since PHP 8.1) parsed `renamed` since T-0145. The Kotlin grammar does not parse 3 of its 23 Kotlin files (a soft keyword used as a name, its "evil names" tests): skipped and named at each build (BACKLOG.md); the 2 with a trailing comma in type parameters are read since T-0109.
- **Measured by**: T-0033 (Java), T-0034 (C/C++: 0 dangling, no file skipped; 765 of its 1363 files have an error node once the macros are erased, read all the same), T-0035 (C#: 0 dangling, no file skipped; 2 of its 224 files have an error node once the `#if` lines are erased, read all the same), T-0036 (Ruby: 0 dangling, every file parses), T-0037 (its 3 Swift files, `objectivec/`: 22 nodes, nothing else changed), T-0038 (its 23 Kotlin files, `java/kotlin*/`: 18 read, 144 nodes, nothing else changed), T-0041 (C#'s properties: 3741 methods, 0 dangling), T-0042 (Java and Kotlin one entry: 0 dangling, its nodes identical, 7 links more; its 5 Kotlin files skipped are named `(java)`), T-0043 (nested classes: 0 dangling, 1267 nodes more, 4 C/C++ sites `ours?` -> `ambiguous`), T-0079 (generated files: 204 named, 11 `.java`, 46 `.cs`, 44 `.h` and `.cc`, 98 `.php`, 5 `.rb`; upb's amalgamations are not; none by `.gitattributes`, which marks no `linguist-generated`), T-0080 (a qualifier naming a host class: `calls` links Java 10066 -> 13069, Rust 344 -> 449, Kotlin 8 -> 12, none lost, 0 dangling; the Java/Kotlin sites linked 16104 -> 20422, the Rust ones 503 -> 616), T-0081 (declarations: 4148 `abstract` nodes, 1334 `overrides`; Java call sites linked 20214 -> 24016, none lost or moved, 0 dangling; `pushLimit` 420 sites), T-0087 (the host listed once, each file parsed once: the build 34.5 -> 30.3 s, medians of three alternated runs; `graphe.json` and the 204 generated files identical), T-0088 (the readers in processes, nine at once: the build 73.3 -> 54.6 s, medians of three alternated runs on a machine at 85% load; `graphe.json` and REPORT.md identical), T-0090 (the leaves folded before Louvain: 76651 nodes -> 33436, `communities()` 12.1 -> 7.6 s, the build 49.4 -> 47.9 s, medians of three alternated runs on a machine at 90% load; the modularity 0.9131 -> 0.9130, 870 -> 855 communities; `graphe.json` identical but the communities), T-0091 (the core's enrichment in less time: `enrich` 5.50 -> 3.07 s in the build, the build 21.4 -> 19.0 s, medians of three alternated runs on a machine at 4 to 23% load; `graphe.json` and REPORT.md identical), T-0093 (on an idle machine, 0 to 6% load, medians of three alternated runs: the build 25.65 -> 15.09 s, the code before T-0088 against T-0096's; the pool alone, forced off then on, 22.40 -> 15.10 s), T-0092 (its C/C++, 26.6 MB, its Java, 14.5 MB, and its C#, 8.1 MB, each read over 8 processes: on an idle machine, 0 to 19% load, the build 15.47 -> 12.93 s, medians of three alternated runs, the code before against this one, 12.78 s with its C/C++ alone split; `graphe.json` identical, its 6 files that do not parse named once each; in a series of their own, 4 workers 12.61 s, 8 12.72 (within the noise), 16 13.15, 24 13.63; the split's threshold measured on its first k C/C++ files, in a host of their own, the split off then on, medians of five: 100 files 1.02 -> 1.50 s, 200 (3.98 MB) 1.98 -> 2.07 s, 400 (9.14 MB) 3.34 -> 2.54 s, 800 6.17 -> 3.91 s), T-0102 (an `impl` joins the class one other file declares: the Rust class names in several files 27 -> 21, 11 nodes fewer, 36 `contains` by name, the ambiguous `T { .. }` 38 -> 26, `references` 68 -> 78; `calls` and Swift unchanged, its 3 Swift classes in one file each, 0 of its 388 references ambiguous, 0 dangling), T-0103 (an anonymous class is a class: 262 bodies, 1 of them Kotlin, 139 class nodes, 186 methods (326 declarations), 174 method nodes gone from their enclosing class, 151 call sites from them and 109 to them; the call sites linked 23263 -> 23271, none lost, 7 `markDirty`; `overrides` 1334 -> 1336, 15 gained, 12 lost; 0 dangling), T-0105 (a gtest test is `Suite.Name`: 4876 tests by grep, 4735 functions and 7 methods, 134 in error nodes; the 259 functions and 2 methods `TEST*` gone, the `calls` links from tests 1648 -> 6972, none lost, 0 dangling; 92 `TEST*(..)` sites `ambiguous` -> `external`; libsignal's and Grid Zero's `graphe.json` identical), T-0104 (Swift's nested functions, operators and subscripts: its 3 Swift files hold none, `graphe.json` identical), T-0109 (a Kotlin trailing comma before `>` erased: `ExtendableMessageExtensions.kt` and its lite twin read, 2 files and 6 methods more, 6 `contains` links, their 6 call sites ambiguous; 3 Kotlin files still skipped and named, the Java links identical, 0 dangling), T-0110 (a document's name goes to the languages the document names: 2 `names` links gained, upb's `design.md` to Python's `DescriptorPool.AddSerializedFile`, `protobuf_test.md` to the conformance suite's `TestCase`, none lost; the 25 its C/C++ and C# made ambiguous stay so, their documents naming no language, C++ bearing the name twice, or more than two (`field_presence.md`, 8)), T-0107 (upb's amalgamations named generated: 204 -> 208 generated files, `php-upb.h` and `ruby-upb.h` 12643 ambiguous calls on their names each, `ruby-upb.c` 10441, `php-upb.c` 10276, all 4 in `check`'s `exclude` line; `graphe.json` identical, libsignal's and gitea's too), T-0108 (Kotlin's standard types no reference: nodes and links identical, the Java links among them), T-0117 (a host's gtest wrapper is a test: 74 `PB_TEST` and `PB_TEST_F` by grep, 71 functions `Suite.Name`; the 10 functions `PB_TEST*` gone, their 123 call sites owned by the tests, no target lost, the other nodes and links identical, `unattributed` too, 0 dangling; 2 in a `#define`'s body, 1 read as an `#undef`'s argument; any macro of two bare names with a body would take 51 definitions that are no test), T-0115 (a constant named like a macro kept, a conditional directive blanked: the files with an error node 765 -> 334, classes 2608 -> 2623, functions and methods 30761 -> 31133, 66 misread nodes gone, 453 new; `calls` links 48356 -> 48527, 24 targets made ambiguous by a definition now read, 2 false calls gone, 0 dangling; gtest tests read 4742 -> 4844 of 4876, `PB_TEST*` 71 -> 72 of 74; the build 15 s before and after), T-0116 (the core reaches a function by its label: the 5 test names of `unattributed` the Python calls to the generated `TestAny`... drew gone, 50 sites, and 1 `names` link, `protobuf_test.md` to `FieldWithArenaTest.NoArena`; nothing else changed), T-0118 (the Go reader: its 4 Go files' 6 `calls` links sure, their 80 `external` sites unchanged, nothing else changed), T-0119 (a Go receiver's type: its 4 Go files' graph identical), T-0112 (a Rust macro's arguments parsed again: its Rust's `calls` pairs 449 -> 489, none lost (in googletest's `assert_that!`, `expect_that!`, `expect_true!`)), T-0121 (Go's methods: `graphe.json` identical), T-0145 (PHP: `readonly.php` read, 3 nodes and 3 links more, `readonly` `references` `Message`, its 2 sends `ambiguous` as the other generated classes' (PHP `ambiguous` 1343 -> 1345); the names folded moved no site; nothing else changed, 0 dangling), T-0140 (a Kotlin file's imports: 2 false `references` lost, `UnmodifiableCollection : Collection<E>` to its Java `FieldType.Collection`, `UnmodifiableMapEntry : Map.Entry<K, V>` to `SmallSortedMap.Entry`; none gained; nodes and other links identical, 0 dangling), T-0133 (`PROTOBUF_ALIGNAS(8)` erased with its arguments: `Arena` a class, its 22 methods and 6 nested classes, 23 functions before, the files with an error node 334 -> 331; a C++ send on its innermost scope: C/C++ `calls` pairs 25855 -> 27352, 1497 gained, none lost, 2299 sites (`Arena.Create` 356), 25 sampled at random and 6 of the 22 targets whose class name the host declares several times (645 sites) read by hand, all right, the 85 sites across top folders (`conformance` to `src`'s `TextFormat`) too; `ours?` 36547 -> 38849, `ambiguous` 80030 -> 77737, `common` 11335 -> 11326; 0 dangling; the build 14 s), T-0128 (Go's interfaces: `graphe.json` identical), T-0143 (a statement-like macro call the grammar does not read alone erased: its 32 gtest tests in an error node read, 4876 of 4876, and 18 definitions of `generated_message_reflection.cc` a false function `HANDLE_TYPE` held; nodes 81822 -> 81874, none moved; the files with an error node 331 -> 318; C/C++ `calls` pairs 69 gained, all right, and 1 `references` false by name as 103 before (a fixture's `testing::Test` to conformance's `Test`), 73 lost, each read by hand: 18 moved to the definitions now read, 42 false (7 of them a definition's name read as a call), 2 in a `#define`'s body, 11 true now `ambiguous` between their class's or file's function and a namesake now read (BACKLOG.md); `ours?` 38849 -> 38808, `ambiguous` 77737 -> 77812; the build 14 s), T-0144 (a host's gtest macros in `graphe.toml`: without the key, nodes and links identical; with its seven, `TEST`, `TEST_F`, `TEST_P`, `TYPED_TEST`, `TYPED_TEST_P`, `PB_TEST`, `PB_TEST_F`, identical too; with gtest's five alone, its 72 `PB_TEST*` tests are 10 functions `PB_TEST*` again, one per file, 149 links lost and 68 gained, T-0117's undone), T-0149 (a Go interface's embedded types: its 4 Go files embed none, nodes and links identical), T-0147 (a C++ name qualified up to 8 levels, 7 for a type, a leading `::` one of them, three and two until then: nodes identical; C/C++ `calls` pairs 27348 -> 29913, 2565 gained, none lost, 2932 sites (`TSanWrite` 1079, `TSanRead` 331, `PrefetchToLocalCache` 144, `MessageLite.internal_visibility` 112), 12 of the smaller targets and 25 sites sampled at random read by hand, all right; 15 `references` gained, a base class or `new` qualified three levels deep or more (`public google::protobuf::compiler::CodeGenerator` 5), all right; `ours?` 38808 -> 41742, `ambiguous` 77812 -> 77994, `external` 81488 -> 81492; 0 dangling; the C/C++ reader 3% longer in one process (8.0 -> 8.3 s, medians of three alternated runs), the build 15 s), T-0148 (a bare call prefers its caller's class, then its file: nodes identical, `calls` pairs 201 lost and 26975 gained, 0 dangling; sites linked C/C++ 18166 more (`ours?` 38808 -> 58147, `ambiguous` 77812 -> 58473; T-0143's 11 linked, 37 sampled, right), Java 15641 (`ours?` 24217 -> 40226; 18 sampled, right), C# 433 (10 sampled), Ruby 32 (8 sampled), Rust 9 (read, right), Kotlin 2; the 725 sites linked to the caller's class in another file of several declaring it read by their files, 704 a C++ class's `.h` and `.cc`, the 21 others its own class; a first version preferring the whole file sent about 290 sites to another class's method of the file (275 `CommandLineInterfaceTest` calls to `EncodeDecodeTest.ExpectNoErrors`), none since; 214 Java sites moved from a declaration to the caller's class's override or its outer class's, right; 6 Java sites lost, each to an overload of the caller's own class, one node with it, 1 of them true (`writeByteArrayNoTag`'s abstract overload); PHP, Python, Go and Swift unchanged), T-0150 (Go's promoted methods by the selector rule: its 4 Go files' links and sites identical). T-0146 built it again with `scripts/sample_hosts.py`, graphe 0.10.0: 81874 nodes, 167348 links, 0 dangling, T-0130 (3190 C/C++ methods contained by their class too), T-0137 (78 Ruby bare calls), T-0151 (30 Ruby methods a macro defines), T-0157 (11036 overloads, 1715 call pairs between overloads of a group, 4005 to an overload, no link lost read as its group), T-0131 (the Rust reader: nodes identical; `calls` pairs 97607 -> 97833 (239 gained, 13 lost, all Rust); the other languages' links identical; Rust sites `ours` 621, `ours?` 731 -> 431, `ambiguous` 631 -> 469; 0 dangling), T-0184 (an `impl` of another crate's type joins no host type: `graphe.json` identical), T-0141 (the Kotlin reader: nodes identical; `calls` pairs 97833 -> 97872, all Kotlin; 0 dangling).

## By language and size (T-0146)

The four hosts above are large, and several languages are only a minority of them, mostly generated code. The hosts below measure each language where it is a major one, at about 50 files, 500, and as many as a public repository of that language reasonably holds (about 5000 in C#, Ruby, Java and C++, 2000 in Swift, Kotlin and Rust). Each is under a permissive license (MIT, Apache-2.0, BSD): it is cloned and measured, nothing of it is copied into this repository; a fixture taken from one would keep its license's notice.

| Language | About 50 files | About 500 | The largest |
|---|---|---|---|
| C# | Scrutor (45 `.cs`) | Newtonsoft.Json (951) | efcore (5957) |
| Ruby | httparty (87 `.rb`) | faker (567) | rails (3504) |
| Swift | SnapKit (43 `.swift`) | swift-nio (558) | swift-package-manager (1915) |
| Kotlin | moshi (99 `.kt`, 57 `.java`) | okio (327) | ktor (2653) |
| Rust | anyhow (37 `.rs`) | tokio (816) | bevy (2054) |
| Java | javapoet (39 `.java`, archived) | gson (271) | guava (3254) |
| C++ | fmt (75 C/C++) | abseil-cpp (885) | duckdb (5138) |

flatbuffers holds documents that cite the code of several languages (T-0134), and its own code in eleven, some of it generated.

## Scrutor

- **URL**: https://github.com/khellang/Scrutor
- **Commit**: `7f315dab5b0f7134a6be58941db1da8c904507e2` (2025-11-24).
- **License**: MIT.
- **Languages**: C# (45 of its 59 files).
- **`graphe.toml`**: none.
- **Measured by**: T-0146 (its first build, graphe 0.10.0: 516 nodes, 943 links, 0 dangling, 0.7 s), T-0157 (139 overloads, 51 call pairs between overloads of a group, 36 to an overload, no link lost read as its group).

## Newtonsoft.Json

- **URL**: https://github.com/JamesNK/Newtonsoft.Json
- **Commit**: `52fa3aef1f2cadcd3a3f874251eddc98d3efbbaa` (2026-09-21).
- **License**: MIT.
- **Languages**: C# (951 of its 1176 files).
- **`graphe.toml`**: none.
- **Measured by**: T-0146 (its first build, graphe 0.10.0: 11849 nodes, 19896 links, 0 dangling, 2.6 s), T-0157 (1322 overloads, 297 call pairs between overloads of a group, 547 to an overload, no link lost read as its group).

## efcore

- **URL**: https://github.com/dotnet/efcore
- **Commit**: `bb535eca91bfb17f631c58c882cd71f719095ec7` (2026-12-08).
- **License**: MIT.
- **Languages**: C# (5957 of its 6468 files), JavaScript (8), Python (1).
- **`graphe.toml`**: none.
- **Measured by**: T-0146 (its first build, graphe 0.10.0: 112032 nodes, 183389 links, 0 dangling, 26.4 s), T-0157 (10281 overloads, 2198 call pairs between overloads of a group, 1769 to an overload, no link lost read as its group).

## httparty

- **URL**: https://github.com/jnunemaker/httparty
- **Commit**: `189fb30ff96745514e497397739e095fbd253b42` (2026-12-07).
- **License**: MIT.
- **Languages**: Ruby (87 of its 133 files).
- **`graphe.toml`**: none.
- **Measured by**: T-0146 (its first build, graphe 0.10.0: 557 nodes, 861 links, 0 dangling, 0.8 s), T-0137 (131 bare calls), T-0151 (50 methods a macro defines), T-0152 (95 rspec `let`s and `subject`s, 131 `calls` gained, 14 lost), T-0157 (9 overloads, 1 call pairs between overloads of a group, 0 to an overload, no link lost read as its group).

## faker

- **URL**: https://github.com/faker-ruby/faker
- **Commit**: `702f22db58735e5607084b25fa3a45661014f6c7` (2026-11-27).
- **License**: MIT.
- **Languages**: Ruby (567 of its 1149 files).
- **`graphe.toml`**: none.
- **Measured by**: T-0146 (its first build, graphe 0.10.0: 5668 nodes, 8581 links, 0 dangling, 1.7 s), T-0137 (187 bare calls), T-0151 (7), T-0157 (7 overloads, 2 call pairs between overloads of a group, 0 to an overload, no link lost read as its group).

## rails

- **URL**: https://github.com/rails/rails
- **Commit**: `5a40ffd10342d1f01682c46600594f42f0ca81bb` (2026-12-08).
- **License**: MIT.
- **Languages**: Ruby (3504 of its 5042 files), JavaScript (61).
- **`graphe.toml`**: none.
- **Measured by**: T-0146 (its first build, graphe 0.10.0: 56851 nodes, 98164 links, 0 dangling, 12.6 s), T-0137 (6614 bare calls, 28 read with protobuf's, 22 right), T-0151 (2733 methods a macro defines, 36 links read), T-0157 (1081 overloads, 22 call pairs between overloads of a group, 26 to an overload, no link lost read as its group).

## SnapKit

- **URL**: https://github.com/SnapKit/SnapKit
- **Commit**: `250529bec615066185ff328984855101820fcbee` (2026-07-13).
- **License**: MIT.
- **Languages**: Swift (43 of its 61 files).
- **`graphe.toml`**: none.
- **Measured by**: T-0146 (its first build, graphe 0.10.0: 377 nodes, 543 links, 0 dangling, 2.1 s), T-0130 (5 methods contained by their class too), T-0157 (22 overloads, 0 call pairs between overloads of a group, 0 to an overload, no link lost read as its group).

## swift-nio

- **URL**: https://github.com/apple/swift-nio
- **Commit**: `ed4deeed37f801061a6a7089115533ab51952f90` (2026-12-08).
- **License**: Apache-2.0.
- **Languages**: Swift (558 of its 812 files), C/C++ (37: 16 `.h`, 21 `.c`), Python (1), Ruby (1).
- **`graphe.toml`**: none.
- **Measured by**: T-0146 (its first build, graphe 0.10.0: 11487 nodes, 22459 links, 0 dangling, 6.9 s), T-0130 (457), T-0152 (2 false calls to a nested function lost), T-0157 (1621 overloads, 68 call pairs between overloads of a group, 280 to an overload, no link lost read as its group).

## swift-package-manager

- **URL**: https://github.com/swiftlang/swift-package-manager
- **Commit**: `68e1c871f1ead7e3ed149e1f38d2de43fcc7192d` (2026-12-08).
- **License**: Apache-2.0.
- **Languages**: Swift (1915 of its 2716 files), C/C++ (147: 81 `.h`, 3 `.cc`, 9 `.cpp`, 54 `.c`), Python (1).
- **`graphe.toml`**: none.
- **Measured by**: T-0146 (its first build, graphe 0.10.0: 16913 nodes, 37015 links, 0 dangling, 9.4 s), T-0130 (629), T-0152 (3 false calls to a nested function lost, 6 gained), T-0157 (1693 overloads, 132 call pairs between overloads of a group, 499 to an overload, no link lost read as its group).

## moshi

- **URL**: https://github.com/square/moshi
- **Commit**: `aa414fc545d0f3ba1423c3a413d992c91db8457c` (2026-12-04).
- **License**: Apache-2.0.
- **Languages**: Kotlin (99 of its 184 files), Java (57).
- **`graphe.toml`**: none.
- **Measured by**: T-0146 (its first build, graphe 0.10.0: 2252 nodes, 4140 links, 0 dangling, 1.3 s; 2 of its 99 Kotlin files do not parse, skipped (BACKLOG.md)), T-0157 (205 overloads, 34 call pairs between overloads of a group, 104 to an overload, no link lost read as its group), T-0141 (the Kotlin reader: 24 declarations; `calls` pairs 2127 -> 2932 (907 gained, 102 lost), its Java's calls to the new declarations among them; 0 dangling).

## okio

- **URL**: https://github.com/square/okio
- **Commit**: `f0e3f479f83531332de076ed39bc001a5618d538` (2026-11-05).
- **License**: Apache-2.0.
- **Languages**: Kotlin (327 of its 439 files), Java (28), C/C++ (2: 2 `.h`).
- **`graphe.toml`**: none.
- **Measured by**: T-0146 (its first build, graphe 0.10.0: 3908 nodes, 6554 links, 0 dangling, 2.2 s; 5 of its 327 Kotlin files do not parse, skipped (BACKLOG.md)), T-0157 (354 overloads, 65 call pairs between overloads of a group, 120 to an overload, no link lost read as its group), T-0141 (the Kotlin reader: 682 declarations; `calls` pairs 2677 -> 7557 (5647 gained, 767 lost, mostly `toLong` and `check`, the standard library's); 0 dangling; its build 3 -> 7 s).

## ktor

- **URL**: https://github.com/ktorio/ktor
- **Commit**: `aad0973fe3dc663e259bfa632233f7d2e8f98419` (2026-12-08).
- **License**: Apache-2.0.
- **Languages**: Kotlin (2653 of its 3204 files), C/C++ (12: 12 `.h`), Rust (8), JavaScript (3), Python (1), Java (1).
- **`graphe.toml`**: none.
- **Measured by**: T-0146 (its first build, graphe 0.10.0: 19537 nodes, 39627 links, 0 dangling, 6.0 s; 84 of its 2653 Kotlin files do not parse, skipped: context parameters, `$$"""` strings (BACKLOG.md)), T-0157 (1311 overloads, 317 call pairs between overloads of a group, 616 to an overload, no link lost read as its group), T-0131 (the Rust reader, its few Rust files: `calls` pairs 16905 -> 16906 (5 gained, 4 lost); the other languages' links identical; 0 dangling), T-0184 (an `impl` of another crate's type joins no host type: `graphe.json` identical), T-0185 (joins the accuracy benchmark, `tests/accuracy/ktor.jsonl`: 96 sites, 52 in the host (3 at no node), 42 outside, 2 dynamic; the generic reader's precision 86% (30/35), recall 58% (30/52), all `INFERRED`, a class called scored by its `references` link (8 sites reached, 2 false; without it 88% (22/25) and 42% (22/52)); of the 22 in-host sites not reached (20 with no link, 2 linked wrong), 12 need the receiver's type (an extension's or a lambda's receiver included, one method found on a base interface), 3 an import or a package, 2 a file that does not parse, none an override's dispatch, 5 other (3 a capitalised call read as its class, the 2 linked wrong among them; 2 a bodiless `expect` declaration, no node); 3 more false, labelled `outside`: 2 the receiver's type, 1 an import; the call expressions of its 84 unparsed files, and 957 generic calls the grammar reads as comparisons, are not drawn), T-0141 (the Kotlin reader: 971 nodes, `expect` functions and declarations; the benchmark's precision 100% (48/48), recall 92% (48/52); `calls` pairs 16906 -> 36695 (22460 gained, 2671 lost, 13240 by name now sure); 0 dangling; its build 9 -> 18.5 s).

## anyhow

- **URL**: https://github.com/dtolnay/anyhow
- **Commit**: `d31ea48146d747359f550c4df79914b9c75aeefe` (2026-12-06).
- **License**: MIT or Apache-2.0.
- **Languages**: Rust (37 of its 54 files).
- **`graphe.toml`**: none.
- **Measured by**: T-0146 (its first build, graphe 0.10.0: 346 nodes, 570 links, 0 dangling, 0.6 s), T-0157 (32 overloads, 1 call pairs between overloads of a group, 0 to an overload, no link lost read as its group), T-0131 (the Rust reader: nodes identical; `calls` pairs 229 -> 268 (90 gained, 51 lost, by name); Rust sites `ours` 370, `ours?` 446 -> 63; 0 dangling), T-0184 (an `impl` of another crate's type joins no host type: `graphe.json` identical).

## tokio

- **URL**: https://github.com/tokio-rs/tokio
- **Commit**: `feddb7f71e17f7506df1119f9be10f8fdff78ca6` (2026-12-07).
- **License**: MIT.
- **Languages**: Rust (816 of its 892 files).
- **`graphe.toml`**: none.
- **Measured by**: T-0146 (its first build, graphe 0.10.0: 9652 nodes, 16259 links, 0 dangling, 2.4 s), T-0157 (305 overloads, 6 call pairs between overloads of a group, 2 to an overload, no link lost read as its group), T-0183 (joins the accuracy benchmark, `tests/accuracy/tokio.jsonl`: 96 sites, 57 in the host, 38 outside, 1 dynamic; the generic reader's precision 87% (20/23), recall 35% (20/57), all `INFERRED`; of the 37 missed, 17 need the receiver's type, 9 a definition inside a `cfg_*!` macro, 7 a path or a `use`, 4 a trait's dispatch; about 13000 calls inside macros (a lowercase name then `(` in their tokens, `macro_rules!` and the definitions and patterns of the `cfg_*!` blocks left out), beside 37513 call expressions, are not drawn), T-0131 (the Rust reader: `accuracy.py` precision 87% -> 100% (53/53), recall 35% -> 93% (53/57), the 4 missed a deque's element, a generic bound, a `cfg` alias and a test's channel, no site master linked right lost; nodes 9957 -> 10513 (+558, the items of `cfg_*!` blocks; -2, tokio-util `impl`s joined to the `UnixListener` and `TcpListener` now read in them, T-0102); `calls` pairs 6812 -> 15678 (9775 gained, 909 lost, all Rust and by name; `Cell::new`, `Box::pin`, `MaybeUninit::uninit` and loom's `AtomicWaker::new` sampled); Rust sites `ours` 19096, `external` 13099 -> 18210, `ambiguous` 12968 -> 4236, `ours?` 8693 -> 1353; 0 dangling; the Rust reader 3.2 -> 5.5 s), T-0184 (an `impl` of another crate's type joins no host type: 5 classes, std's `io::Error` (3 files, joined to `time/error.rs`'s), `net::SocketAddr` (to the unix one) and `collections::LinkedList` (to `util::LinkedList`); `calls` identical, 0 dangling).

## bevy

- **URL**: https://github.com/bevyengine/bevy
- **Commit**: `4ca090fd21b1e14a9390fba821c22e682d157b50` (2026-12-08).
- **License**: MIT or Apache-2.0.
- **Languages**: Rust (2054 of its 3286 files), Kotlin (4), JavaScript (2), TypeScript (2).
- **`graphe.toml`**: none.
- **Measured by**: T-0146 (its first build, graphe 0.10.0: 37444 nodes, 68890 links, 0 dangling, 8.7 s), T-0157 (1761 overloads, 47 call pairs between overloads of a group, 56 to an overload, no link lost read as its group), T-0131 (the Rust reader: nodes +30, items of `cfg_*!` blocks; `calls` pairs 28691 -> 56088 (28210 gained, 813 lost, all Rust and by name: `f32::abs`, `std::sync::Mutex::new`, serde's `as_f64` sampled); Rust sites `ours` 75498, `ambiguous` 55824 -> 28037, `ours?` 41365 -> 9826, `external` 34212 -> 50406; 0 dangling; the Rust reader 12 -> 25 s), T-0184 (an `impl` of another crate's type joins no host type: 16 classes, `glam::Vec3` (4 files, joined to a bench's), 9 of `taffy::style` (to bevy_ui's), `syn::Path`, `core::ops::Range`, wgpu's `BindingType`; `calls` identical, 0 dangling; 2 `references` gone, to them).

## javapoet

- **URL**: https://github.com/square/javapoet
- **Commit**: `b9017a9503b76e11b4ad4c1a9f050e2d29112cb0` (2024-10-10).
- **License**: Apache-2.0.
- **Languages**: Java (39 of its 50 files). Archived since 2024: it will not move.
- **`graphe.toml`**: none.
- **Measured by**: T-0146 (its first build, graphe 0.10.0: 878 nodes, 2523 links, 0 dangling, 0.8 s), T-0157 (197 overloads, 81 call pairs between overloads of a group, 69 to an overload, no link lost read as its group).

## gson

- **URL**: https://github.com/google/gson
- **Commit**: `b222bd63834fe33649c621ecf25b8b1d1f9b0640` (2026-12-08).
- **License**: Apache-2.0.
- **Languages**: Java (271 of its 320 files).
- **`graphe.toml`**: none.
- **Measured by**: T-0146 (its first build, graphe 0.10.0: 4514 nodes, 9062 links, 0 dangling, 1.7 s), T-0157 (475 overloads, 49 call pairs between overloads of a group, 92 to an overload, no link lost read as its group).

## guava

- **URL**: https://github.com/google/guava
- **Commit**: `3612f1796840bd23afcebb12844d83cf13179446` (2026-12-07).
- **License**: Apache-2.0.
- **Languages**: Java (3254 of its 3339 files), JavaScript (2), Kotlin (2).
- **`graphe.toml`**: none.
- **Measured by**: T-0146 (its first build, graphe 0.10.0: 65161 nodes, 81526 links, 0 dangling, 11.9 s; 13 of its 3254 Java files do not parse, skipped: an annotated varargs, `Object @Nullable ...`, read since T-0195), T-0157 (8623 overloads, 1069 call pairs between overloads of a group, 1689 to an overload, no link lost read as its group), T-0182 (`communities()` 4.8 -> 1.8 s with the same communities; the build 22.2 -> 19.2 s, 15.5 s before T-0180, alternated runs on an idle machine).

## fmt

- **URL**: https://github.com/fmtlib/fmt
- **Commit**: `5d9b06707e213d1000b3bca8c94e49572b33e00a` (2026-12-07).
- **License**: MIT.
- **Languages**: C/C++ (75 of its 148 files: 26 `.h`, 48 `.cc`, 1 `.c`), Python (5), JavaScript (1).
- **`graphe.toml`**: none.
- **Measured by**: T-0146 (its first build, graphe 0.10.0: 4873 nodes, 9093 links, 0 dangling, 2.6 s), T-0130 (61), T-0157 (1439 overloads, 172 call pairs between overloads of a group, 196 to an overload, no link lost read as its group).

## abseil-cpp

- **URL**: https://github.com/abseil/abseil-cpp
- **Commit**: `4ea0d22c0d59e1fb069c8beec98c618fd3b03d89` (2026-12-08).
- **License**: Apache-2.0.
- **Languages**: C/C++ (885 of its 1619 files: 389 `.h`, 495 `.cc`, 1 `.c`), Python (6).
- **`graphe.toml`**: none.
- **Measured by**: T-0146 (its first build, graphe 0.10.0: 15944 nodes, 33013 links, 0 dangling, 4.6 s), T-0130 (522), T-0157 (3449 overloads, 196 call pairs between overloads of a group, 787 to an overload, no link lost read as its group).

## duckdb

- **URL**: https://github.com/duckdb/duckdb
- **Commit**: `f8ed17cc43728561976506e51d2f871f58ed1190` (2026-12-08).
- **License**: MIT.
- **Languages**: C/C++ (5138 of its 19288 files: 457 `.h`, 27 `.cc`, 2639 `.cpp`, 1947 `.hpp`, 68 `.c`), Python (221), Swift (47).
- **`graphe.toml`**: none.
- **Measured by**: T-0146 (its first build, graphe 0.10.0: 78239 nodes, 176159 links, 0 dangling, 23.9 s), T-0130 (19247, half its methods), T-0157 (10932 overloads, 1292 call pairs between overloads of a group, 6269 to an overload, no link lost read as its group).

## flatbuffers

- **URL**: https://github.com/google/flatbuffers
- **Commit**: `5eb190f00005b8dd1aa4f7ab2db9f01a39e3c76d` (2026-11-06).
- **License**: Apache-2.0.
- **Languages**: C/C++ (216 of its 1947 files: 125 `.h`, 22 `.cc`, 67 `.cpp`, 2 `.hpp`), TypeScript (198), Rust (169), Python (129), Java (124), Swift (108), JavaScript (91), C# (79), Kotlin (75), Go (54), PHP (44).
- **`graphe.toml`**: none.
- **Measured by**: T-0146 (its first build, graphe 0.10.0: 28059 nodes, 60436 links, 0 dangling, 7.6 s), T-0130 (161), T-0132 (407 generated files named, its graph identical), T-0157 (3655 overloads, 580 call pairs between overloads of a group, 3346 to an overload, no link lost read as its group), T-0131 (the Rust reader: nodes +15, items of `cfg_*!` blocks; `calls` pairs 32307 -> 35194 (2916 gained, 29 lost, all Rust); the other languages' links identical; Rust sites `ours` 6303, `ours?` 3438 -> 632; 0 dangling), T-0184 (an `impl` of another crate's type joins no host type: `graphe.json` identical), T-0141 (the Kotlin reader: 68 declarations; `calls` pairs 35194 -> 35965 (1029 gained, 258 lost, mostly the standard library's `toByte` and `toInt`); the other languages' links identical; 0 dangling).

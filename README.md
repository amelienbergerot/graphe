# graphe

The code graph of a host project: what calls what, what cites what. `graphe --help` lists the commands.

## Why

An agent that navigates code (or a person) finds its way with grep, then reads files to sort out what grep matched. Grep matches text: `.step(` finds the `step` of every class, plus comments and strings. Graphe reads the code once, links each call to its definition, and answers a question about a function in a few hundred bytes: what it calls, what calls it, and the tickets that cite it. One query costs 2 to 12 times fewer tokens than grep plus reading ([Tested on](#tested-on)), and it is more exact.

It also links code to its documents. A Markdown ticket that names a function between backticks cites it, so `explain` says which tickets motivated some code; a host whose tickets are its GitHub issues says so in `graphe.toml` (`[tickets]`), and the issues are its tickets. A text shown on screen (the `displayed_text` pattern of `graphe.toml`) leads back to the function that displays it. A key both ends share, such as a route the front requests and the back answers, links them (a *keyed link*, `[keys]` of `graphe.toml`), where no name in the code does.

It says where it stops. A link guessed from the name alone is marked `[by name]` or `?`. When some calls cannot be attributed (a receiver of unknown type, a name several classes bear), the answer says so, and why: "+ N calls named `f` the graph could not attribute:", then a count per cause (several definitions, with the candidates; a common name; a receiver of unknown type; a definition outside the host).

```
$ graphe explain assemble
assemble()  [function]  src/graphe/cli.py:223-254

what it calls:
  calls (5)
    src/graphe/cli.py: _declared_extensions:153, _extension:157, _insert:174, _take_over:207, _sorted:263
  cites (2)
    T-0007, T-0008

what calls it:
  calls (2)
    src/graphe/cli.py: build:408, check:848
  names (3) [by name]
    T-0012, T-0025, T-0034
```

## What it reads

| How | What |
|---|---|
| Through imports and types (sure links) | Python, JavaScript, TypeScript, JSX and TSX (`.jsx`, `.tsx`), Svelte and Vue (script and template), GDScript (Godot), Go (its packages; a send on a variable by name), Java (its imports, inheritance and receivers' types), Rust (its modules, `use`s and types), Kotlin (its scopes, extensions and types) |
| By name (the generic reader, `[by name]` links) | C, C++, C#, Ruby, Swift, PHP |
| Documents | Markdown: tickets and documents, and what they cite; GitHub issues as tickets, with `[tickets]` |
| Frameworks | None specifically: a front-to-back link (a route the front requests and the back answers) through `[keys]` of `graphe.toml` |

Each language in detail, with its suffixes: [docs/readers.md](docs/readers.md).

## Install

The same commands on Windows, macOS and Linux, with [uv](https://docs.astral.sh/uv/) (it fetches the Python graphe needs, 3.12 or later):

```
uv tool install graphe-code
```

The command is `graphe`. If `graphe-cli` (a CLI for the Graphe API) already installed a `graphe` command, uv refuses to replace it without `--force`.

The Claude Code skill, which teaches the command to the agent in every project, is a plugin; this repository is its marketplace:

```
claude plugin install graphe --marketplace amelienbergerot/graphe
```

The plugin also installs a hook: before the agent's Grep, or a `grep`/`rg` it runs through Bash or PowerShell, `graphe hook` checks whether the pattern is a name the graph knows, and if so lets the search run and adds the answer to the agent's context: each node the name designates, its file:line and its callers summed by area (when it has none, the calls of its name the graph could not attribute: an absence is an unknown), for each name of an alternation (`a\|b`, `-e a -e b`) and of every grep of a command, five lines at most, none for a `grep -v`. Before the agent's first edit of a file, it adds what the edit changes: the functions or classes whose body holds the replaced text, their callers by area, and how many tests reach them. Each name and each file is answered once a session. At a session's start (and after `/clear` or a compaction), it adds one line saying the repository has a code graph, its size and age, the commands to reach for, and its largest areas. The answers come from `graphe/hook.json`, which the build writes beside the graph. The hook never blocks a tool, never rebuilds the graph, and says nothing in a repository without one. It needs `graphe` on the PATH, at a version that has `graphe hook` (0.2.0 or later); an older one, or none, leaves it silent. To turn it off, `claude plugin disable graphe` (the skill goes with it) or `"disableAllHooks": true` in your settings (every hook): Claude Code has no switch for one plugin hook.

Without an allow rule, each `graphe` query asks for approval (and a headless `claude -p` falls back to grep): add `Bash(graphe *)` and `PowerShell(graphe *)` to `permissions.allow` in `~/.claude/settings.json`.

The same skill, one text, reaches four other agents through this repository. Each is **untested: reports welcome in the [issues](https://github.com/amelienbergerot/graphe/issues)**. The hook stays Claude Code's.

- Codex: `codex plugin marketplace add amelienbergerot/graphe`, then install `graphe` from that marketplace (`.agents/plugins/marketplace.json`, the plugin's `plugin.json` at the root, the Agent Plugins format).
- GitHub Copilot CLI: `copilot plugin install amelienbergerot/graphe` (the same `plugin.json`).
- Cursor: clone this repository into `~/.cursor/plugins/local/graphe` and reload the window (the same `plugin.json`); or copy the [`skills/graphe/`](skills/graphe) folder into `~/.cursor/skills/`.
- Gemini CLI: `gemini extensions install https://github.com/amelienbergerot/graphe` (`gemini-extension.json`). Google replaced Gemini CLI with Antigravity CLI on 2026-06-18.

Cursor and Gemini CLI read a plugin's `hooks/hooks.json` too, under their own event names (`preToolUse`, `BeforeTool`), not Claude Code's `PreToolUse`; Codex reads it only for a plugin installed by hand in its desktop app. If one ever runs `graphe hook`, it ends with exit 0 and never blocks the tool.

Any other agent: copy the [`skills/graphe/`](skills/graphe) folder where that agent reads its skills (the Agent Skills format; `~/.agents/skills/` for several of them).

## First graph

From inside a git repository (graphe reads the files git tracks):

```
cd my-project
graphe install           # the git hooks that rebuild the graph after a commit, merge or checkout; graphe/ git-ignored;
                         # and two lines in CLAUDE.local.md that have Claude Code query it (--remove undoes both)
graphe trust             # only if its graphe.toml declares local extensions, once you have read them
graphe explain main      # any function of the project: the first query builds the graph
graphe explain .         # the project's areas, their size and the links between them; FOLDER/ within one
graphe affected master   # what the working tree changes since it left master, by area: the nodes touched, their
                         # callers, the tests that reach them; the line to run them; --all each node's callers
graphe diff master       # the dependencies between areas that appear or disappear since the working tree left master;
                         # graphe diff v1.0 v2.0 between two revisions; --all every link behind them
graphe view --affected   # the page: the areas as boxes, a click opens one down to its nodes; the change's lit
```

No configuration is needed. A `graphe.toml` at the repository's root is optional; every key in it is too:

```toml
exclude = ["vendor", "**/fixtures"]       # folders graphe does not read
displayed_text = '\btr\("([^"]*)"'    # the call that shows a text on screen, the text in its group

[keys]                                    # a link from the code that names a key to the code that answers it
names = 'api\("([^"]+)"'                 # the front's api("zones")
answers = '"/api/([^"]+)"'                # the back's "/api/zones"

[tickets]                                 # the tickets are the GitHub issues whose title starts with T-NNNN
github = true                             # of the one github.com repository the remotes name; or "owner/repo"

[tests]                                   # how affected knows a test; each pattern replaces its default
files = '(^|/)tests/'                     # its file's path
names = '^test'                           # its name

[c]                                       # the C/C++ reader
test_macros = ["TEST", "TEST_F", "MY_CASE"]  # the macros a gtest test `Suite.Name` is written with, in place of the
                                          # default: `TEST`, `TEST_F`, `TEST_P` after upper-case words (`PB_TEST_F`)
```

With `[tickets]`, a build fetches the issues and their comments (not the pull requests) from GitHub's API, at most every 10 minutes and only what changed, into `graphe/issues.json`; a token is used if one is there (`GH_TOKEN`, `GITHUB_TOKEN`, `gh auth token`), a public repository needs none. Offline, the build uses that cache, or goes without the issues, and says so in one line ([ADR 0006](docs/adr/0006-tickets-from-github-issues.md)).

Every key, and the local extensions: [docs/contribution.md](docs/contribution.md).

On Windows, Defender's real-time scan reads each file graphe writes to `graphe/cache` the first time a build opens it: on Django, the first build after the cache is written took 54 to 98 s where the next ones took 33 s, its 2943 entries read in 20 to 64 s instead of 0.3 s (T-0111). Excluding the host's cache folder from the scan, in an elevated PowerShell, avoids it: `Add-MpPreference -ExclusionPath <host>\graphe\cache`. Graphe alone writes there, and reads the entries back (`pickle`) as it runs the host's extensions: trust the host as you would for a build. Defender also rescans the host's own files at times (10 to 16 s on Django); that exclusion does not avoid it.

A gap in the graph (a call it should have linked, a language it misreads) is welcome in the [GitHub issues](https://github.com/amelienbergerot/graphe/issues).

## How it works

1. **Files**: graphe reads the files git tracks, plus untracked files that are not ignored, minus the folders listed in `exclude` in the host's optional `graphe.toml`. Each file goes to the reader for its extension.
2. **Readers** turn the files into nodes (files, classes, functions, methods, fields, constants) and links between them (`calls`, `contains`, `uses`, `reads`). A *dedicated reader* (Python through its ast, JavaScript/TypeScript/Svelte/Vue, GDScript, Java's imports, inheritance and receivers' types, Rust's modules, `use`s and types, Kotlin's scopes, extensions and types) follows imports and types, so it can link a call to its definition with certainty. The *generic reader* (tree-sitter: what the Go, Java, Kotlin and Rust readers leave, C/C++, C#, Ruby, Swift, PHP) links a call by name, and only when the language defines that name once. It never does this for a common name like `get` or `push`, unless the call names its class (`DeviceId::new()`, `Circle.create()` in Rust, Java and Kotlin): then it is linked to that class's method, still by name, when the host has one. A call whose definitions all implement one abstract method, an interface's (Java, Kotlin) or a protocol's requirement (Swift), is linked to that declaration (`input.pushLimit(n)` to `CodedInputStream.pushLimit`).
3. **The core** reads the text: where each body ends, its comment, the texts it displays, its string literals (`graphe search ambiguous` finds the code that writes `"ambiguous"`), module variables and who reads them, and the Markdown documents with what they cite (code between backticks, other documents by identifier, `T-0012`). With `[keys]` in `graphe.toml`, it links the code that names a key to the code that answers it (`sends`).
4. **Local extensions** add enrichments that only make sense for one host. They live in the host's repository and are declared in its `graphe.toml` ([ADR 0001](docs/adr/0001-one-tool-local-extensions.md), [the contract](docs/contribution.md)). An extension runs only once `graphe trust` approved it, as it is (T-0154): `graphe trust` keeps each declared extension's path and content hash in the git directory, out of the work tree and so of any branch. An extension that is new or changed since is not run, by a build, a query's rebuild or the git hooks', and is named on stderr and in REPORT.md: checking out a contributor's branch does not run the code its `graphe.toml` names. Read an extension before trusting it; the hash covers its file, not the modules it imports.
5. **Output**, in the host's `graphe/` folder (git-ignored): `graphe.json` (the graph, its communities found with Louvain) and `REPORT.md` (counts, the areas as `graphe explain .` gives them, the most connected nodes, the generated files with the `exclude` line that drops them, T-0079). The page, `graphe.html`, is made only on demand, whatever the host's size: `graphe view` writes and opens it, `graphe view X` on node X, `graphe view --affected [REV]` with the areas a change touches lit. It draws the areas as `graphe explain .` cuts them, as boxes with their links summed; a click opens a box to its own areas, a file's to its nodes, laid out by community.
6. **Freshness**: the git hooks rebuild the graph in the background after a commit, merge, checkout or rewrite. A query on a graph older than the code or the tool rebuilds it first, so the answer can be trusted: a file newer than the graph's build, or a file renamed, deleted or added since, even with an old time (T-0153). A file a reader cannot parse is skipped: REPORT.md lists it, and `explain` of a name it holds says so (T-0155).

Words such as *reader*, *contribution* and *takeover* are defined in [GLOSSARY.md](GLOSSARY.md).

## Readers

The languages the graph reads, and how each is read: [docs/readers.md](docs/readers.md).

## Tested on

Public sample hosts, pinned in `docs/sample-hosts.md` with 22 more, each language at about 50, 500 and thousands of files; `scripts/sample_hosts.py` clones, builds and diffs them all. Measures only: the build on this machine (Windows, 24 logical processors, idle, median of three, warm; T-0093 for Django, T-0092 for the others), one query against grep's lines for the same name, and how right the graph's `calls` are: precision and recall over 96 labelled sites (`scripts/accuracy.py`, T-0168; by their dedicated reader, guava, Java: 100%, 94% since T-0181, 17% by the generic reader; tokio, Rust: 100%, 93% since T-0131, 35% by the generic reader; ktor, Kotlin: 100%, 92% since T-0141, 86%, 58% by the generic reader).

| Host | Languages | Files | Build | One query, compared with grep | `calls`: precision, recall |
|---|---|---|---|---|---|
| Django | Python, JavaScript | 7104 (2943 `.py`) | 38.1 s | `explain django/shortcuts.py::get_object_or_404`: 5 callers, 839 bytes; grep `get_object_or_404(`: 21 lines, 2130 bytes | 100%, 62% |
| gitea | Go, TypeScript | 6431 (3199 `.go`) | 7.2 s | `explain GetRepositoryByID`: 76 callers, all sure, 1737 bytes; grep `GetRepositoryByID(`: 80 lines in 63 files, 7973 bytes | 100%, 100% |
| libsignal | Rust, Java/Kotlin, Swift, TypeScript | 1852 (612 `.rs`, 344 `.java`, 218 `.swift`, 125 `.kt`) | 5.3 s | `explain Timestamp.from_epoch_millis`: 57 callers, 4 by name, 1585 bytes; grep `from_epoch_millis(`: 81 lines in 30 files, 8260 bytes | not measured |
| protobuf | C/C++, Java/Kotlin, C#, Ruby, Python, Rust, PHP, Go | 3795 (1363 C/C++, 293 `.java`, 224 `.cs`, 158 `.php`, 54 `.rb`) | 12.9 s | `callers ByteString.copyFromUtf8`: 128 callers, none by name, 13757 bytes; grep `copyFromUtf8(` in `.java` and `.kt`: 176 lines in 44 files, 26514 bytes | not measured |

Whether an agent works better with graphe (T-0188, `scripts/agent_gain.py`): 20 gitea tasks replayed from their merged pull request, 3 runs each, Sonnet 5.5 through Claude Code headless, in three arms. Without graphe: $0.544 a run, cache-adjusted, 65% resolved. With its hook alone: $0.603, the agent calling graphe in 3% of the runs (+11%, paired Wilcoxon p = 0.021). Told by two lines in the host's `CLAUDE.md` to use graphe: $0.440, graphe called in every run, fewer files read (−19%, p = 0.008). The same tasks resolved in all three arms. The graph lowers the cost when the agent consults it, and the hook alone does not get it to. So `graphe install` writes those lines itself, in `CLAUDE.local.md`, which Claude Code reads as it does `CLAUDE.md` and which stays out of git (T-0189): of 5 gitea tasks, all 5 began by a graphe query; the same words given by the plugin's hook, at the session's start or beside the prompt, got one in 19. With those lines, the hook's answers before a grep or an edit add nothing that was measured (T-0223, the same 20 tasks, 120 runs): $0.462 a run with them, $0.448 without (p = 0.93), the same tasks resolved. On Django (T-0175: 20 tasks, without graphe and with the hook), no gain was measured (p = 0.76).

## Developing graphe

The author's install, from the root of a clone, editable, so that a change in the clone serves every host at once ([ADR 0004](docs/adr/0004-published-install-editable-for-the-author.md)):

```
uv tool install -e .
```

An install made before the distribution became `graphe-code` is named `graphe` for uv: remove it once, then install as above.

```
uv tool uninstall graphe
```

The skill, as a link to the clone rather than the plugin (a plugin is a cached copy, which would lag the clone):

```powershell
# Windows: a junction.
New-Item -ItemType Junction -Path "$HOME\.claude\skills\graphe" -Target "$PWD\skills\graphe"
```

```sh
# macOS, Linux: a symbolic link.
ln -s "$PWD/skills/graphe" ~/.claude/skills/graphe
```

The gaps met while using the graph go in `BACKLOG.md`, naming the host (`AGENTS.md`).

A release (`.github/workflows/release.yml`), in one commit then a tag:

1. Set the same version `X.Y.Z` in `pyproject.toml`, `.claude-plugin/plugin.json`, `plugin.json` and `gemini-extension.json`.
2. Add its entry `## X.Y.Z` to `CHANGELOG.md`, with a **Contract** section if it changes `contribute(project)`, `Project` or the shape of the nodes and links.
3. Commit, then push the tag: `git tag vX.Y.Z` and `git push origin vX.Y.Z`. The workflow stops before the upload if the tag and the versions differ (`python .github/check_release.py vX.Y.Z` checks it locally), then uploads `graphe-code` to PyPI and creates the GitHub release.

Raising a grammar's cap, when the newest-versions job flags one, is an ordinary commit, not a release step.

---
name: graphe
description: Locate code with the `graphe` command before grep or reading files - where X is defined, who calls it, what a change reaches, how A leads to B, which ticket motivated some code, the code behind a text seen on screen.
allowed-tools: Bash(graphe *) PowerShell(graphe *)
---

# graphe

`graphe` is the code graph of the current git repository (the host): what calls what, what cites what. One query costs 2 to 12 times fewer tokens than grep plus reading, and is more exact: grep on `.step(` finds every class's `step`; the graph finds the one caller.

A line starting `graphe:` in your context comes from the plugin's hook: at a session's start, beside a grep for a name the graph knows (where it is defined, its callers by area), or before a file's first edit (what the edit changes, its callers, the tests that reach it). It is the graph's answer already: query only for what it leaves out.

## Locate code

1. Query from inside the host repository:
   - `graphe explain X` - what X calls, what calls X, the documents that cite it. `--source` prints its body; `--all` lifts the truncation.
   - `graphe explain .` - the host's areas (its folders, a file once its folder is opened), each its size and its links summed to and from the others, the tests in a last line; `graphe explain FOLDER/` the same within a folder. A first look at an unknown host.
   - `graphe callers X --depth N` - the reach of a change. Keep N small (1 to 3).
   - `graphe affected [REV] [--depth N] [--all]` - what a diff reaches: the nodes the working tree changes since it left REV (HEAD by default; `main` for a branch's whole change), first a line per area (`explain .`'s) with the nodes it touches, their callers N levels up by the area they lie in (N is 1 by default) and the tests that reach them, the test files and what is not code on lines of their own; then the definitions it removes, the tests that reach them by the graph's calls with the line to run them (`pytest`, `go test`). `--all` lists the nodes and the tests one by one, then each node's callers. The tests that reach no code in the graph (a subprocess, a dynamic call) are counted, never listed: run the suite when that count is large.
   - `graphe diff REV [REV2] [--all]` - the dependencies between areas that appear or disappear since the working tree left REV, or from REV to REV2, each with 3 of its links (`--all`: every one); the new areas and those gone apart. For a review of what a branch or a release couples; it reads both versions anew, so it takes longer than a build.
   - `graphe path A B` - how A leads to B; `--undirected` when the direction is unknown.
   - `graphe search PATTERN` - by name, then by displayed texts, a string literal equal to it (`search ambiguous`: the code that writes or compares `"ambiguous"`), and comments.
2. Designate X by its name (`step`), `Class.method`, `file::name` (`engine.py::step`), `module.name` as the code writes it (`engine.step`), its id, or in GDScript `Script.function` (the constant that preloads the script). A file by its path (`simulation/core/engine.py`). When a name is ambiguous, the answer lists the candidates, each by the text that designates it alone: type that text.
3. The answers list the neighbours one line per file, `file: Class.method:line, ...`, and the tickets by their identifier (an issue's with its URL). Designate the next one as `file::Class.method` (`engine.py::Engine.step`), or a file by its path. `[by name]` on a relation, or `?` after a neighbour, marks a link the reader guessed from the name alone. "+ N calls named `f` the graph could not attribute:" means the graph's callers are not all of them; the lines under it give each cause its count, and the next step:
   - "between K definitions: A.f, B.f" - several definitions bear the name. The candidates are listed when five at most: query the one you mean (`graphe callers B.f`), then grep `.f(` to tell its calls from the others'. Above five, the count only: grep.
   - "on a common name" - a name the language's library uses too (`each`, `get`): a grep returns every use; narrow it to a file or a receiver.
   - "on a receiver of unknown type" - the reader could not tell what `f` is called on: grep `f(`.
   - "to a definition outside the host" - the reader looked where the definition should be (a module or a class of ours, a dependency) and found none: a dependency's, or one of ours set at run time or re-exported. Grep `f(` when you need every call.
4. Read only the lines the answer points to.

The graph rebuilds itself when the code or the tool is newer than it: trust the answer. Done when the answer names the code you need, or when it falls short (next section).

The readers: Python, GDScript, PHP, JavaScript/TypeScript/Svelte, Go, Rust, Java, C/C++, C#, Ruby, Swift, Kotlin..., and the Markdown documents (a document cites code between backticks, and other documents by identifier, `T-0012`). In a host whose code no reader takes yet, use grep and read the files. Outside the graph too: dynamic calls (`getattr`, stored callbacks), tests a host excludes, `.toml`, shaders - grep is the tool there.

A new host: `graphe install` sets the git hooks that rebuild it, ignores its `graphe/` output folder and writes two lines in `CLAUDE.local.md` (out of git) that have Claude Code query it. `graphe check` gives each contribution's coverage. A local extension "not run: new or changed since `graphe trust`" waits for the user: `graphe trust` runs its code at each build, so leave it to them, who read it first.

## When the graph falls short

Grep and read the files.

A gap in the tool itself (a relation the graph should have known, an answer that misled you): tell the user in one line, what you looked for and what the graph answered. The user may report it on the repository's issues, https://github.com/amelienbergerot/graphe/issues; the report is the user's to file. A gap the language's missing reader explains (no reader for that host yet) is already known: skip it.

# The distribution channel, the facts (T-0049)

Researched 2026-11-26, for [T-0049](https://github.com/amelienbergerot/graphe/issues/49), part of the map [T-0048](https://github.com/amelienbergerot/graphe/issues/48). Primary sources only: PyPI's JSON API and the wheels it serves, docs.astral.sh/uv, pipx.pypa.io, peps.python.org, code.claude.com, and the plugin repositories themselves. A claim marked **measured** was checked on this machine (Windows 11, uv 0.12.1) instead of read in a document.

## 1. The name `graphe` on PyPI

- **`graphe` is taken.** `https://pypi.org/pypi/graphe/json` and `https://pypi.org/project/graphe/` answer 200: "Collection of graph algorithms, applications and visualisations", version 0.1.2, 5 releases, last upload 2024-06-04, home page `github.com/mortenjc/graphe`. Its wheel installs a top-level module named `graphe` (its `top_level.txt`), the same name as our `src/graphe.py`. It declares no console script.
  - Source: https://pypi.org/pypi/graphe/json, the wheel `graphe-0.1.2-py3-none-any.whl` linked from it.
- **Reclaiming it is not realistic.** PEP 541 transfers a name for "continued maintenance" only when the project is abandoned (owner unreachable, no release in twelve months, no activity on the home page) *and* the candidate shows "improvements made on the candidate's own fork of the project". graphe is an unrelated tool, not a fork, and "under no circumstances will a name be reassigned against the wishes of a reachable owner". The home repository was last pushed 2024-06-08 and isn't archived (https://api.github.com/repos/mortenjc/graphe). Whether the owner can be reached is unknown.
  - Source: https://peps.python.org/pep-0541/
- **`graphe-cli` is taken too, and it ships a `graphe` command.** Version 0.1.4, last upload 2026-05-25, "Command-line interface for the Graphe API". Its `entry_points.txt` reads `[console_scripts] graphe = graphe_cli.main:app`. Whatever distribution name we take, a user who has `graphe-cli` installed has a `graphe` executable already.
  - Source: https://pypi.org/pypi/graphe-cli/json, the wheel `graphe_cli-0.1.4-py3-none-any.whl`.
- **On a clash, `uv tool install` refuses to overwrite:** it "will not overwrite executables in the executable directory that were not previously installed by uv", unless you pass `--force`. Source: https://docs.astral.sh/uv/concepts/tools/
- **Close names, free on 2026-11-26** (the JSON API answers 404): `graph-e`, `pygraphe`, `graphes`, `graphe-code`, `code-graphe`, `graphe-tool`, `graphe-graph`, `code-graph`, `graphe-code-graph`, `graphe-kit`. Also taken: `grapheme` (Unicode helpers, unrelated).
- **The distribution name and the command are separate.** `[project.scripts] graphe = "graphe:main"` gives the command its name whatever the distribution is called. The cost is on the ephemeral path only: `uvx` runs the command named after the package, so under another name it becomes `uvx --from <dist> graphe`. `uv tool install <dist>` "will install all executables provided by the tool", `graphe` included.
  - Source: https://docs.astral.sh/uv/guides/tools/

## 2. Installing the command: `uv tool install` and `pipx install`

### uv

- **Isolated environment:** "a virtual environment is created in the uv tools directory", and kept. Executables "are symlinked into the executable directory on Unix and copied on Windows". The executable directory must be on `PATH`, and `uv tool update-shell` adds it. Source: https://docs.astral.sh/uv/concepts/tools/
- **Directories:**
  - Tools live in `tools/` under the data directory: `$XDG_DATA_HOME/uv`, then `~/.local/share/uv` on Unix, and `%APPDATA%\uv\data` on Windows.
  - Executables go to `$XDG_BIN_HOME`, then `~/.local/bin` on Unix, and `%USERPROFILE%\.local\bin` on Windows.
  - Source: https://docs.astral.sh/uv/reference/storage/
- **From PyPI:** `uv tool install ruff`. **From git:** `uv tool install git+https://github.com/httpie/cli`. The tools guide shows `@branch` and `@commit` pins only on `uvx --from git+…@ref`, not on `uv tool install`. Source: https://docs.astral.sh/uv/guides/tools/
- **Upgrades:** `uv tool upgrade <name>` and `uv tool upgrade --all`, which respect the constraints given at install. Source: https://docs.astral.sh/uv/guides/tools/
- **Which Python:**
  - "By default, uv will use your default Python interpreter (the first it finds)". `--python 3.14` asks for one. Source: https://docs.astral.sh/uv/guides/tools/
  - A tool environment ignores *the current directory's* `.python-version` and `requires-python`, which doesn't concern the tool's own pin. Source: https://docs.astral.sh/uv/concepts/tools/
  - "By default, uv will automatically download Python versions when needed" (`python-downloads = "automatic"`). Source: https://docs.astral.sh/uv/concepts/python-versions/
- **Measured: uv honours the tool's own `requires-python`.** With 3.14 as the first interpreter found, `uv tool install` of a probe package declaring `requires-python = "==3.12.*"`, without `--python`, built its environment on the installed 3.12.10. On this machine `graphe` itself (`==3.14.*`) installed on 3.14.0.
- **Measured: uv offers downloads of CPython 3.14.6** for linux-x86_64-gnu, linux-aarch64-gnu, macos-x86_64, macos-aarch64, windows-x86_64 and windows-aarch64 (`uv python list 3.14.6 --all-platforms --all-arches`).
- **Taken together:** on a machine without 3.14, `uv tool install <dist>` should download 3.14 and use it, with no `--python`. The download step itself was not measured, because every machine here has 3.14.

### pipx

- **Isolated environment:** "creates an isolated virtual environment under `PIPX_HOME`". It "symlinks each resource into place" in `PIPX_BIN_DIR` (default `~/.local/bin`), and on Windows copies instead when the target doesn't support symlinks. pipx "uses uv when available and pip otherwise".
  - Sources: https://pipx.pypa.io/stable/explanation/how-pipx-works.html, https://pipx.pypa.io/stable/
- **`PIPX_HOME`:**
  - Linux: `~/.local/share/pipx`
  - macOS: `~/Library/Application Support/pipx`
  - Windows: `%USERPROFILE%\AppData\Local\pipx\pipx`
  - `pipx ensurepath` adds the bin directory to `PATH`.
  - Source: https://pipx.pypa.io/stable/how-to/configure-paths.html
- **Installing pipx itself:**
  - macOS: `brew install pipx`
  - Linux: `apt` or `dnf`, otherwise `python3 -m pip install --user pipx`
  - Windows: `scoop install pipx` or `py -m pip install --user pipx`
  - pipx itself needs Python 3.11 or later.
  - Source: https://pipx.pypa.io/stable/how-to/install-pipx.html
- **From git:** `pipx install git+https://github.com/psf/black.git` and `…black.git@branch`. Source: https://pipx.pypa.io/stable/how-to/install-pipx.html
- **Which Python, and where pipx differs from uv:**
  - "Without `--python`, pipx first looks for a local interpreter that satisfies the app's `requires-python`."
  - The fetch policy applies only when none matches. It is set by `--fetch-python` or `PIPX_FETCH_PYTHON`, which takes over from the deprecated `--fetch-missing-python`.
  - The default is `--fetch-python=never`: "pipx errors out rather than downloading a build". When it does fetch, it fetches from python-build-standalone, final releases only.
  - So with our `==3.14.*` and no local 3.14, `pipx install <dist>` fails unless the user passes `--fetch-python missing` (or has 3.14).
  - Sources: https://pipx.pypa.io/stable/how-to/standalone-python.html, https://pipx.pypa.io/stable/explanation/how-pipx-works.html

### The wheels behind the pins

A spot check on 5 of the 15 pinned dependencies (scipy 1.18.1, numpy 2.4.4, tree-sitter 0.26.1, tree-sitter-swift 0.7.4, tree-sitter-kotlin 1.1.0) found a cp314, abi3 or pure wheel for each of Windows, macOS and Linux on PyPI. The check didn't separate macOS arm64 from x86_64, and the other 10 pins weren't checked. That belongs to T-0052 and T-0054.

## 3. Claude Code plugins

- **A plugin ships skills.** Each skill is a `skills/<name>/SKILL.md` and runs "as `/plugin-name:skill-name`". As a plugin skill, ours would be `graphe:graphe`, not `graphe`. A user who keeps the junction in `~/.claude/skills/graphe` *and* installs the plugin would load two copies.
  - Sources: https://code.claude.com/docs/en/skills.md, https://code.claude.com/docs/en/plugins/components.md
- **A plugin ships hooks.** They live in `hooks/hooks.json`, in the same shape as `hooks` in `settings.json`. They are registered when the session loads the plugin and "fire on their events from then on". They run "with your full user permissions", outside the sandbox.
  - Sources: https://code.claude.com/docs/en/plugins/components.md, https://code.claude.com/docs/en/plugins/security.md
- **A plugin can't ship permission rules (no documented key).** The `plugin.json` field table lists no `permissions` key and no `settings` key: name, metadata, `dependencies`, `userConfig`, `network`, and the component keys (skills, commands, agents, hooks, mcpServers, lspServers, outputStyles, workflows, experimental). An "unrecognized top-level key is stripped". The standard layout has no settings file either. Tool calls to a plugin's `bin/` "are tool calls, so your permission rules apply to them".
  - Sources: https://code.claude.com/docs/en/plugins/manifest-reference (Fields, Standard layout), https://code.claude.com/docs/en/plugins/security.md
- **What comes closest: a skill's `allowed-tools`.** It grants the listed tools "during the turn that invokes the skill"; "the grant clears when you send your next message". A `graphe` skill could carry `allowed-tools: Bash(graphe *) PowerShell(graphe *)`, but only for the turn that loads it. The lasting rules stay the user's to add in `permissions.allow`. `Bash(graphe:*)` is still valid syntax: "The `:*` suffix is an equivalent way to write a trailing wildcard, so `Bash(ls:*)` matches the same commands as `Bash(ls *)`".
  - Sources: https://code.claude.com/docs/en/skills.md, https://code.claude.com/docs/en/permissions.md
- **A plugin can put an executable on Claude's `PATH`, but not on the user's.**
  - Files in `bin/` "are on the `PATH` of the Bash tool's shell while the plugin is enabled". The PowerShell tool gets them too, but only outside the sandbox. They come after the user's own `PATH` entries.
  - The git hooks that `graphe install` sets run from git, outside Claude Code, so they wouldn't find a `bin/` `graphe`. Neither would the user in a terminal.
  - claude.ai and Cowork refuse a plugin with a top-level `bin/`.
  - Source: https://code.claude.com/docs/en/plugins/components.md (Executables)
- **A plugin doesn't install a Python CLI by itself.** A `bin/graphe` wrapper would still need a 3.14 environment with the pinned dependencies.
  - The documented pattern for dependencies is a `SessionStart` hook that installs into `${CLAUDE_PLUGIN_DATA}` (`~/.claude/plugins/data/<id>/`, kept across updates). The example installs `node_modules`, and the page names "virtual environments" as a use of that directory. Claude Code installs Node.js dependencies of marketplace plugins automatically. Nothing equivalent is documented for Python.
  - The docs' own parallel: an LSP plugin "configures the connection but doesn't install the server binary"; Claude Code "starts `command` by name from the user's `PATH`".
  - Source: https://code.claude.com/docs/en/plugins/components.md
- **Installing from a marketplace or a git repository:**
  - A marketplace is a repository with `.claude-plugin/marketplace.json` (`name`, `owner`, `plugins[]` with `name` and `source`). You add it by `owner/repo`, by a git URL (`#ref` pins a tag), by a local path, or by a `marketplace.json` URL. Then you install with `/plugin install <plugin>@<marketplace>` in a session or `claude plugin install <plugin>@<marketplace>` in a shell.
  - Both steps in one: `claude plugin install <plugin> --marketplace <owner/repo>` (v2.1.292 or later).
  - Sources: https://code.claude.com/docs/en/plugins/install.md, https://code.claude.com/docs/en/plugins/create-marketplace.md
- **One repository can be both the plugin and its marketplace.** A relative source `"."` on its own "means the root itself", and Mergify does exactly this (section 4). There is a submodule caveat for a plugin at the root.
  - Source: https://code.claude.com/docs/en/plugins/marketplace-reference.md
- **Scopes:**
  - user scope writes `~/.claude/settings.json`;
  - project scope writes `.claude/settings.json`, which is committed and enables the plugin for collaborators, but "doesn't download it to their machines": each collaborator still runs `claude plugin install … --scope project`;
  - local scope writes `.claude/settings.local.json`.
  - Source: https://code.claude.com/docs/en/plugins/install.md
- **Updates:** auto-update is off by default for third-party marketplaces. A `version` in `plugin.json` "keeps users on that version until you change it". Source: https://code.claude.com/docs/en/plugins/install.md, https://code.claude.com/docs/en/plugins/manifest-reference
- **Two more mechanisms:**
  - A `command` plugin source: "a tool installed on the user's machine produces the plugin directory", re-run once per session. Source: https://code.claude.com/docs/en/plugins/marketplace-reference.md
  - The `<claude-code-hint />` stderr tag, which lets a CLI prompt Claude Code users to install its plugin. It applies only to plugins listed in an official marketplace such as `claude-plugins-official`. Source: https://code.claude.com/docs/en/plugins/cli-hints.md
- **Skills are portable.** Claude Code skills "follow the Agent Skills open standard, which works across multiple AI tools". The plugin wrapper is Claude Code's own. Source: https://code.claude.com/docs/en/skills.md

## 4. Tools that pair a CLI with a Claude Code plugin

Found in Anthropic's official marketplace (`claude-plugins-official`, 317 entries on 2026-11-26): https://raw.githubusercontent.com/anthropics/claude-plugins-official/main/.claude-plugin/marketplace.json

- **Mergify (`mergify-cli`): the plugin and its marketplace live in the CLI's own repository.**
  - At the root of `github.com/mergifyio/mergify-cli` sit `.claude-plugin/plugin.json` and `.claude-plugin/marketplace.json`, with one plugin whose `source` is `"./"`, and `skills/<name>/SKILL.md`. There are skills only: no hooks, no `bin/`, no `allowed-tools`.
  - The official marketplace points at the same repository, pinned to a commit `sha`.
  - The CLI ships separately. Its README offers Homebrew, an install script and release binaries, and it is also on PyPI (`mergify-cli` 2026.11.19, `requires-python >=3.10`).
  - The skills install through `/plugin install mergify@claude-plugins-official`, or `npx skills add Mergifyio/mergify-cli` for other agents.
  - Sources: https://github.com/mergifyio/mergify-cli/tree/6307ed10e8628c6fefe408e398ea48af16c94cfd, https://pypi.org/pypi/mergify-cli/json
- **Preset (`sup`, PyPI `superset-sup`): a Python CLI, with the plugin in a separate repository.**
  - The plugin lives at `github.com/preset-io/agent-skills`, under `plugins/preset-cli-skills`. It carries `.claude-plugin/`, `.codex-plugin/`, `.cursor-plugin/`, `AGENTS.md` and `skills/`: one skill set, several agents' manifests.
  - Its README tells the user to `pip install superset-sup`. The plugin doesn't install the CLI.
  - Source: https://github.com/preset-io/agent-skills/tree/838f0a408dc1a50adc94175b387550c81371554e/plugins/preset-cli-skills
- **Sentry (`sentry-cli`):** the plugin sits inside the CLI's monorepo (`getsentry/cli`, `packages/cli/plugins/sentry-cli`), listed as a `git-subdir` source. Its contents weren't read.

None of the three installs the CLI from the plugin. Each tells the user to install the CLI separately and ships only skills.

## What stays uncertain

- Whether a free name can be registered: a 404 on the JSON API means no such project now, not that PyPI will accept the name (similar-name and prohibited-name rules weren't checked).
- Whether `graphe`'s PyPI owner can be reached. In any case PEP 541's transfer path assumes a fork of their project, which ours isn't.
- That `uv tool install` actually downloads 3.14 on a machine without it. It is documented and the builds exist, but it wasn't measured here.
- The `@tag` form on `uv tool install git+…`: it is shown only for `uvx --from` on the tools guide.
- How a `bin/` script without an extension behaves under the Windows PowerShell tool. Not documented; not tested.
- That the remaining 10 pinned dependencies have 3.14 wheels on all three OS, and on macOS arm64 specifically.
- Whether `allowed-tools` in a plugin skill is honoured the same way as in a project or personal skill. The skills page doesn't separate them.

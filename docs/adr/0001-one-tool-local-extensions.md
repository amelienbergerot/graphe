# One tool installed once, local extensions in each host

The install half (editable mode from a clone, for a single user) is replaced by [ADR 0004](0004-published-install-editable-for-the-author.md); the local extensions stand.

The graph was born in `grid_zero/tools/` with paths and notions of Grid Zero hard-coded (scenarios, the `EtatDeJeu` protocol, the `simulation_server_cmd_` commands). It becomes a separate repository, installed as a global command in editable mode (`uv tool install -e`), and everything that holds for one host only leaves the core: it is a local extension, stored in the host's repository and declared in its `graphe.toml`.

Amended by T-0154 (2026-12-08): a local extension runs once its user approved it. A build runs the extensions the checked-out `graphe.toml` declares, and the git hooks build after a checkout: checking out a contributor's branch ran its code, silently, in the background (reproduced: a branch whose extension writes a file). `graphe trust` keeps the path and SHA-256 of each declared extension in the git common directory, out of every branch; a build, a query's rebuild and the hooks' skip an extension that is not approved as it is, and name it (stderr, `graphe.json`'s `skipped`, REPORT.md). Set aside: a `--no-extensions` switch for the hooks alone, which leaves a query's rebuild running the branch's code; approving at `graphe install`, which approves what a contributor's branch holds when it is checked out. The price: one `graphe trust` per host, and one after each change of an extension; the hash covers the declared file, not the modules it imports.

## Options set aside

- A copy of the folder in each project: each fix would have to be carried over by hand, and the copies would diverge.
- A git submodule: the same source, but an update to pull in each host, for a single user.
- Keeping Grid Zero's notions in the core behind options: the core would know things about one host, which a publication would make unreadable.

"""T-0004, T-0005, T-0006: the `graphe` command on a small sample host project.

The files read are those git tracks, plus untracked files that are not
ignored, each to the reader of its extension; `graphe.toml` excludes folders.
"""

from __future__ import annotations

import importlib.util
import json
import math
import os
import py_compile
import re
import shutil
import subprocess
import sys
import time
from collections import Counter
from pathlib import Path

import pytest
from conftest import GRID_ZERO, grid_zero

CALLER = "from outils import aider\n\n\ndef travailler():\n    return aider()\n"
CALLEE = "def aider():\n    return 1\n"


def _run(host: Path, *arguments: str, env: dict | None = None, input: str | None = None) \
        -> subprocess.CompletedProcess:
    # The root is fixed at import: a separate process, on the sample host (not on Grid Zero, cf. conftest).
    env = {**(env or os.environ), "GRAPHE_ROOT": str(host)}
    # T-0046: `view` prints the address it would open, the tests open no browser.
    return subprocess.run([sys.executable, "-c", "import sys, webbrowser, graphe.cli; webbrowser.open = print; "
                                                 "sys.exit(graphe.cli.main(sys.argv[1:]))",
                           *arguments], cwd=host, env=env, capture_output=True, text=True, encoding="utf-8",
                          input=input)


def _host(tmp_path: Path, files: dict[str, str], tracked: str = "outils.py", trusted: bool = True) -> Path:
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    for rel, text in files.items():
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_text(text, encoding="utf-8")
    subprocess.run(["git", "add", tracked], cwd=tmp_path, check=True)  # the rest is not tracked
    if trusted and "[[extensions]]" in files.get("graphe.toml", ""):
        _run(tmp_path, "trust")  # T-0154: the test's extensions approved; one not found is approved by none
    return tmp_path


def _files_read(host: Path) -> set[str]:
    data = json.loads((host / "graphe" / "graphe.json").read_bytes())
    return {n["source_file"] for n in data["nodes"]}


def test_a_host_without_configuration_builds_and_answers(tmp_path: Path):
    host = _host(tmp_path, {"outils.py": CALLEE, "travail.py": CALLER})
    r = _run(host, "build")
    assert r.returncode == 0, r.stderr
    assert _files_read(host) == {"outils.py", "travail.py"}
    r = _run(host, "explain", "aider")
    assert r.returncode == 0, r.stderr
    assert "travailler" in r.stdout


def test_graphe_toml_excludes_folders_and_files_without_a_reader_are_ignored(tmp_path: Path):
    host = _host(tmp_path, {
        "outils.py": CALLEE, "travail.py": CALLER,
        "graphe.toml": 'exclude = ["**/tests", "brouillon"]\n',
        "paquet/tests/test_outils.py": CALLER, "tests/test_travail.py": CALLER,
        "brouillon/essai.py": CALLER, "paquet/brouillon/garde.py": CALLEE,  # brouillon/ at the root only
        "donnees/mesures.xml": "<mesures/>\n",
        ".gitignore": "ignore.py\n", "ignore.py": CALLER,
    })
    r = _run(host, "build")
    assert r.returncode == 0, r.stderr
    assert _files_read(host) == {"outils.py", "travail.py", "paquet/brouillon/garde.py"}


def test_a_file_that_does_not_parse_is_skipped_and_named(tmp_path: Path):
    # T-0016: Django tracks a test file written to fail parsing; one such file must not stop the build.
    host = _host(tmp_path, {"outils.py": CALLEE, "travail.py": CALLER, "casse.py": "def cassee(:\n"})
    r = _run(host, "build")
    assert r.returncode == 0, r.stderr
    assert "casse.py" in r.stderr
    assert _files_read(host) == {"outils.py", "travail.py"}
    # T-0155: kept in graphe.json and REPORT.md, and `explain` of a name it holds says so
    assert json.loads((host / "graphe" / "graphe.json").read_bytes())["skipped"] == {
        "casse.py": "does not parse (python)"}
    assert "- `casse.py`: does not parse (python)" in (host / "graphe" / "REPORT.md").read_text(encoding="utf-8")
    r = _run(host, "explain", "cassee")
    assert "no node" in r.stdout and "1 file(s) a reader skipped hold it: casse.py" in r.stdout, r.stdout
    r = _run(host, "explain", "absente")
    assert "skipped" not in r.stdout, r.stdout


# T-0005: an external program (Godot, for the GDScript reader) is looked for in graphe.toml, then the PATH.
SCRIPT_GD = "extends Node\n\n\nfunc _ready():\n\tadd_child(Node.new())\n"


def _without_godot() -> dict:
    """A PATH reduced to git: Godot is not in it, whatever the machine."""
    return {**os.environ, "PATH": str(Path(shutil.which("git")).parent)}


def _engine_calls(host: Path) -> int:
    data = json.loads((host / "graphe" / "graphe.json").read_bytes())
    return data["coverage"]["godot"].get("engine", 0)


def test_without_godot_the_gdscript_reader_goes_on_and_names_the_key(tmp_path: Path):
    host = _host(tmp_path, {"godot/main.gd": SCRIPT_GD}, tracked="godot/main.gd")
    r = _run(host, "build", env=_without_godot())
    assert r.returncode == 0, r.stderr
    assert "[godot]" in r.stderr and "executable" in r.stderr
    assert _engine_calls(host) == 0
    assert not (host / "graphe" / "extension_api.json").exists()  # nothing in cache: the key serves next time


def test_with_the_key_the_engine_calls_are_resolved(tmp_path: Path):
    # A fake Godot: a Python script that writes an API where Node has add_child, where it is run.
    api = '{"classes":[{"name":"Node","methods":[{"name":"add_child"}]}],' \
          '"builtin_classes":[],"utility_functions":[],"singletons":[]}'
    script = f"#!{sys.executable}\nopen('extension_api.json', 'w').write({api!r})\n"
    # The key names one program: the script itself where a shebang runs it, a .cmd launching it on Windows.
    launcher = {"outils/godot.cmd": f'@"{sys.executable}" "%~dp0godot.py"\n'} if os.name == "nt" else {}
    executable = "outils/godot.cmd" if launcher else "outils/godot.py"
    host = _host(tmp_path, {"godot/main.gd": SCRIPT_GD, "outils/godot.py": script, **launcher,
                            "graphe.toml": f'[godot]\nexecutable = "{executable}"\n'}, tracked="godot/main.gd")
    (host / "outils/godot.py").chmod(0o755)
    r = _run(host, "build", env=_without_godot())
    assert r.returncode == 0, r.stderr
    assert "not found" not in r.stderr
    assert _engine_calls(host) >= 1


# T-0006: the graph is stale if a file of the host or of the tool is newer than it.
TOOL = Path(__file__).resolve().parents[1] / "src" / "graphe"
REBUILDING = "rebuilding"


def test_a_graph_older_than_the_tool_is_rebuilt(tmp_path: Path):
    host = _host(tmp_path, {"outils.py": CALLEE, "travail.py": CALLER})
    assert _run(host, "build").returncode == 0
    # The tool newer than the graph, without touching its files: the host and the graph aged.
    for f in ("outils.py", "travail.py"):
        os.utime(host / f, (0, 0))
    json_ = host / "graphe" / "graphe.json"
    tool = max(p.stat().st_mtime for p in TOOL.glob("*.py"))
    os.utime(json_, (tool + 3600, tool + 3600))  # control: newer than everything, nothing to rebuild
    r = _run(host, "explain", "aider")
    assert r.returncode == 0 and REBUILDING not in r.stderr, r.stderr
    os.utime(json_, (tool - 1, tool - 1))
    r = _run(host, "explain", "aider")
    assert r.returncode == 0 and REBUILDING in r.stderr, r.stderr


def test_the_files_that_make_the_graph_stale(tmp_path: Path):
    """T-0089: a file of the host and graphe.toml make the graph stale; a file `exclude` drops, and the output's
    own (graphe/, not ignored here), do not."""
    host = _host(tmp_path, {"outils.py": CALLEE, "travail.py": CALLER, "brouillon/essai.py": CALLER,
                            "graphe.toml": 'exclude = ["brouillon"]\n'})
    assert _run(host, "build").returncode == 0
    json_ = host / "graphe" / "graphe.json"
    fresh = max(p.stat().st_mtime for p in TOOL.glob("*.py")) + 3600
    files = ["outils.py", "travail.py", "brouillon/essai.py", "graphe.toml", "graphe/REPORT.md"]
    for rel, stale in [("brouillon/essai.py", False), ("graphe/REPORT.md", False), ("travail.py", True),
                       ("graphe.toml", True)]:
        for other in files:
            os.utime(host / other, (fresh - 1, fresh - 1))
        os.utime(json_, (fresh, fresh))
        os.utime(host / rel, (fresh + 1, fresh + 1))
        r = _run(host, "explain", "aider")
        assert r.returncode == 0 and (REBUILDING in r.stderr) == stale, (rel, r.stderr)


OVERLOADS = """class A {
  void o(int i) { }
  void o(String s, int i) { }
  void p() { o(1); }
  void r() { o(1, 2, 3); }
}
"""


def test_a_name_designates_the_group_of_its_overloads_and_callers_reach_both_ways(tmp_path: Path):
    """T-0157: `explain A.o` answers its group alone, its overloads listed; `p` calls the overload of one argument,
    `r` (three, none fits) the group: the callers of the group count both, the callers of an overload its group's."""
    host = _host(tmp_path, {"src/A.java": OVERLOADS}, tracked="src")
    assert _run(host, "build").returncode == 0
    r = _run(host, "explain", "A.o")
    assert r.returncode == 0 and "[method]" in r.stdout and "contains (2)" in r.stdout, r.stdout
    r = _run(host, "callers", "A.o")
    assert "A.p" in r.stdout and "A.r" in r.stdout, r.stdout
    r = _run(host, "callers", "src_a_java_overload_a_o_2")
    assert "A.r" in r.stdout and "A.p" not in r.stdout, r.stdout


def test_a_rename_a_deletion_or_an_old_copy_makes_the_graph_stale(tmp_path: Path):
    """T-0153: none leaves a file newer than the graph, but each changes the files the graph was built on; a query
    after the rebuild finds it fresh. The graph is as old as its build's start."""
    host = _host(tmp_path, {"outils.py": CALLEE, "travail.py": CALLER, "vieux.py": "def vieux():\n    pass\n"})
    assert _run(host, "build").returncode == 0
    json_ = host / "graphe" / "graphe.json"
    assert json_.stat().st_mtime < json.loads(json_.read_bytes())["built_s"]
    old = (host / "outils.py").stat().st_mtime
    for change in (lambda: (host / "travail.py").rename(host / "travaux.py"),
                   lambda: (host / "vieux.py").unlink(),
                   lambda: (shutil.copy2(host / "outils.py", host / "copie.py"), os.utime(host / "copie.py", (old, old)))):
        change()
        r = _run(host, "explain", "travailler")
        assert r.returncode == 0 and REBUILDING in r.stderr, r.stderr
        r = _run(host, "explain", "travailler")
        assert r.returncode == 0 and REBUILDING not in r.stderr, r.stderr
    assert _files_read(host) == {"outils.py", "travaux.py", "copie.py"}


def _graph(host: Path) -> dict:
    data = json.loads((host / "graphe" / "graphe.json").read_bytes())
    return {k: v for k, v in data.items() if k not in ("built", "built_s")}


def test_a_build_on_the_cache_gives_the_same_graph(tmp_path: Path):
    # T-0026: the second build reads each Python file's definitions from graphe/, not from its source.
    host = _host(tmp_path, {"outils.py": CALLEE, "travail.py": CALLER})
    assert _run(host, "build").returncode == 0
    first = _graph(host)
    assert any((host / "graphe").rglob("*.pickle"))
    assert _run(host, "build").returncode == 0
    assert _graph(host) == first


def test_a_build_lists_the_host_s_files_once(tmp_path: Path):
    """T-0087: one `git ls-files` per build, whatever the number of readers, suffixes and documents; a query that
    finds the graph stale rebuilds it on the listing that found it stale."""
    host = _host(tmp_path, {"outils.py": CALLEE, "travail.py": CALLER, "a.go": "package a\n\nfunc F() {}\n",
                            "README.md": "# outils\n", "graphe.toml": '[[extensions]]\npath = "ext.py"\n',
                            "ext.py": "def contribute(project):\n    project.files('.py')\n    return {}\n"})
    count = ("import subprocess, graphe.cli; run = subprocess.run; listed = []\n"
             "def counted(argv, *a, **k):\n    listed.append(argv[:2] == ['git', 'ls-files'])\n    return run(argv, *a, **k)\n"
             "subprocess.run = counted; graphe.cli.assemble(); built = sum(listed); listed.clear()\n"
             "graphe.cli.main(['explain', 'aider']); print('walks', built, sum(listed))")
    r = subprocess.run([sys.executable, "-c", count], cwd=host, env={**os.environ, "GRAPHE_ROOT": str(host)},
                       capture_output=True, text=True, encoding="utf-8")
    assert r.returncode == 0, r.stderr
    assert REBUILDING in r.stderr
    assert r.stdout.splitlines()[-1] == "walks 1 1"


def test_the_readers_run_in_processes_of_their_own_and_an_error_keeps_its_message(tmp_path: Path):
    """T-0088: with two readers that have enough files, each runs in a process of its own, a small host in the
    build's; a reader that raises stops the build with its message either way."""
    host = _host(tmp_path, {"outils.py": CALLEE, "a.go": "package a\n\nfunc F() {}\n"})
    script = tmp_path.parent / "failing.py"
    for threshold, apart in (("0", True), ("graphe.cli.PARALLEL_FILES", False)):
        # A file, not `-c`: a spawned process runs its top level again, so the failing reader is there too.
        script.write_text(
            "import os, sys, graphe.cli\n"
            "def failing(project):\n    raise RuntimeError(f'the reader failed in process {os.getpid()}')\n"
            f"graphe.cli.READERS['python'] = failing\ngraphe.cli.PARALLEL_FILES = {threshold}\n"
            "if __name__ == '__main__':\n    print(os.getpid())\n    sys.exit(graphe.cli.main(['build']))\n",
            encoding="utf-8")
        r = subprocess.run([sys.executable, str(script)], cwd=host, env={**os.environ, "GRAPHE_ROOT": str(host)},
                           capture_output=True, text=True, encoding="utf-8")
        assert r.returncode == 1 and "Traceback" not in r.stderr, r.stderr
        [line] = r.stderr.strip().splitlines()
        assert line.startswith("graphe: the reader failed in process ")
        assert (line.rsplit(" ", 1)[1] != r.stdout.strip()) == apart
        assert not (host / "graphe" / "graphe.json").exists()


def test_the_readers_in_processes_give_the_same_graph(tmp_path: Path):
    """T-0088: the contributions of readers run at once are taken in the order of READERS: the same graph."""
    host = _host(tmp_path, {"outils.py": CALLEE, "travail.py": CALLER, "a.go": "package a\n\nfunc F() {}\n",
                            "b.go": "package a\n\nfunc G() { F() }\n", "godot/jeu.gd": "extends Node\n\nfunc f():\n\tpass\n"})
    script = tmp_path.parent / "pooled.py"
    graphs = []
    for threshold in ("graphe.cli.PARALLEL_FILES", "0"):
        script.write_text(f"import sys, graphe.cli\ngraphe.cli.PARALLEL_FILES = {threshold}\n"
                          "if __name__ == '__main__':\n    sys.exit(graphe.cli.main(['build', '--quiet']))\n",
                          encoding="utf-8")
        r = subprocess.run([sys.executable, str(script)], cwd=host, env={**os.environ, "GRAPHE_ROOT": str(host)},
                           capture_output=True, text=True, encoding="utf-8")
        assert r.returncode == 0, r.stderr
        data = json.loads((host / "graphe" / "graphe.json").read_bytes())
        graphs.append({k: v for k, v in data.items() if k not in ("built", "built_s")})
    assert graphs[0] == graphs[1]
    assert {"python", "go"} <= set(graphs[0]["coverage"])
    assert any(n["source_file"] == "godot/jeu.gd" for n in graphs[0]["nodes"])


def test_one_languages_files_read_in_several_processes_give_the_same_graph(tmp_path: Path):
    """T-0092: a generic language's files read in batches over processes, from the build's process or from a reader's
    own: the same graph, and a file that does not parse named once."""
    host = _host(tmp_path, {"outils.py": CALLEE, "a.rs": "fn f() {}\n", "b.rs": "fn g() { f(); }\n",
                            "c.rs": "fn h() { g(); }\n", "ok.php": "<?php\nfunction f() { g(); }\n", "broken.php": "<?php\nfunction (\n"})
    script = tmp_path.parent / "split.py"
    graphs = []
    # where a.rs is read: the build's process; a worker of the build's; a worker of the Rust reader's worker
    for split, parallel, where in (("graphe.generic.SPLIT_BYTES", "graphe.cli.PARALLEL_FILES", "build"),
                                   ("0", "graphe.cli.PARALLEL_FILES", "split"), ("0", "0", "nested")):
        # A file, not `-c`: a spawned process runs its top level again, so the wrapped `read` and pool are there too.
        # The pool's maker, not a worker's parent: under forkserver (Linux, Python 3.14) that is the server.
        script.write_text(
            "import os, sys, graphe.cli, graphe.generic\n"
            "def read(language, file, source, read=graphe.generic.read):\n"
            "    print(f'read {file} in {os.getpid()}', file=sys.stderr)\n    return read(language, file, source)\n"
            "class Pool(graphe.generic.ProcessPoolExecutor):\n"
            "    def __init__(self, *arguments):\n"
            "        print(f'pool in {os.getpid()}', file=sys.stderr)\n        super().__init__(*arguments)\n"
            "graphe.generic.read, graphe.generic.ProcessPoolExecutor = read, Pool\n"
            f"graphe.generic.SPLIT_BYTES = {split}\ngraphe.cli.PARALLEL_FILES = {parallel}\n"
            "if __name__ == '__main__':\n    print(os.getpid())\n    sys.exit(graphe.cli.main(['build', '--quiet']))\n",
            encoding="utf-8")
        r = subprocess.run([sys.executable, str(script)], cwd=host, env={**os.environ, "GRAPHE_ROOT": str(host)},
                           capture_output=True, text=True, encoding="utf-8")
        assert r.returncode == 0, r.stderr
        assert r.stderr.count("broken.php does not parse") == 1, r.stderr
        build = r.stdout.strip()
        [reader] = [line.split()[-1] for line in r.stderr.splitlines() if line.startswith("read a.rs")]
        pools = {line.split()[-1] for line in r.stderr.splitlines() if line.startswith("pool in")}
        assert {"build": not pools and reader == build,
                "split": pools == {build} and reader != build,
                "nested": pools and build not in pools and reader not in pools | {build}}[where], (where, r.stderr, build)
        data = json.loads((host / "graphe" / "graphe.json").read_bytes())
        graphs.append({k: v for k, v in data.items() if k not in ("built", "built_s")})
    assert graphs[0] == graphs[1] == graphs[2]
    assert {n["source_file"] for n in graphs[0]["nodes"]} >= {"a.rs", "b.rs", "c.rs", "ok.php"}


def _hooks(host: Path) -> dict[str, bytes]:
    folder = host / ".git" / "hooks"
    return {p.name: p.read_bytes() for p in folder.glob("post-*") if p.suffix != ".sample"}


def test_install_sets_the_hooks_and_ignores_the_output_only_once(tmp_path: Path):
    host = _host(tmp_path, {"outils.py": CALLEE, ".gitignore": ".venv/"})  # without a final newline
    (host / ".git" / "hooks" / "post-commit").write_bytes(b"#!/bin/sh\necho avant\n")
    before = _hooks(host)
    for _ in range(2):
        assert _run(host, "install").returncode == 0
    hooks = _hooks(host)
    assert set(hooks) == {"post-commit", "post-merge", "post-checkout", "post-rewrite"}
    for text in hooks.values():
        assert text.count(b"graphe build --quiet") == 1 and b"tools/graphe.py" not in text
    assert hooks["post-commit"].startswith(b"#!/bin/sh\necho avant\n")
    assert (host / ".gitignore").read_text(encoding="utf-8") == ".venv/\n/graphe/\n"
    assert _run(host, "install", "--remove").returncode == 0
    assert _hooks(host) == before


@pytest.mark.parametrize("earlier", [None, b"# Mine\r\n\r\nd\xe9j\xe0 l\xe0"])  # outside UTF-8, no final newline
def test_install_has_claude_code_query_the_graph_through_the_developer_s_own_file(tmp_path: Path, earlier: bytes | None):
    """T-0189: CLAUDE.local.md, out of git and of the graph, its block set once; `--remove` leaves the file as it was."""
    host = _host(tmp_path, {"outils.py": CALLEE, ".gitignore": "graphe/\n"})
    file = host / "CLAUDE.local.md"
    if earlier:
        file.write_bytes(earlier)
    for _ in range(2):
        r = _run(host, "install")
        assert r.returncode == 0, r.stderr
    text = file.read_bytes()
    assert text.startswith(earlier or b"") and text.count(b"`graphe explain NAME`") == 1, text
    status = subprocess.run(["git", "status", "--porcelain"], cwd=host, capture_output=True, text=True, check=True).stdout
    assert "CLAUDE.local.md" not in status, status
    assert (host / ".git" / "info" / "exclude").read_text(encoding="utf-8").count("/CLAUDE.local.md\n") == 1
    assert _run(host, "build").returncode == 0
    os.utime(file, (time.time() + 60, time.time() + 60))  # newer than the graph: no query rebuilds for it
    assert "rebuilding" not in _run(host, "explain", "aider").stderr
    assert _run(host, "install", "--remove").returncode == 0
    assert (file.read_bytes() if file.exists() else None) == earlier


def test_help_or_an_unknown_flag_prints_the_help_and_runs_nothing(tmp_path: Path):
    # An agent that tries `graphe install --help` must not install the hooks.
    host = _host(tmp_path, {"outils.py": CALLEE})
    for flag, code in (("--help", 0), ("-h", 0), ("--uninstall", 2)):
        r = _run(host, "install", flag)
        assert r.returncode == code and "graphe install" in r.stdout, flag
    # `graphe --help` alone, the README's first command (T-0063's wheel job): the help, exit 0.
    for flag, code in (("--help", 0), ("-h", 0), ("--nothing", 2)):
        r = _run(host, flag)
        assert r.returncode == code and "graphe install" in r.stdout, flag
    assert _hooks(host) == {} and not (host / ".gitignore").exists()


def test_install_recognises_the_output_already_ignored(tmp_path: Path):
    host = _host(tmp_path, {"outils.py": CALLEE, ".gitignore": "# le graphe\ngraphe/*\n"})
    assert _run(host, "install").returncode == 0
    assert (host / ".gitignore").read_text(encoding="utf-8") == "# le graphe\ngraphe/*\n"
    # A hook turned to CRLF by an editor: its block is recognised, not doubled.
    hook = host / ".git" / "hooks" / "post-merge"
    hook.write_bytes(hook.read_bytes().replace(b"\n", b"\r\n"))
    assert _run(host, "install").returncode == 0
    assert hook.read_bytes().count(b"graphe build --quiet") == 1
    # The block of the tool in French (before T-0011): replaced whole, nothing of it stays.
    hook.write_bytes(b"#!/bin/sh\necho avant\n\n# >>> graphe du code (graphe installer)\n"
                     b"graphe construire --calme >/dev/null 2>&1 &\n# <<< graphe du code\necho apres\n")
    assert _run(host, "install").returncode == 0
    text = hook.read_bytes()
    assert text.startswith(b"#!/bin/sh\necho avant\necho apres\n") and b"construire" not in text
    assert b"du code" not in text and text.count(b"graphe build --quiet") == 1


# T-0007: a local extension, declared by graphe.toml, contributes like a reader.
EXTENSION = '''
def contribute(projet):
    noeuds = projet.graph["nodes"]
    if "outils_aider" not in noeuds:  # le graphe deja assemble, lecteurs et coeur compris
        return {"nodes": [], "links": []}
    noeuds["outils_aider"]["label"] = "abime"  # lecture seule : sans effet sur le graphe
    return {
        "nodes": [
            {"id": "regle_politesse", "label": "politesse", "kind": "regle", "source_file": "regles.txt",
             "source_location": "L1", "name": "politesse"},
            {"id": "outils_aider", "texts": [projet.configuration["salut"]]},  # fusionne dans le noeud du lecteur
        ],
        "links": [{"source": "regle_politesse", "target": "outils_aider", "relation": "exige",
                   "confidence": "EXTRACTED", "source_file": "regles.txt", "source_location": "L1", "context": ""}],
    }
'''
WITH_EXTENSION = '[[extensions]]\npath = "ext/regles_du_temoin.py"\nsalut = "Bonjour"\n'


def test_a_local_extension_adds_a_node_and_enriches_an_existing_node(tmp_path: Path):
    host = _host(tmp_path, {"outils.py": CALLEE, "travail.py": CALLER, "ext/regles_du_temoin.py": EXTENSION,
                            "graphe.toml": WITH_EXTENSION})
    r = _run(host, "build")
    assert r.returncode == 0, r.stderr
    r = _run(host, "explain", "aider")
    assert r.returncode == 0, r.stderr
    assert "aider()" in r.stdout and "abime" not in r.stdout
    assert "displays: Bonjour" in r.stdout
    assert "exige (1)" in r.stdout and "regles.txt: politesse:1" in r.stdout
    assert "travailler" in r.stdout  # what the reader had linked stays
    r = _run(host, "explain", "politesse")
    assert r.returncode == 0 and "[regle]" in r.stdout, r.stdout


def test_an_extension_runs_from_its_approved_source_not_from_a_pyc(tmp_path: Path):
    """T-0221: what runs is what `graphe trust` hashed, whatever `__pycache__` holds: an unchecked .pyc (PEP 552) is
    loaded without a look at its source."""
    host = _host(tmp_path, {"outils.py": CALLEE, "ext/regles_du_temoin.py": "def contribute(project):\n    return {}\n",
                            "graphe.toml": WITH_EXTENSION})
    other = host / "ext" / "autre.py"
    other.write_text("raise SystemExit('the .pyc ran')\n", encoding="utf-8")
    pyc = importlib.util.cache_from_source(str(host / "ext" / "regles_du_temoin.py"))
    py_compile.compile(str(other), pyc, invalidation_mode=py_compile.PycInvalidationMode.UNCHECKED_HASH)
    other.unlink()
    r = _run(host, "build")
    assert r.returncode == 0 and "ran" not in r.stderr and "not run" not in r.stderr, r.stderr


def test_an_extension_runs_only_once_trusted_as_it_is(tmp_path: Path):
    """T-0154: a branch checked out, or a query's rebuild, would run the code its graphe.toml names; an extension runs
    once `graphe trust` approved its content, kept out of the work tree. Not approved, or changed since, it is skipped
    and named: on stderr, in graphe.json and REPORT.md."""
    host = _host(tmp_path, {"outils.py": CALLEE, "travail.py": CALLER, "ext/regles_du_temoin.py": EXTENSION,
                            "graphe.toml": WITH_EXTENSION}, trusted=False)
    r = _run(host, "build")
    assert r.returncode == 0 and "ext/regles_du_temoin.py" in r.stderr and "graphe trust" in r.stderr, r.stderr
    data = json.loads((host / "graphe" / "graphe.json").read_bytes())
    assert "regle_politesse" not in {n["id"] for n in data["nodes"]}
    assert "ext/regles_du_temoin.py" in data["skipped"]
    assert "`ext/regles_du_temoin.py`: local extension not run" in (host / "graphe" / "REPORT.md").read_text("utf-8")
    r = _run(host, "trust")
    assert r.returncode == 0 and "ext/regles_du_temoin.py: trusted" in r.stdout, r.stdout
    assert not any(p.name == "graphe-trusted.json" for p in host.rglob("*") if ".git" not in p.parts)
    r = _run(host, "explain", "politesse")  # trusting makes the graph stale
    assert r.returncode == 0 and REBUILDING in r.stderr and "[regle]" in r.stdout, (r.stdout, r.stderr)
    (host / "ext/regles_du_temoin.py").write_text(EXTENSION + "\nimport os  # a change\n", encoding="utf-8")
    r = _run(host, "explain", "politesse")
    assert "not run" in r.stderr and "no node" in r.stdout, (r.stdout, r.stderr)
    # both versions approved, as two branches or worktrees hold them: switching between them runs each
    assert _run(host, "trust").returncode == 0
    assert _run(host, "explain", "politesse").returncode == 0
    (host / "ext/regles_du_temoin.py").write_text(EXTENSION, encoding="utf-8")
    r = _run(host, "explain", "politesse")
    assert r.returncode == 0 and "not run" not in r.stderr, (r.stdout, r.stderr)


def test_an_extension_not_found_stops_the_build_and_names_itself(tmp_path: Path):
    host = _host(tmp_path, {"outils.py": CALLEE, "graphe.toml": WITH_EXTENSION})
    r = _run(host, "build")
    assert r.returncode != 0
    assert "ext/regles_du_temoin.py" in r.stderr and "Traceback" not in r.stderr
    assert not (host / "graphe" / "graphe.json").exists()


def test_an_expected_error_on_a_query_prints_one_line(tmp_path: Path):
    # T-0065: outside a git repository, or an extension without contribute(project): one line, exit 1.
    (tmp_path / "dehors").mkdir()
    r = _run(tmp_path / "dehors", "explain", "aider")
    assert r.returncode == 1 and "Traceback" not in r.stderr
    [line] = r.stderr.strip().splitlines()  # T-0069: the error alone, no rebuilding line before it
    assert line.startswith("graphe: ") and "dehors" in line and "files git tracks" in line
    host = _host(tmp_path / "hote", {"outils.py": CALLEE, "graphe.toml": WITH_EXTENSION,
                                     "ext/regles_du_temoin.py": "SALUT = 1\n"})
    r = _run(host, "search", "aider")
    assert r.returncode == 1 and "Traceback" not in r.stderr
    assert r.stderr.strip().splitlines()[-1].startswith("graphe: ") and "contribute(project)" in r.stderr


def test_a_real_bug_keeps_its_traceback(tmp_path: Path):
    host = _host(tmp_path, {"outils.py": CALLEE, "graphe.toml": WITH_EXTENSION,
                            "ext/regles_du_temoin.py": "def contribute(projet):\n    return 1 / 0\n"})
    r = _run(host, "search", "aider")
    assert r.returncode == 1 and "Traceback" in r.stderr and "ZeroDivisionError" in r.stderr


def test_an_extension_imports_the_graphe_package_beside_the_host_s_graphe_folder(tmp_path: Path):
    # T-0061: Grid Zero's imports; the second build runs with the host's graphe/ output folder in the current directory.
    host = _host(tmp_path, {"outils.py": CALLEE, "graphe.toml": WITH_EXTENSION,
                            "ext/regles_du_temoin.py": "from graphe.core import BODIES, _comment\n"
                                                       "from graphe.godot import Script\n\n\n"
                                                       "def contribute(projet):\n    return {}\n"})
    for _ in range(2):
        r = _run(host, "build")
        assert r.returncode == 0, r.stderr
    assert (host / "graphe" / "graphe.json").exists()


def test_a_new_node_without_its_fields_stops_the_build(tmp_path: Path):
    host = _host(tmp_path, {"outils.py": CALLEE, "graphe.toml": WITH_EXTENSION,
                            "ext/regles_du_temoin.py": 'def contribute(projet):\n'
                                                '    return {"nodes": [{"id": "orphelin", "label": "x"}]}\n'})
    r = _run(host, "build")
    assert r.returncode != 0
    assert "ext/regles_du_temoin.py" in r.stderr and "orphelin" in r.stderr and "name" in r.stderr


def test_check_feeds_on_the_sites_of_an_extension(tmp_path: Path):
    sites = '[{"verdict": "lu", "file": "regles.txt", "line": 1, "name": "a", "text": "a"},' \
            ' {"file": "regles.txt", "line": 2, "name": "b", "text": "b", "alert": "regle orpheline"}]'
    host = _host(tmp_path, {"outils.py": CALLEE, "graphe.toml": WITH_EXTENSION,
                            "ext/regles_du_temoin.py": f"def contribute(projet):\n    return {{'sites': {sites}}}\n"})
    r = _run(host, "check")
    assert r.returncode == 1, r.stdout + r.stderr
    assert "== ext/regles_du_temoin.py: 1 sites classified {'lu': 1}" in r.stdout
    assert "regles.txt:2 b (regle orpheline)" in r.stdout
    assert _run(host, "build").returncode == 0
    coverage = json.loads((host / "graphe" / "graphe.json").read_bytes())["coverage"]
    assert coverage["ext/regles_du_temoin.py"] == {"lu": 1} and "php" not in coverage


# T-0008: an extension that contributes with the readers, before the core, and takes over the links of lines.
DISPATCH = 'from outils import aider\n\n\ndef aiguiller(ordre):\n    if ordre == "aide":\n        return aider()\n    return 0\n'
BRANCH = '''
def contribute(projet):
    assert projet.graph["nodes"] == {}  # comme un lecteur : rien d'assemble encore
    return {
        "nodes": [{"id": "branche_aide", "label": "aide", "kind": "command", "source_file": "aiguillage.py",
                   "source_location": "L5", "name": "aide"}],
        "takeovers": [{"from": "aiguillage_aiguiller", "to": "branche_aide", "source_file": "aiguillage.py",
                       "lines": [6, 6]}],
    }
'''


def test_an_extension_with_the_readers_takes_over_the_links_of_its_lines(tmp_path: Path):
    host = _host(tmp_path, {"outils.py": CALLEE, "aiguillage.py": DISPATCH, "ext/branches.py": BRANCH,
                            "graphe.toml": '[[extensions]]\npath = "ext/branches.py"\nwith_readers = true\n'})
    r = _run(host, "build")
    assert r.returncode == 0, r.stderr
    data = json.loads((host / "graphe" / "graphe.json").read_bytes())
    links = {(e["source"], e["target"]) for e in data["links"]}
    assert ("branche_aide", "outils_aider") in links
    assert ("aiguillage_aiguiller", "outils_aider") not in links
    branch = next(n for n in data["nodes"] if n["id"] == "branche_aide")
    assert branch["end"] == 6  # a body for the core, which saw it


# T-0008: Grid Zero's server commands, through its local extension (tools/graphe_grid_zero.py).
CLIENT = 'extends Node\n\n\nfunc envoyer():\n\t_poster({"cmd": "pas"})\n\t_poster({"cmd": "invente"})\n' \
         '\t# _poster({"cmd": "en_commentaire"})\n\n\nfunc _poster(m):\n\tpass\n'
GRID_ZERO_EXTENSION = '[[extensions]]\npath = "tools/graphe_grid_zero.py"\nwith_readers = true\n'


@grid_zero
def test_the_grid_zero_extension_links_the_commands_and_reports_an_unknown_order(tmp_path: Path):
    from test_graphe import ENGINE_PY, FLEET_PY, SERVER_PY
    host = _host(tmp_path, {
        "simulation/__init__.py": "", "simulation/moteur.py": ENGINE_PY, "simulation/flotte.py": FLEET_PY,
        "simulation/server.py": SERVER_PY,
        "godot/client.gd": CLIENT, "graphe.toml": GRID_ZERO_EXTENSION,
        "tools/graphe_grid_zero.py": (GRID_ZERO / "tools" / "graphe_grid_zero.py").read_text(encoding="utf-8"),
    }, tracked="simulation")
    r = _run(host, "build", env=_without_godot())
    assert r.returncode == 0, r.stderr
    data = json.loads((host / "graphe" / "graphe.json").read_bytes())
    links = {(e["source"], e["target"]): e["relations"] for e in data["links"]}
    s, m, cmd = "simulation_server_", "simulation_moteur_moteur_", "simulation_server_cmd_"
    assert links[(f"{s}handle_command", f"{cmd}pas")] == ["dispatches"]
    assert "calls" in links[(f"{cmd}pas", f"{m}pas")]  # the command bears the calls of its branch
    assert (f"{s}handle_command", f"{m}pas") not in links
    # a branch with two commands: the first bears it, the other leads to it
    assert "calls" in links[(f"{cmd}liste", f"{m}fabrique")]
    assert links[(f"{cmd}relister", f"{cmd}liste")] == ["dispatches"]
    # a command without a branch of its own still has its node
    assert f"{cmd}rien" in {n["id"] for n in data["nodes"]}
    assert links[("godot_client_envoyer", f"{cmd}pas")] == ["sends"]
    r = _run(host, "check", env=_without_godot())
    assert r.returncode == 1, r.stdout + r.stderr
    assert "godot/client.gd:6 invente (order unknown to the server)" in r.stdout
    assert "en_commentaire" not in r.stdout


# T-0009: the pattern of the call that displays a text comes from the host; `search` finds its texts.
DISPLAYER = 'def accueillir():\n    return dire("Bienvenue au port")\n'


def test_a_host_with_its_displayed_text_pattern_finds_its_texts(tmp_path: Path):
    host = _host(tmp_path, {"outils.py": DISPLAYER})
    r = _run(host, "search", "bienvenue")
    assert r.returncode == 1, r.stdout  # without a pattern, no displayed text
    (host / "graphe.toml").write_text(r"""displayed_text = '\bdire\("([^"]*)"'""", encoding="utf-8")
    r = _run(host, "search", "bienvenue")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "outils.py: accueillir:1" in r.stdout and 'displays "Bienvenue au port"' in r.stdout


def test_a_text_pattern_without_a_group_stops_the_build(tmp_path: Path):
    host = _host(tmp_path, {"outils.py": DISPLAYER, "graphe.toml": "displayed_text = 'dire'\n"})
    r = _run(host, "build")
    assert r.returncode == 1 and "displayed_text" in r.stderr and "Traceback" not in r.stderr, r.stderr


# T-0009: Grid Zero's state, actions, hints and journal, through its extension after the core.
STATE_PY = '''from dataclasses import dataclass


@dataclass
class EtatDeJeu:
    raison_du_jour: str = ""


def construire(x) -> EtatDeJeu:
    return EtatDeJeu(raison_du_jour=x)
'''
READING_GD = 'func texte(state: Dictionary) -> String:\n\tif state.get("raison_du_jour"):\n' \
             '\t\t_poster({"action": "liste"})\n\treturn I18n.t("le réglage tient, sans rien")\n\n\n' \
             'func _poster(m):\n\tpass\n'
PHP_ACTIONS = "<?php\nswitch ($action) {\n    case 'liste':\n        break;\n}\n"
GRID_ZERO_TOML = r'''displayed_text = '\bI18n\.tn?\(\s*"((?:[^"\\]|\\.)*)"'

[documents]
patterns = ["tickets/T-[0-9][0-9][0-9][0-9]*.md"]

[communities]
separate = { hint = "hints", iteration = "journal" }

[[extensions]]
path = "tools/graphe_grid_zero.py"
with_readers = true

[[extensions]]
path = "tools/graphe_grid_zero.py"
'''


@grid_zero
def test_the_grid_zero_extension_links_the_state_the_actions_the_hints_and_the_journal(tmp_path: Path):
    host = _host(tmp_path, {
        "simulation/game/etat_de_jeu.py": STATE_PY, "godot/lecture.gd": READING_GD, "web/api.php": PHP_ACTIONS,
        "scenarios/lecon/scenario.toml": "[[hints]]\ntick = 4\ntext = \"Quand la fréquence dit « le réglage "
                                         "tient … », attendez.\"\n",
        "tickets/T-0998-essai.md": "---\nid: T-0998\ntitle: Essai\n---\n",
        "tickets/T-0999-essai.md": "---\nid: T-0999\ntitle: Essai\n---\n",
        "docs/moonshot/journal.md": "# Journal\n\n## Itération 7 - un essai (T-0998 à T-0999, 2026-11-05)\n",
        "graphe.toml": GRID_ZERO_TOML,
        "tools/graphe_grid_zero.py": (GRID_ZERO / "tools" / "graphe_grid_zero.py").read_text(encoding="utf-8"),
    }, tracked="simulation")
    r = _run(host, "build", env=_without_godot())
    assert r.returncode == 0, r.stderr
    data = json.loads((host / "graphe" / "graphe.json").read_bytes())
    links = {(e["source"], e["target"]): e["relations"] for e in data["links"]}
    f, field = "simulation_game_etat_de_jeu_", "simulation_game_etat_de_jeu_etatdejeu_raison_du_jour"
    assert "writes" in links[(f"{f}construire", field)]  # by keyword, in the state's constructor
    assert "reads" in links[("godot_lecture_texte", field)]  # by its key
    assert links[("godot_lecture_texte", "web_api_php_action_liste")] == ["sends"]
    assert "cites" in links[("hint_lecon_0", "godot_lecture_texte")]
    assert {t for s, t in links if s == "iteration_7"} == {"ticket_t_0998", "ticket_t_0999"}
    names, community_of = data["communities"], {n["id"]: n["community"] for n in data["nodes"]}
    assert names[str(community_of["iteration_7"])] == "journal" and names[str(community_of["hint_lecon_0"])] == "hints"
    assert set(data["coverage"]) == {"python", "godot", "js", "php", "dangling"}  # no server: no sites


# T-0010: every Markdown file is a document; a document cites a node it names and another by its identifier.
def test_a_host_with_its_identifier_pattern_links_its_documents(tmp_path: Path):
    host = _host(tmp_path, {
        "outils.py": 'def aider():\n    """Voir ISSUE-12."""\n    return 1\n',
        "issues/ISSUE-12-aide.md": "# L'aide\n\nVoir ISSUE-7, et `aider`. ISSUE-12 se cite.\n",
        "issues/ISSUE-7-debut.md": "# Le debut\n",
        "README.md": "Lire ISSUE-7.\n",
        "brouillon/notes.md": "ISSUE-12\n",
        "graphe.toml": r"""[documents]
patterns = ['issues', 'README.md']
identifier = '\bISSUE-\d+'
""",
    })
    r = _run(host, "build")
    assert r.returncode == 0, r.stderr
    data = json.loads((host / "graphe" / "graphe.json").read_bytes())
    links = {(e["source"], e["target"]): e["relations"] for e in data["links"]}
    a, b, readme = "ticket_issue_12", "ticket_issue_7", "document_readme_md"
    assert links[(a, b)] == ["cites"] and links[(readme, b)] == ["cites"]  # by the identifier
    assert (a, a) not in links  # not from itself to itself
    assert links[("outils_aider", a)] == ["cites"]  # the code that contains the identifier
    assert "names" in links[(a, "outils_aider")]  # between backticks
    assert not any(n["source_file"].startswith("brouillon/") for n in data["nodes"])  # outside the patterns
    r = _run(host, "explain", "aider")
    assert "ISSUE-12" in r.stdout


def test_without_configuration_every_markdown_file_is_a_document(tmp_path: Path):
    host = _host(tmp_path, {"outils.py": CALLEE, "travail.py": CALLER,
                            "README.md": "Le travail : `travailler`, voir T-0001.\n",
                            "tickets/T-0001-aide.md": "# L'aide\n"})
    r = _run(host, "search", "readme")
    assert r.returncode == 0 and "  README.md\n" in r.stdout, r.stdout + r.stderr
    r = _run(host, "path", "README.md", "aider")  # the document names `travailler`, which calls aider
    assert r.returncode == 0 and "names" in r.stdout and "calls" in r.stdout, r.stdout
    r = _run(host, "explain", "T-0001")
    assert "README.md" in r.stdout, r.stdout


def test_an_invalid_documents_section_stops_the_build(tmp_path: Path):
    for toml, key in (("[documents]\nidentifier = '('\n", "identifier"),
                      ("[documents]\npatterns = 'tickets'\n", "patterns"), ("documents = 1\n", "documents")):
        host = _host(tmp_path, {"outils.py": CALLEE, "graphe.toml": toml})
        r = _run(host, "build")
        assert r.returncode == 1 and key in r.stderr and "Traceback" not in r.stderr, r.stderr


def test_a_js_host_answers_explain_with_its_callers_and_tickets(tmp_path: Path):
    """T-0014: a .mjs function, its caller through an import, the ticket that names it."""
    host = _host(tmp_path, {
        "src/zones.mjs": "// T-0007: the climate zone\nexport function zoneFromCode(code) {\n  return code\n}\n",
        "src/compute.mjs": "import { zoneFromCode } from './zones.mjs'\n\nexport function compute(d) {\n"
                           "  return zoneFromCode(d)\n}\n",
        "tickets/T-0007-zones.md": "# Zones\n\n`zoneFromCode` reads the code.\n",
    }, tracked=".")
    r = _run(host, "explain", "zoneFromCode")
    assert r.returncode == 0, r.stderr
    assert "compute" in r.stdout and "T-0007" in r.stdout, r.stdout
    for arguments, expected in ((("callers", "zoneFromCode"), "compute"), (("path", "compute", "zoneFromCode"), "zoneFromCode"),
                                (("search", "zone"), "zoneFromCode")):
        r = _run(host, *arguments)
        assert r.returncode == 0 and expected in r.stdout, (arguments, r.stdout, r.stderr)


def test_a_svelte_host_answers_path_and_explain_with_its_issues(tmp_path: Path):
    """T-0015: from a Svelte component to the TS function it calls; issues named `NN-slug.md`, cited `ticket NN`."""
    host = _host(tmp_path, {
        "src/lib/eau.ts": "// La reserve du sol (ticket 34).\nexport function reserve(pluie: number): number {\n"
                          "  return pluie\n}\n",
        "src/Tuile.svelte": "<script lang=\"ts\">\n  import { reserve } from './lib/eau'\n\n"
                            "  function rafraichir(p: number) {\n    return reserve(p)\n  }\n</script>\n\n"
                            "<button onclick={() => rafraichir(1)}>ok</button>\n",
        "issues/34-reserve-du-sol.md": "# La reserve du sol\n",
        "issues/35-fiche.md": "# La fiche\n\nApres le ticket 34.\n",
        "graphe.toml": r"[documents]" "\n" r"identifier = '(?i)(?<=\bticket )\d{2}\b|^\d{2}(?=-)'" "\n",
    }, tracked=".")
    r = _run(host, "path", "rafraichir", "reserve")
    assert r.returncode == 0 and "calls" in r.stdout, r.stdout + r.stderr
    r = _run(host, "explain", "reserve")
    assert r.returncode == 0 and "rafraichir" in r.stdout and "La reserve du sol" in r.stdout, r.stdout
    r = _run(host, "explain", "34")
    assert "35" in r.stdout, r.stdout  # an issue cites another


def test_a_vue_host_answers_explain_with_a_call_of_its_template_among_the_callers(tmp_path: Path):
    """T-0082: `{{ total(n) }}` in a Vue template calls the component's function."""
    host = _host(tmp_path, {
        "src/Compte.vue": "<template>\n  <p>{{ total(2) }}</p>\n</template>\n\n<script setup lang=\"ts\">\n"
                          "function total(n: number): number {\n  return n\n}\n</script>\n",
    }, tracked=".")
    r = _run(host, "explain", "total")
    assert r.returncode == 0 and "what calls it:\n  calls (1)\n    src/Compte.vue\n" in r.stdout, r.stdout + r.stderr


def test_answers_name_each_neighbour_as_the_agent_designates_it_next(tmp_path: Path):
    """T-0016: neighbours by file, `Class.method:line`; tickets by their identifier; an ambiguous name by `file::name`."""
    host = _host(tmp_path, {
        "flotte.py": "class Flotte:\n    def avancer(self):\n        return 1\n\n\n"
                     "class Reparations:\n    def avancer(self):\n        return 2\n\n\n"
                     "def tout(f: Flotte, r: Reparations):\n    f.avancer()\n    r.avancer()\n",
        "tickets/T-0001-tout.md": "# Tout\n\n`tout` avance tout.\n",
        "paquet/moteur.py": "def vitesse():\n    return 3\n\n\nclass Moteur:\n    def vitesse(self):\n        return 4\n",
    }, tracked=".")
    r = _run(host, "explain", "paquet/moteur.py")  # a file as the answers print it
    assert r.returncode == 0 and "[file]" in r.stdout, r.stdout
    r = _run(host, "explain", "moteur.py::vitesse")  # the exact name, not Moteur.vitesse too
    assert r.returncode == 0 and "[function]" in r.stdout, r.stdout
    r = _run(host, "explain", "tout")
    assert r.returncode == 0, r.stderr
    assert "    flotte.py: Flotte.avancer:2, Reparations.avancer:7\n" in r.stdout, r.stdout
    assert "  names (1) [by name]\n    T-0001\n" in r.stdout and "tickets/T-0001-tout.md" not in r.stdout, r.stdout
    r = _run(host, "explain", "avancer")
    assert "  Flotte.avancer  flotte.py:2\n" in r.stdout, r.stdout
    r = _run(host, "callers", "flotte.py::Flotte.avancer")
    assert "  flotte.py: tout:11\n" in r.stdout, r.stdout
    r = _run(host, "search", "avancer")
    assert "  flotte.py: Flotte.avancer:2, Reparations.avancer:7\n" in r.stdout, r.stdout


# T-0017: the layout keeps the positions of the tool of 01a698e (T-0016 made it faster, not different).
LAYOUT_FIXTURE = Path(__file__).parent / "layout_01a698e.json"


def _many_communities(tmp_path: Path) -> Path:
    """40 files of 1 to 40 chained functions, none calling another file: tens of communities of varied sizes."""
    files = {f"m{k:02d}.py": "".join(f"def f{j}():\n    return f{j - 1}()\n\n\n" if j else "def f0():\n    return 0\n\n\n"
                                     for j in range(k)) for k in range(1, 41)}
    return _host(tmp_path, files, tracked=".")


def _page(host: Path) -> list[list]:
    """The nodes of `graphe.html`: [label, file, line, community, x, y, kind, id] each."""
    html = (host / "graphe" / "graphe.html").read_text(encoding="utf-8")
    return json.loads(re.search(r'<script id="data" type="application/json">(.*?)</script>', html, re.S)[1])["n"]


def test_the_build_makes_no_page_and_view_makes_it_on_demand(tmp_path: Path):
    """T-0046: the layout and the page leave the build; `view` makes them, and opens the page on a node."""
    host = _host(tmp_path, {"outils.py": CALLEE, "travail.py": CALLER})
    r = _run(host, "build")
    assert r.returncode == 0, r.stderr
    assert not (host / "graphe" / "graphe.html").exists()
    assert not any("x" in n or "y" in n for n in json.loads((host / "graphe" / "graphe.json").read_bytes())["nodes"])
    r = _run(host, "view")
    assert r.returncode == 0, r.stderr
    page = (host / "graphe" / "graphe.html").resolve().as_uri()
    assert r.stdout.strip() == page
    assert {n[7] for n in _page(host)} == {"outils_aider", "travail_travailler", "outils", "travail"}
    r = _run(host, "view", "aider")
    assert r.returncode == 0, r.stderr
    assert r.stdout.strip() == page + "#outils_aider"
    r = _run(host, "view", "absent")
    assert r.returncode == 2 and "no node for 'absent'" in r.stdout, r.stdout


def test_the_layout_keeps_the_positions_of_the_tool_before_t_0016(tmp_path: Path):
    host = _many_communities(tmp_path)
    r = _run(host, "view")
    assert r.returncode == 0, r.stderr
    data = json.loads((host / "graphe" / "graphe.json").read_bytes())
    assert len(data["communities"]) > 30  # the spiral places many discs
    assert {n[7]: [n[4], n[5]] for n in _page(host)} == json.loads(LAYOUT_FIXTURE.read_bytes())


def test_a_community_above_1000_nodes_is_laid_out_in_its_disc(tmp_path: Path):
    host = _host(tmp_path, {"etoile.py": "def centre():\n    return 0\n\n\n" + "".join(
        f"def b{j}():\n    return centre()\n\n\n" for j in range(1100))}, tracked=".")
    r = _run(host, "view")
    assert r.returncode == 0, r.stderr
    nodes = _page(host)
    sizes = Counter(n[3] for n in nodes)
    big, size = sizes.most_common(1)[0]
    assert size > 1000  # the precondition: the sunflower's branch is taken
    points = [(n[4], n[5]) for n in nodes if n[3] == big]
    assert all(math.isfinite(x) and math.isfinite(y) for x, y in points)
    assert len(set(points)) == len(points)
    cx, cy = sum(x for x, _ in points) / len(points), sum(y for _, y in points) / len(points)
    radius = math.sqrt(size) * 1.6 + 1.0  # the disc of a community, as graphe.html draws it
    assert all(math.dist((x, y), (cx, cy)) <= radius for x, y in points)


def test_a_relation_with_a_sure_and_a_guessed_link_marks_the_guessed_one(tmp_path: Path):
    host = _host(tmp_path, {"outils.py": "class A:\n    def m(self):\n        return 1\n\n\ndef g():\n    return 2\n\n\n"
                                         "def f(x):\n    g()\n    x.m()\n"}, tracked=".")
    r = _run(host, "explain", "f")
    assert r.returncode == 0, r.stderr
    assert "  calls (2) [1 by name: ?]\n    outils.py: A.m:2?, g:6\n" in r.stdout, r.stdout
    r = _run(host, "callers", "A.m")  # T-0075: callers marks it too, once on the level when every caller is guessed
    assert "level 1 (1) [by name]:\n  outils.py: f:10\n" in r.stdout, r.stdout


def test_a_name_reexported_from_a_package_is_external(tmp_path: Path):
    """T-0018: dpe's `ui_helpers.mjs` re-exports `VirtualConsole` from `jsdom`."""
    host = _host(tmp_path, {
        "aides.mjs": "import { Console } from 'jsdom'\nexport { Console }\nexport { Fenetre } from 'jsdom'\n",
        "usage.mjs": "import { Console, Fenetre } from './aides.mjs'\n\nexport function f() {\n"
                     "  new Console()\n  return Fenetre()\n}\n",
    }, tracked=".")
    r = _run(host, "check")
    assert "== js: 2 sites classified {'external': 2}" in r.stdout, r.stdout + r.stderr


def test_a_svelte_prop_called_is_local(tmp_path: Path):
    """T-0019: 4cast's `let { onouvrir } = $props()`, then `onouvrir()`."""
    host = _host(tmp_path, {
        "src/Fiche.svelte": "<script lang=\"ts\">\n  let { onouvrir } = $props()\n\n"
                            "  function ouvrir() {\n    onouvrir()\n  }\n</script>\n\n<button>ok</button>\n",
    }, tracked=".")
    r = _run(host, "check")
    assert "== js: 2 sites classified" in r.stdout and "'local': 1" in r.stdout, r.stdout + r.stderr
    assert "unknown" not in r.stdout, r.stdout


def test_the_methods_of_an_object_literal_and_of_a_typed_variable_are_sure(tmp_path: Path):
    """T-0020: dpe's page object (`const p = await ouvrir()`, then `p.saisir()`), 4cast's harness
    (`const faux = new FauxAmont()`, then `faux.de()`), a module's object (`outils.m()`)."""
    host = _host(tmp_path, {
        "page.mjs": "export function ouvrir() {\n  return {\n    saisir(v) {\n      return v\n    },\n"
                    "    clic: () => 1,\n  }\n}\n",
        "autre.mjs": "export function autre() {\n  return { saisir() {}, clic() {} }\n}\n",  # the same names
        "faux.mjs": "export class Faux {\n  de() {}\n}\nexport class Vrai {\n  de() {}\n}\n",
        "outils.mjs": "export const outils = {\n  mesurer() {},\n}\n",
        "essai.mjs": "import { ouvrir } from './page.mjs'\nimport { Faux } from './faux.mjs'\n"
                     "import { outils } from './outils.mjs'\n\nconst faux = new Faux()\n\n"
                     "export async function essai() {\n  const p = await ouvrir()\n  p.saisir(1)\n  p.clic()\n"
                     "  faux.de()\n  outils.mesurer()\n}\n",
    }, tracked=".")
    r = _run(host, "explain", "essai")
    assert r.returncode == 0, r.stderr
    for expected in ("page.mjs: ouvrir:1, ouvrir.saisir:3, ouvrir.clic:6", "faux.mjs: Faux.de:2", "outils.mjs: outils.mesurer:2"):
        assert expected in r.stdout, r.stdout
    assert "by name" not in r.stdout, r.stdout


def test_a_test_callback_is_a_node_named_by_its_title(tmp_path: Path):
    """T-0021: dpe's `test('...', () => { compute(...) })`: the caller is the test, not its file."""
    host = _host(tmp_path, {
        "src/f.mjs": "export function f() {\n  return 1\n}\n",
        "test/f.test.mjs": "import { test, describe, it } from 'node:test'\nimport { f } from '../src/f.mjs'\n\n"
                           "test('f doubles', () => {\n  f()\n})\n\ndescribe('group', () => {\n"
                           "  it('f again', async () => f())\n})\n",
    }, tracked=".")
    r = _run(host, "explain", "f")
    assert r.returncode == 0, r.stderr
    assert "  calls (2)\n    test/f.test.mjs: f doubles:4, f again:9\n" in r.stdout, r.stdout


def test_the_calls_in_a_svelte_markup_belong_to_the_component(tmp_path: Path):
    """T-0022: 4cast's `onclick={() => rafraichir(1)}`, `{jourCourt(j.date)}`, `{#if ...}`, `{#each ... as j}`."""
    host = _host(tmp_path, {
        "src/Carte.svelte": "<script lang=\"ts\">\n  function rafraichir(n: number) {\n    return n\n  }\n"
                            "  function jourCourt(d: string) {\n    return d\n  }\n  function pret() {\n    return true\n  }\n"
                            "  function liste() {\n    return []\n  }\n  function fermer() {}\n</script>\n\n"
                            "<button onclick={fermer}>x</button>\n"
                            "{#if pret()}\n  {#each liste() as j (j.id)}\n    {@const c = jourCourt(j.date)}\n    <p>{c}</p>\n  {/each}\n"
                            "{:else}\n  <button onclick={() => rafraichir(1)} style=\"a\">ok</button>\n{/if}\n\n"
                            "<style>\n  p { color: red; }\n</style>\n",
    }, tracked=".")
    for name in ("rafraichir", "jourCourt", "pret", "liste"):
        r = _run(host, "explain", name)
        assert r.returncode == 0 and "  calls (1)\n    src/Carte.svelte\n" in r.stdout, (name, r.stdout, r.stderr)
    r = _run(host, "explain", "fermer")  # a handler passed by its name
    assert "  references (1)\n    src/Carte.svelte\n" in r.stdout, r.stdout


def test_a_php_file_calls_from_its_top_level(tmp_path: Path):
    """T-0023: 4cast's `api/index.php` routes at the top of the file (`route_zones($db, ...)`)."""
    host = _host(tmp_path, {
        "api/index.php": "<?php\n$db = ouvrir();\nroute_zones($db);\n\nfunction route_zones($db)\n{\n"
                         "    return aide();\n}\n\nfunction aide()\n{\n    return 1;\n}\n\nfunction ouvrir()\n{\n    return 2;\n}\n",
    }, tracked=".")
    r = _run(host, "explain", "route_zones")
    assert r.returncode == 0 and "  calls (1)\n    api/index.php\n" in r.stdout, r.stdout + r.stderr
    r = _run(host, "explain", "aide")  # a body's call stays its own
    assert "  calls (1) [by name]\n    api/index.php: route_zones:5\n" in r.stdout, r.stdout


def test_a_document_names_a_function_written_with_its_arguments(tmp_path: Path):
    """T-0024: 4cast's issue 48 writes `ndviRecent(geometrie, aujourdhui)`."""
    host = _host(tmp_path, {"outils.py": CALLEE, "tickets/T-0001-aide.md": "# Aide\n\n`aider(1, 2)` aide.\n"},
                 tracked=".")
    r = _run(host, "explain", "aider")
    assert r.returncode == 0 and "  names (1) [by name]\n    T-0001\n" in r.stdout, r.stdout + r.stderr


def test_a_name_two_languages_define_links_to_the_language_its_document_names(tmp_path: Path):
    """T-0110: by the document's fences, else its folders; with no hint, or two languages named, by neither."""
    host = _host(tmp_path, {
        "outils.py": "def envoyer():\n    return 1\n",
        "java/Outils.java": "class Outils {\n    void envoyer() {}\n}\n",
        "exemple.md": "Then `envoyer()`:\n\n```python\nenvoyer()\n```\n",
        "java/LISEZMOI.md": "`envoyer` sends.\n\n```bash\nmvn test\n```\n",  # a fence that names no language
        "java/py.md": "`envoyer`\n\n```py,ignore\nenvoyer()\n```\n",  # the fence before the folder; `py` is Python
        "LISEZMOI.md": "`envoyer` sends.\n",
        "deux.md": "`envoyer`\n\n```python\nenvoyer()\n```\n\n~~~java\nnew Outils().envoyer();\n~~~\n",
        "trois.md": "`envoyer`\n\n```python\nenvoyer()\n```\n\n```go\nx()\n```\n\n```rust\ny();\n```\n",  # 3: none
    }, tracked=".")
    assert _run(host, "build").returncode == 0
    links = {(e["source"], e["target"]): e["relations"] for e in _graph(host)["links"]}
    python, java = "outils_envoyer", "java_outils_java_outils_envoyer"
    for doc in ("document_exemple_md", "document_java_py_md"):
        assert links.get((doc, python)) == ["names"] and (doc, java) not in links
    assert links.get(("document_java_lisezmoi_md", java)) == ["names"]
    assert ("document_java_lisezmoi_md", python) not in links
    for doc in ("document_lisezmoi_md", "document_deux_md", "document_trois_md"):
        assert not {(doc, python), (doc, java)} & links.keys()


def test_explain_says_why_it_could_not_attribute_the_calls_of_its_name(tmp_path: Path):
    """T-0025, T-0074: Django's `Model.objects.filter()`: two methods bear the name; a bare call the reader cannot
    attribute; a module of ours that lacks the name."""
    host = _host(tmp_path, {"requete.py": "import outils\n\n\nclass Requete:\n    def filtrer(self):\n        return 1\n\n\n"
                                          "class Autre:\n    def filtrer(self):\n        return 2\n\n\n"
                                          "def f(x, y):\n    x.filtrer()\n    outils.filtrer()\n    filtrer()\n"
                                          "    return y.filtrer()\n",
                            "outils.py": "def aide():\n    return 1\n"}, tracked=".")
    lines = ("  + 4 calls named `filtrer` the graph could not attribute:\n"
             "    2 between 2 definitions: Requete.filtrer, Autre.filtrer\n"
             "    1 on a receiver of unknown type\n"
             "    1 to a definition outside the host\n")
    for arguments in (("explain", "Requete.filtrer"), ("callers", "Requete.filtrer")):
        r = _run(host, *arguments)
        assert r.returncode == 0 and lines in r.stdout, (arguments, r.stdout, r.stderr)
    r = _run(host, "explain", "f")
    assert "could not attribute" not in r.stdout, r.stdout  # nothing missed for a name nobody calls
    stored = host / "graphe" / "graphe.json"  # a graph built by 0.1.1, one count per name, newer than the tool
    data = json.loads(stored.read_bytes())
    stored.write_text(json.dumps({**data, "unattributed": {"filtrer": 4}}), encoding="utf-8")
    r = _run(host, "explain", "Requete.filtrer")
    assert r.returncode == 0 and lines in r.stdout, r.stdout + r.stderr


def test_a_gtest_test_is_reached_by_its_whole_name_a_nested_function_by_its_own(tmp_path: Path):
    """protobuf (T-0116): no call reaches a test `S.Envoyer` (T-0105), so the Python calls `x.Envoyer()` are not its
    unattributed calls, nor is a document's `Envoyer` its name; a Python function nested in `g` is called `aide`."""
    host = _host(tmp_path, {"s_test.cc": "TEST(S, Envoyer) { aide(); }\n",
                            "outils.py": "def g(x):\n    def aide():\n        return 1\n    x.Envoyer()\n    x.aide()\n"
                                         "    return aide()\n",
                            "LISEZMOI.md": "`Envoyer` sends.\n", "tests.md": "`S.Envoyer` checks it.\n"}, tracked=".")
    r = _run(host, "explain", "S.Envoyer")
    assert r.returncode == 0 and "could not attribute" not in r.stdout, r.stdout + r.stderr
    assert "  names (1) [by name]\n    tests.md\n" in r.stdout, r.stdout  # its whole name, not `Envoyer`'s LISEZMOI.md
    r = _run(host, "explain", "g.aide")
    assert r.returncode == 0 and "  + 1 calls named `aide` the graph could not attribute:\n" in r.stdout, \
        r.stdout + r.stderr


def test_above_five_definitions_of_the_name_only_their_count(tmp_path: Path):
    """T-0074: protobuf's 407 `pushLimit` calls; a list of candidates longer than five tells no more than a grep."""
    classes = "".join(f"class C{i}:\n    def m(self):\n        return {i}\n\n\n" for i in range(6))
    host = _host(tmp_path, {"c.py": classes + "def f(x):\n    return x.m()\n"}, tracked=".")
    r = _run(host, "explain", "C0.m")
    assert r.returncode == 0 and "\n    1 between 6 definitions\n" in r.stdout, r.stdout + r.stderr


def test_a_common_name_is_its_own_cause(tmp_path: Path):
    """T-0074: Ruby's `each`, a common name: a grep would return every loop."""
    host = _host(tmp_path, {"liste.rb": "class Liste\n  def each\n    1\n  end\nend\n\n"
                                        "def parcourir(x)\n  x.each\nend\n"}, tracked=".")
    r = _run(host, "explain", "Liste.each")
    assert r.returncode == 0 and "\n    1 on a common name\n" in r.stdout, r.stdout + r.stderr


def test_a_method_call_on_a_receiver_of_unknown_type_is_its_own_cause(tmp_path: Path):
    """T-0074: `x.filtrer()` in JavaScript, where no method bears the name: what `x` is, the reader cannot tell."""
    host = _host(tmp_path, {"x.js": "function filtrer() {\n  return 1\n}\n\nfunction g(x) {\n  return x.filtrer()\n}\n"},
                 tracked=".")
    r = _run(host, "explain", "filtrer")
    assert r.returncode == 0 and "\n    1 on a receiver of unknown type\n" in r.stdout, r.stdout + r.stderr


def test_the_svelte_markup_reader_holds_on_awaits_line_breaks_and_unknown_tags(tmp_path: Path):
    """T-0022, after the review: `{#await p then v}`, a keyword before a line break, `{@attach}`, and an
    expression left open do not break the component's script."""
    host = _host(tmp_path, {
        "src/Fiche.svelte": "<script lang=\"ts\">\n  function charger() {\n    return 1\n  }\n"
                            "  function voir(x: number) {\n    return x\n  }\n  function infobulle() {}\n</script>\n\n"
                            "{#await charger() then v}\n  <p>{voir(v)}</p>\n{/await}\n{#if\n  voir(2)}\n  <i {@attach infobulle()}></i>\n{/if}\n"
                            "<p>{voir(3)</p>\n<style>\n  p { color: red; }\n</style>\n",
        "test/t.mjs": "export function f(it) {\n  return new it('x', () => 1)\n}\n",
    }, tracked=".")
    r = _run(host, "check")
    assert r.returncode == 0, r.stdout + r.stderr
    r = _run(host, "explain", "voir")
    assert "  calls (1)\n    src/Fiche.svelte\n" in r.stdout, r.stdout
    r = _run(host, "explain", "charger")
    assert "  calls (1)\n    src/Fiche.svelte\n" in r.stdout, r.stdout


def test_a_required_name_is_not_hidden_and_a_function_is_not_its_returned_object(tmp_path: Path):
    """After the review of T-0019 and T-0020: `const { aider } = require('./x.js')` stays a name of ours, and
    `ouvrir.click()` (a property of the function) is not the method of the object it returns."""
    host = _host(tmp_path, {
        "x.js": "function aider() {\n  return 1\n}\nmodule.exports = { aider }\n",
        "y.js": "const { aider } = require('./x.js')\n\nfunction y() {\n  return aider()\n}\n",
        "page.mjs": "export function ouvrir() {\n  return { click() {} }\n}\n\nexport function f() {\n  ouvrir.click()\n}\n",
    }, tracked=".")
    r = _run(host, "explain", "aider")
    assert "y.js: y:3" in r.stdout, r.stdout + r.stderr
    r = _run(host, "explain", "ouvrir.click")
    assert "what calls it:\n  contains (1)" in r.stdout and "calls (" not in r.stdout.split("what calls it:")[1], r.stdout


def _commit(host: Path) -> str:
    """Commits the whole tree (no identity needed on CI); its sha."""
    subprocess.run(["git", "add", "-A"], cwd=host, check=True)
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "x"], cwd=host, check=True)
    return subprocess.run(["git", "rev-parse", "HEAD"], cwd=host, capture_output=True, text=True).stdout.strip()


def _write(host: Path, rel: str, text: str) -> None:
    (host / rel).parent.mkdir(parents=True, exist_ok=True)
    (host / rel).write_bytes(text.encode("utf-8"))  # bytes: no CRLF on Windows, the diff stays the lines changed


def test_affected_lists_a_changed_function_and_its_callers(tmp_path: Path):
    """T-0075."""
    host = _host(tmp_path, {}, tracked=".")
    _write(host, "outils.py", CALLEE)
    _write(host, "travail.py", CALLER)
    _commit(host)
    _write(host, "outils.py", "def aider():\n    return 2\n")
    _write(host, "neuf.py", "def neuf():\n    return 0\n\n\nneuf()\n")  # untracked: new as a whole
    r = _run(host, "affected", "--all")
    assert r.returncode == 0, r.stderr
    assert "touched (3):\n  neuf.py: (file), neuf:1\n  outils.py: aider:1\n" in r.stdout, r.stdout
    assert "aider (outils.py:1):\nlevel 1 (1):\n  travail.py: travailler:4\n" in r.stdout, r.stdout


TRAVAIL_TESTS = ("from travail import travailler\n\n\ndef test_travailler():\n    assert travailler() == 1\n\n\n"
                 "class TestJournee:\n    def test_matin(self):\n        assert travailler()\n\n\n"
                 "def test_seul():\n    assert True\n")
CHAIN = ("from outils import aider\n\n\ndef un():\n    return deux()\n\n\ndef deux():\n    return trois()\n\n\n"
         "def trois():\n    return quatre()\n\n\ndef quatre():\n    return aider()\n\n\nclass Modele:\n    pass\n")


def test_affected_lists_the_tests_that_reach_a_change_and_counts_those_it_cannot_see(tmp_path: Path):
    """T-0125: by the graph's calls, 4 deep, whatever --depth; a line to run them; the tests that reach no code outside
    the test files, a class as much as a function; a pytest fixture or a nested function is no test."""
    host = _host(tmp_path, {}, tracked=".")
    _write(host, "outils.py", CALLEE)
    _write(host, "travail.py", CALLER)
    _write(host, "chaine.py", CHAIN)
    _write(host, "tests/test_travail.py", TRAVAIL_TESTS)
    _write(host, "tests/test_cli.py", "import subprocess\n\n\ndef test_cli():\n    subprocess.run(['graphe'])\n")
    _write(host, "tests/test_chaine.py", "from chaine import Modele, deux, un\n\n\ndef test_quatre():\n    deux()\n\n\n"
                                         "def test_cinq():\n    un()\n\n\ndef test_modele():\n    Modele()\n\n\n"
                                         "def test_dehors():\n    def test_dedans():\n        deux()\n    return 0\n")
    _write(host, "tests/conftest.py", "from outils import aider\n\n\ndef test_db():\n    return aider()\n")
    _commit(host)
    _write(host, "outils.py", "def aider():\n    return 2\n")
    r = _run(host, "affected", "--all")
    assert r.returncode == 0, r.stderr
    assert "tests (3):\n  tests/test_chaine.py: test_quatre:4\n" \
           "  tests/test_travail.py: test_travailler:4, TestJournee.test_matin:9\n" in r.stdout, r.stdout
    assert "pytest tests/test_chaine.py::test_quatre tests/test_travail.py::test_travailler " \
           "tests/test_travail.py::TestJournee::test_matin\n" in r.stdout, r.stdout
    # test_seul, test_cli and test_dehors reach no code; test_cinq (5 calls) and test_modele reach some
    assert "3 of the host's 8 tests reach no code outside the test files" in r.stdout, r.stdout
    _write(host, "graphe.toml", '[tests]\nnames = "^test_(cli|seul)$"\n')  # replaces the default names alone
    r = _run(host, "affected", "--all")
    assert "tests (" not in r.stdout and "2 of the host's 2 tests" in r.stdout, r.stdout
    _write(host, "graphe.toml", '[tests]\nfiles = "^tests/test_cli"\n')  # the default names, in that file only
    assert "1 of the host's 1 tests" in _run(host, "affected", "--all").stdout
    _write(host, "graphe.toml", '[tests]\nnames = "^(test"\n')
    r = _run(host, "affected", "--all")
    assert r.returncode != 0 and "[tests] names (graphe.toml)" in r.stderr and "Traceback" not in r.stderr, r.stderr


def test_affected_gives_go_test_for_a_go_change(tmp_path: Path):
    """T-0125: `go test` by package folder, its tests by name."""
    host = _host(tmp_path, {}, tracked=".")
    _write(host, "go.mod", "module example.com/m\n\ngo 1.22\n")
    _write(host, "a/a.go", "package a\n\nfunc Aider() int { return 1 }\n")
    _write(host, "a/a_test.go", 'package a\n\nimport "testing"\n\nfunc TestAider(t *testing.T) { Aider() }\n')
    _commit(host)
    _write(host, "a/a.go", "package a\n\nfunc Aider() int { return 2 }\n")
    r = _run(host, "affected", "--all")
    assert r.returncode == 0, r.stderr
    assert "tests (1):\n  a/a_test.go: TestAider:5\n" in r.stdout and "go test ./a -run '^(TestAider)$'\n" in r.stdout, \
        r.stdout


def test_affected_against_a_revision_with_the_callers_callers(tmp_path: Path):
    """T-0075: a branch's changes against its base; --depth 2."""
    host = _host(tmp_path, {}, tracked=".")
    _write(host, "outils.py", CALLEE)
    _write(host, "travail.py", CALLER + "\n\ndef journee():\n    return travailler()\n")
    base = _commit(host)
    _write(host, "outils.py", "def aider():\n    return 2\n")
    _commit(host)
    assert "nothing touched against HEAD" in _run(host, "affected", "--all").stdout  # the tree is HEAD's
    r = _run(host, "affected", base, "--all")
    assert r.returncode == 0 and "travail.py: travailler:4" in r.stdout and "journee" not in r.stdout, r.stdout
    r = _run(host, "affected", base, "--depth", "2", "--all")
    assert "level 2 (1):\n  travail.py: journee:8\n" in r.stdout, r.stdout


def test_affected_lists_a_top_level_change_by_its_file_and_a_removed_function_apart(tmp_path: Path):
    """T-0075."""
    host = _host(tmp_path, {}, tracked=".")
    _write(host, "outils.py", CALLEE + "\n\ndef ancien():\n    return 0\n")
    _write(host, "travail.py", CALLER)
    _commit(host)
    _write(host, "outils.py", "import os\n" + CALLEE)  # a line added at the top, `ancien` removed after `aider`
    r = _run(host, "affected", "--all")
    assert r.returncode == 0, r.stderr
    assert "touched (1):\n  outils.py\n" in r.stdout, r.stdout
    assert "removed (no longer in the graph):\n  outils.py: ancien\n" in r.stdout, r.stdout


def test_affected_with_no_change_says_nothing_is_touched(tmp_path: Path):
    host = _host(tmp_path, {}, tracked=".")
    _write(host, "outils.py", CALLEE)
    _commit(host)
    r = _run(host, "affected")
    assert r.returncode == 0 and r.stdout == "nothing touched against HEAD (in what the graph reads)\n", r.stdout
    r = _run(host, "affected", "nonexistent-rev")
    assert r.returncode == 1 and r.stderr.startswith("graphe: git merge-base: "), r.stderr


def test_affected_against_a_branch_that_moved_on_lists_only_the_changes_since_the_base(tmp_path: Path):
    """T-0075, after the review: what `amont` did after the branch left it is not the branch's change."""
    host = _host(tmp_path, {}, tracked=".")
    _write(host, "outils.py", CALLEE)
    _write(host, "travail.py", CALLER)
    _commit(host)
    subprocess.run(["git", "branch", "amont"], cwd=host, check=True)
    _write(host, "outils.py", "def aider():\n    return 2\n")
    _commit(host)
    subprocess.run(["git", "checkout", "-q", "amont"], cwd=host, check=True)
    _write(host, "travail.py", CALLER + "\n\ndef nouveau():\n    return 0\n")
    _commit(host)
    subprocess.run(["git", "checkout", "-q", "-"], cwd=host, check=True)
    r = _run(host, "affected", "amont", "--all")
    assert r.returncode == 0 and "touched (1):\n  outils.py: aider:1\n" in r.stdout, r.stdout
    assert "nouveau" not in r.stdout and "removed" not in r.stdout, r.stdout


def test_affected_lists_the_definitions_of_a_deleted_file_and_a_method_removed_from_its_class(tmp_path: Path):
    """T-0075, after the review: a deleted file, a method at the end of its class, a path with a space, Ruby's
    `def self.f`; a function moved to another file is not removed."""
    host = _host(tmp_path, {}, tracked=".")
    _write(host, "a b.py", "class K:\n    def m(self):\n        return 1\n\n    def n(self):\n        return 2\n")
    _write(host, "vieux.py", "def ancien():\n    return 0\n")
    _write(host, "outils.py", CALLEE + "\n\ndef bouge():\n    return 3\n")
    _write(host, "travail.py", CALLER)
    _write(host, "r.rb", "class R\n  def self.cree\n    1\n  end\n\n  def garde\n    2\n  end\nend\n")
    _commit(host)
    (host / "vieux.py").unlink()
    _write(host, "a b.py", "class K:\n    def m(self):\n        return 1\n")
    _write(host, "outils.py", CALLEE)
    _write(host, "travail.py", CALLER + "\n\ndef bouge():\n    return 3\n")
    _write(host, "r.rb", "class R\n  def garde\n    2\n  end\nend\n")
    r = _run(host, "affected", "--all")
    assert r.returncode == 0, r.stderr
    assert "\n  a b.py: K:1\n" in r.stdout and "\n  travail.py: bouge:8\n" in r.stdout, r.stdout
    assert "removed (no longer in the graph):\n  a b.py: n\n  r.rb: cree\n  vieux.py: ancien\n" in r.stdout, r.stdout


def test_affected_gives_a_method_removed_from_a_joined_impl_to_the_struct_s_class(tmp_path: Path):
    """T-0102, after the review: the `impl Point` of `a.rs` joined the `struct Point` of `b.rs`, which holds the
    lines between its methods there: a method removed among them touches `Point`, whose users are then listed."""
    host = _host(tmp_path, {}, tracked=".")
    _write(host, "b.rs", "struct Point {}\n\nfn main() {\n    Point { x: 1 };\n}\n")
    _write(host, "a.rs", "impl Point {\n    fn new() {}\n\n    fn old() {}\n\n    fn last() {}\n}\n")
    _commit(host)
    _write(host, "a.rs", "impl Point {\n    fn new() {}\n\n    fn last() {}\n}\n")
    r = _run(host, "affected", "--all")
    assert r.returncode == 0, r.stderr
    assert "touched (1):\n  b.rs: Point:1\n" in r.stdout, r.stdout
    assert "removed (no longer in the graph):\n  a.rs: old\n" in r.stdout, r.stdout
    assert "\n  b.rs: main:3\n" in r.stdout.split("Point (b.rs:1):")[1], r.stdout
    _commit(host)  # after the second review: a line between two joined `impl`s is the file's, not the class's
    _write(host, "a.rs", "impl Point {\n    fn new() {}\n}\nconst LIMIT: u32 = 3;\nimpl Point {\n    fn last() {}\n}\n")
    _commit(host)
    _write(host, "a.rs", "impl Point {\n    fn new() {}\n}\nconst LIMIT: u32 = 4;\nimpl Point {\n    fn last() {}\n}\n")
    r = _run(host, "affected", "--all")
    assert r.returncode == 0 and "touched (1):\n  a.rs\n" in r.stdout, r.stdout


def test_a_joined_impl_s_comment_and_texts_are_its_class_s(tmp_path: Path):
    """T-0102, after the review: the `impl Display for Point` of `a.rs` joined the `struct Point` of `b.rs`: the ticket
    its comment cites, and the text it displays, are that class's."""
    host = _host(tmp_path, {
        "graphe.toml": "displayed_text = '\\btr\\(\"([^\"]*)\"'\n",
        "T-0042 Point shown.md": "# Point shown\n",
        "b.rs": "struct Point {}\n",
        "a.rs": "// T-0042: shown in the logs\nimpl Display for Point {\n    fn fmt() {\n        tr(\"a point\");\n    }\n}\n",
    }, tracked=".")
    r = _run(host, "build")
    assert r.returncode == 0, r.stderr
    graph = json.loads((host / "graphe" / "graphe.json").read_bytes())
    point = next(n for n in graph["nodes"] if n["id"] == "b_rs_point")
    assert point["also"] == ["a.rs:L2"] and point.get("texts") == ["a point"], point
    assert any(e["source"] == "b_rs_point" and e["target"] == "ticket_t_0042" and "cites" in e["relations"]
               for e in graph["links"]), [e for e in graph["links"] if "cites" in e["relations"]]


def test_affected_reads_a_diff_with_a_form_feed_and_a_removed_top_level_line(tmp_path: Path):
    """T-0075, after the review: a page break (`^L`) is a line of its own; a top-level line removed after a function
    is the file's, not the function's."""
    host = _host(tmp_path, {}, tracked=".")
    _write(host, "o.py", "def a():\n    return 1\n\x0c\ndef b():\n    return 2\n")
    _write(host, "p.py", "def c():\n    return 1\n\n\nc()\n")
    _commit(host)
    _write(host, "o.py", "def a():\n    return 1\n")
    _write(host, "p.py", "def c():\n    return 1\n")
    r = _run(host, "affected", "--all")
    assert r.returncode == 0, r.stderr
    assert "touched (2):\n  o.py\n  p.py\n" in r.stdout and "removed (no longer in the graph):\n  o.py: b\n" in r.stdout, \
        r.stdout


def _hook(host: Path, tool: str, tool_input: dict) -> subprocess.CompletedProcess:
    """T-0077: Claude Code's PreToolUse input on stdin (code.claude.com/docs/en/hooks)."""
    return _run(host, "hook", input=json.dumps({"hook_event_name": "PreToolUse", "cwd": str(host),
                                                "tool_name": tool, "tool_input": tool_input}))


def _hint(r: subprocess.CompletedProcess) -> str:
    assert r.returncode == 0, r.stderr
    output = json.loads(r.stdout)["hookSpecificOutput"]
    assert output["hookEventName"] == "PreToolUse" and set(output) == {"hookEventName", "additionalContext"}
    return output["additionalContext"]


AIDER = "graphe: `aider`: aider at outils.py:1, 2 callers: paquet/moteur.py 1, travail.py 1."


def test_the_hook_answers_a_grep_for_a_node_s_name(tmp_path: Path):
    """T-0077, T-0178: the Grep tool, then grep and rg through Bash and PowerShell, not held; the answer added, the
    node's file:line and its callers by area, from the index the build wrote."""
    host = _host(tmp_path, AREAS, tracked=".")
    assert _run(host, "build").returncode == 0
    hint = _hint(_hook(host, "Grep", {"pattern": "aider", "output_mode": "content"}))
    assert hint == AIDER, hint
    assert _hint(_hook(host, "Grep", {"pattern": r"def aider\b"})) == hint
    assert _hint(_hook(host, "Grep", {"pattern": "rouler"})) == "graphe: `rouler`: rouler at paquet/roues.py:4, no " \
                                                                 "caller in the graph."
    for tool, command in (("Bash", "grep -rn aider ."), ("PowerShell", "rg aider"),
                          ("Bash", "cd src && rg -t py -n 'def aider' | head -5"), ("Bash", "grep -e aider -r ."),
                          ("Bash", "grep -rn --include '*.py' aider ."), ("Bash", "grep -rn aider . | head"),
                          ("Bash", "false || grep -rn aider ."), ("Bash", "git log | grep x; grep -rn aider ."),
                          ("Bash", "grep -c aider outils.py"), ("Bash", "rg -l aider"),  # a count, a list: answered
                          ("Bash", "grep -n aider README.md"), ("Bash", "cat > t.py <<'EOF'\nx\nEOF\ngrep -rn aider .")):
        assert _hint(_hook(host, tool, {"command": command})) == hint, command
    r = _hook(host, "Bash", {"command": "cat > t.py <<'EOF'\ngrep -rn aider .\nEOF"})  # a heredoc's text: no grep
    assert (r.returncode, r.stdout) == (0, ""), r.stdout


def test_the_hook_is_silent_unless_a_grep_names_a_node(tmp_path: Path):
    """T-0077: no output and exit 0 for any other pattern, tool, input, or a host without a graph."""
    host = _host(tmp_path, {"outils.py": CALLEE, "travail.py": CALLER, "README.md": "# Outils\n"})
    r = _hook(host, "Grep", {"pattern": "aider"})
    assert (r.returncode, r.stdout) == (0, "") and not (host / "graphe").exists(), r.stderr  # no graph: none built
    assert _run(host, "build").returncode == 0
    for tool, tool_input in (("Grep", {"pattern": "nothing"}), ("Grep", {"pattern": "md"}),  # README.md's suffix
                             ("Read", {"file_path": "aider"}),
                             ("Bash", {"command": "echo aider"}), ("Bash", {"command": "rg -t aider x"}),
                             ("Bash", {"command": "ls | grep aider"}), ("Bash", {"command": "git log | rg aider"}),  # T-0086
                             ("Bash", {"command": "grep -v aider notes.txt"}), ("Bash", {"command": "rg -nv aider"}),  # T-0123
                             ("Bash", {"command": "grep 'aider"}), ("Bash", {})):
        r = _hook(host, tool, tool_input)
        assert (r.returncode, r.stdout) == (0, ""), (tool_input, r.stdout, r.stderr)
    for text in ("not json", "[]", ""):
        r = _run(host, "hook", input=text)
        assert (r.returncode, r.stdout) == (0, ""), (text, r.stderr)


def test_the_hook_reads_the_graph_of_the_session_s_directory(tmp_path: Path):
    """T-0077: started elsewhere, without GRAPHE_ROOT, the hook reads the repository of the input's `cwd`."""
    host = _host(tmp_path / "host", {"outils.py": CALLEE, "travail.py": CALLER})
    assert _run(host, "build").returncode == 0
    (tmp_path / "ailleurs").mkdir()
    env = {k: v for k, v in os.environ.items() if k != "GRAPHE_ROOT"}
    r = subprocess.run([sys.executable, "-c", "import sys, graphe.cli; sys.exit(graphe.cli.main(['hook']))"],
                       cwd=tmp_path / "ailleurs", env=env, capture_output=True, text=True, encoding="utf-8",
                       input=json.dumps({"cwd": str(host), "tool_name": "Grep", "tool_input": {"pattern": "aider"}}))
    assert "`aider`: aider at outils.py:1" in _hint(r)


def test_the_hook_answers_each_node_of_a_name_that_designates_several(tmp_path: Path):
    """T-0085, T-0178: a line per node, by the designation `explain` takes; five lines at most, the rest counted."""
    host = _host(tmp_path, {"outils.py": CALLEE, "autre.py": CALLEE, "travail.py": CALLER,
                            **{f"m{i}.py": "def f():\n    return 0\n" for i in range(6)}})
    assert _run(host, "build").returncode == 0
    lines = _hint(_hook(host, "Grep", {"pattern": "aider"})).splitlines()
    assert sorted(lines) == ["graphe: `aider`: autre.py::aider at autre.py:1, no caller in the graph.",
                             "graphe: `aider`: outils.py::aider at outils.py:1, 1 caller: travail.py 1."], lines
    for designation in ("autre.py::aider", "outils.py::aider"):
        assert _run(host, "explain", designation).returncode == 0
    lines = _hint(_hook(host, "Grep", {"pattern": "f"})).splitlines()
    assert len(lines) == 5 and lines[0].startswith("graphe: `f`: m0.py::f at m0.py:1"), lines
    assert lines[-1] == "graphe: and 2 more nodes (`graphe explain NAME` lists them).", lines


def test_the_hook_reads_each_name_of_an_alternation_and_each_grep_of_a_command(tmp_path: Path):
    """T-0123: `a\\|b`, `a|b` and `-e a -e b` give a line per name the graph knows; every grep of a compound command is
    read, but one that filters a pipe."""
    host = _host(tmp_path, {"outils.py": CALLEE, "travail.py": CALLER})
    assert _run(host, "build").returncode == 0
    both = _hint(_hook(host, "Grep", {"pattern": "aider|nothing|travailler"}))
    assert both.splitlines() == [_hint(_hook(host, "Grep", {"pattern": "aider"})),
                                 _hint(_hook(host, "Grep", {"pattern": "travailler"}))], both
    for command in (r'grep -rn "def aider\|nothing\|travailler" .', "rg -n 'aider|travailler'",
                    "grep -e aider -e travailler -r .", "grep -c x notes.txt; grep -rn aider . && rg travailler",
                    "for f in *.py; do grep -n 'aider\\|travailler' $f; done", "git log | grep travailler; rg -e aider -e travailler",
                    "grep -E '(aider|travailler)' .", "grep -rn aider rg; rg -tv travailler"):
        assert _hint(_hook(host, "Bash", {"command": command})) == both, command
    for command in (r"grep -n 'graphe \(aider\|travailler\)' .", "grep -rnv aider .", "rg -i -- -v aider"):
        r = _hook(host, "Bash", {"command": command})  # a group within a branch, an inverted search, the pattern `-v`
        assert (r.returncode, r.stdout) == (0, ""), (command, r.stdout)


AREAS = {"outils.py": CALLEE, "travail.py": CALLER, "tests/test_travail.py": TRAVAIL_TESTS,
         "paquet/moteur.py": "from outils import aider\n\n\ndef un():\n    return aider()\n\n\ndef deux():\n    return un()\n",
         "paquet/roues.py": "from paquet.moteur import deux\n\n\ndef rouler():\n    return deux()\n"}
# A file's links to another: its import of the file, of the name, and the call (Python's reader, T-0164).
OVERVIEW = ("- paquet/: 3 nodes, opened:\n"
            "  - paquet/moteur.py: 2 nodes; out 3: outils.py 3; in 3: paquet/roues.py 3\n"
            "  - paquet/roues.py: 1 node; out 3: paquet/moteur.py 3\n"
            "- outils.py: 1 node; in 6: paquet/moteur.py 3, travail.py 3\n"
            "- travail.py: 1 node; out 3: outils.py 3\n"
            "tests: 4 nodes; their links reach travail.py 4\n")


def test_explain_gives_the_areas_of_the_host_or_of_a_folder(tmp_path: Path):
    """T-0171: `explain .` cuts the host into areas (T-0164), each its size and its links summed out and in, the tests
    apart in a last line; `explain FOLDER` cuts the folder against its own code; a file or a name stays a node."""
    host = _host(tmp_path, AREAS, tracked=".")
    r = _run(host, "explain", ".")
    assert r.returncode == 0, r.stderr
    assert r.stdout.startswith(".: 5 nodes of code in 4 areas"), r.stdout
    assert r.stdout.endswith("\n" + OVERVIEW), r.stdout
    for folder in ("paquet/", "paquet", "./paquet"):
        r = _run(host, "explain", folder)
        assert r.returncode == 0, r.stderr
        assert r.stdout.startswith("paquet/: 3 nodes of code in 2 areas"), r.stdout
        assert r.stdout.endswith("\n- paquet/moteur.py: 2 nodes; out 3: outils.py 3; in 3: paquet/roues.py 3\n"
                                 "- paquet/roues.py: 1 node; out 3: paquet/moteur.py 3\n"
                                 "tests: none under paquet/\n"), r.stdout
    r = _run(host, "explain", "paquet/roues.py")
    assert r.returncode == 0 and "[file]" in r.stdout, r.stdout
    r = _run(host, "explain", "absent/")
    assert r.returncode == 2 and "no node for 'absent/'" in r.stdout, r.stdout


def test_a_string_two_languages_share_is_in_no_area(tmp_path: Path):
    """T-0222: a `value` node is in the first Python file that writes the string, an arbitrary one: outside the code, it
    links no area to another."""
    host = _host(tmp_path, {"z.py": 'def z(s):\n    return s == "coupee"\n',
                            "godot/ligne.gd": 'func f(s):\n\treturn s == "coupee"\n'}, tracked=".")
    assert "[value]" in _run(host, "explain", '"coupee"').stdout
    r = _run(host, "explain", ".")
    assert "\n- godot/ligne.gd: 1 node\n- z.py: 1 node\n" in r.stdout, r.stdout
    assert _run(host, "view").returncode == 0
    boxes, links = _boxes(_page_data(host))
    assert boxes["outside the code"] == (None, 1) and ("godot/ligne.gd", "z.py") not in links, (boxes, links)


def test_the_report_opens_with_the_areas_and_the_session_names_the_largest(tmp_path: Path):
    """T-0171: REPORT.md's first section is `explain .`'s overview; the session's first line names the host's largest
    areas, computed at build: the hook loads no networkx (T-0084)."""
    host = _host(tmp_path, AREAS, tracked=".")
    assert _run(host, "build").returncode == 0
    report = (host / "graphe" / "REPORT.md").read_text(encoding="utf-8")
    assert report.index("## Areas") < report.index("## Most connected"), report
    assert "\n" + OVERVIEW + "\n## Most connected" in report, report
    line = json.loads(_started(host).stdout)["hookSpecificOutput"]["additionalContext"]
    assert "largest areas (`graphe explain .`): paquet/ (moteur.py, roues.py), outils.py, travail.py." in line, line
    assert "\n" not in line, line
    _, modules = _imported(host, {"cwd": str(host), "hook_event_name": "SessionStart", "source": "startup"})
    assert not modules & {"networkx", "graphe.cli", "graphe.core"}, modules


def test_affected_opens_with_a_line_per_area_and_lists_each_node_with_all(tmp_path: Path):
    """T-0172: `affected` sums the change by area, `explain .`'s (T-0171): the nodes touched, their callers at --depth by
    the area they lie in, the tests that reach them; the test files and what is not code on lines of their own. The
    nodes, the tests and each node's callers one by one with --all; the removed definitions and the run line always."""
    host = _host(tmp_path, {**AREAS, "outils.py": CALLEE + "\n\ndef ancien():\n    return 0\n", "README.md": "# Hote\n"},
                 tracked=".")
    _commit(host)
    _write(host, "outils.py", "def aider():\n    return 2\n")  # `ancien` removed
    _write(host, "tests/test_travail.py", TRAVAIL_TESTS.replace("assert True", "assert 1"))
    _write(host, "README.md", "# Hote\n\nUn hote.\n")
    run = ("pytest tests/test_travail.py::test_travailler tests/test_travail.py::TestJournee::test_matin "
           "tests/test_travail.py::test_seul\n")
    r = _run(host, "affected")
    assert r.returncode == 0, r.stderr
    assert r.stdout.startswith(
        "touched 3 nodes; by area, the nodes touched, their callers (--depth 1) by area, the tests that reach them. "
        "`--all` lists each node and its callers:\n"
        "- outils.py: 1 node; 2 callers: paquet/moteur.py 1, travail.py 1; 2 tests\n"
        "- tests: 1 node; 0 callers; 1 test\n"
        "- outside the code: 1 node; 0 callers; 0 tests\n"
        "removed (no longer in the graph):\n  outils.py: ancien\n"
        "tests (3):\n" + run), r.stdout
    assert "touched (" not in r.stdout and "level 1" not in r.stdout, r.stdout
    assert "\n- outils.py: 1 node;" in _run(host, "explain", ".").stdout  # the same areas
    r = _run(host, "affected", "--depth", "2")
    assert "\n- outils.py: 1 node; 5 callers: paquet/moteur.py 2, tests 2, travail.py 1; 2 tests\n" in r.stdout, \
        r.stdout
    r = _run(host, "affected", "--all")
    assert "\n- tests: 1 node; 0 callers; 1 test\n" in r.stdout, r.stdout
    assert "touched (3):\n  README.md\n  outils.py: aider:1\n  tests/test_travail.py: test_seul:13\n" \
           in r.stdout, r.stdout
    assert "tests (3):\n  tests/test_travail.py: test_travailler:4, TestJournee.test_matin:9, test_seul:13\n" + run \
           in r.stdout, r.stdout
    assert "aider (outils.py:1):\nlevel 1 (2):\n  paquet/moteur.py: un:4\n  travail.py: travailler:4\n" in r.stdout, \
        r.stdout


def test_a_test_outside_the_test_files_is_apart_in_the_areas_as_affected_counts_it(tmp_path: Path):
    """T-0164: the tests apart as `affected` detects them: a JS `test(...)` written beside its code (in-source) is a
    test there, so `explain .`, `affected`'s areas and the page put it with the tests, its file's function in the code."""
    inline = "export function f() {\n  return 1\n}\n\ntest('f', () => {\n  f()\n})\n"
    host = _host(tmp_path, {**AREAS, "web/app.js": inline}, tracked=".")
    _commit(host)
    r = _run(host, "explain", ".")
    assert r.returncode == 0, r.stderr
    assert r.stdout.startswith(".: 6 nodes of code in 5 areas"), r.stdout
    assert "\n- web/app.js: 1 node\n" in r.stdout, r.stdout
    assert r.stdout.endswith("\ntests: 5 nodes; their links reach travail.py 4, web/app.js 1\n"), r.stdout
    _write(host, "web/app.js", inline.replace("return 1", "return 2"))
    r = _run(host, "affected")
    assert r.returncode == 0, r.stderr
    assert "\n- web/app.js: 1 node; 1 caller: tests 1; 1 test\n" in r.stdout, r.stdout
    assert _run(host, "view").returncode == 0
    boxes, links = _boxes(_page_data(host))
    assert boxes["tests"] == (None, 5) and boxes["web/app.js"] == (None, 1), boxes
    assert links[("tests", "web/app.js")] == 1, links


def _page_data(host: Path) -> dict:
    html = (host / "graphe" / "graphe.html").read_text(encoding="utf-8")
    return json.loads(re.search(r'<script id="data" type="application/json">(.*?)</script>', html, re.S)[1])


def _boxes(data: dict) -> tuple[dict, dict]:
    """The page's boxes, {name: (parent's name, size)}, and its links summed, {(box, box): count}."""
    names = [b[0] for b in data["b"]]
    return ({name: (names[parent] if parent >= 0 else None, size) for name, parent, size in data["b"]},
            {(names[a], names[b]): k for a, b, k in data["s"]})


def test_the_page_draws_the_areas_as_boxes_that_open_down_to_their_nodes(tmp_path: Path):
    """T-0173: the page's boxes are `explain .`'s first items (T-0171), the tests and what is not code two more, as
    `affected` names them (T-0172); a folder's box opens to `explain FOLDER/`'s, a file's or those two to their nodes;
    the links summed between two boxes of a level where they cross, containment aside, as `explain .` sums them."""
    host = _host(tmp_path, {**AREAS, "README.md": "# Hote\n"}, tracked=".")
    r = _run(host, "view")
    assert r.returncode == 0, r.stderr
    data = _page_data(host)
    boxes, links = _boxes(data)
    assert boxes == {"paquet/": (None, 3), "outils.py": (None, 1), "travail.py": (None, 1), "tests": (None, 4),
                     "outside the code": (None, 1),
                     "paquet/moteur.py": ("paquet/", 2), "paquet/roues.py": ("paquet/", 1)}
    assert links == {("paquet/", "outils.py"): 3, ("travail.py", "outils.py"): 3, ("tests", "travail.py"): 4,
                     ("paquet/roues.py", "paquet/moteur.py"): 3}
    leaf = {n[7]: data["b"][n[8]][0] for n in data["n"]}
    assert leaf["outils_aider"] == leaf["outils"] == "outils.py"
    assert {leaf[n[7]] for n in data["n"] if n[1] == "paquet/moteur.py"} == {"paquet/moteur.py"}
    assert {leaf[n[7]] for n in data["n"] if n[1] == "README.md"} == {"outside the code"}
    assert data["x"] == []  # nothing touched without --affected


def test_view_affected_lights_the_nodes_a_change_touches(tmp_path: Path):
    """T-0173: `view --affected [REV]` gives the page the nodes `affected` touches (T-0172), its boxes lit through them;
    with the flag, the one argument is REV, not a node."""
    host = _host(tmp_path, {**AREAS, "README.md": "# Hote\n"}, tracked=".")
    _commit(host)
    _write(host, "paquet/roues.py", AREAS["paquet/roues.py"].replace("return deux()", "return deux() + 1"))
    _write(host, "README.md", "# Hote\n\nUn hote.\n")
    page = (host / "graphe" / "graphe.html").resolve().as_uri()
    for arguments in (("--affected",), ("--affected", "HEAD"), ("HEAD", "--affected")):
        r = _run(host, "view", *arguments)
        assert (r.returncode, r.stdout.strip()) == (0, page), (arguments, r.stdout, r.stderr)
        data = _page_data(host)
        assert {data["n"][i][1] for i in data["x"]} == {"paquet/roues.py", "README.md"}, arguments
        assert data["r"] == "HEAD"
    _commit(host)
    r = _run(host, "view", "--affected", "HEAD~1")
    assert {_page_data(host)["n"][i][1] for i in _page_data(host)["x"]} == {"paquet/roues.py", "README.md"}
    assert _page_data(host)["r"] == "HEAD~1"
    r = _run(host, "view", "--affected")
    assert r.returncode == 0 and "nothing touched against HEAD" in r.stdout, r.stdout


def _started(host: Path, cwd: Path | None = None) -> subprocess.CompletedProcess:
    return _run(host, "hook", input=json.dumps({"hook_event_name": "SessionStart", "source": "startup",
                                                "cwd": str(cwd or host)}))


def test_a_session_starts_with_a_line_on_the_graph(tmp_path: Path):
    """T-0123: Claude Code's SessionStart: its size, its age and the commands; silent without a graph, none built."""
    host = _host(tmp_path, {"outils.py": CALLEE, "travail.py": CALLER})
    r = _started(host)
    assert (r.returncode, r.stdout) == (0, "") and not (host / "graphe").exists(), r.stderr
    assert _run(host, "build").returncode == 0
    os.utime(host / "graphe" / "graphe.json", (time.time() - 7200, time.time() - 7200))
    r = _started(host)
    assert r.returncode == 0, r.stderr
    output = json.loads(r.stdout)["hookSpecificOutput"]
    assert output["hookEventName"] == "SessionStart", output
    line = output["additionalContext"]
    nodes = len(json.loads((host / "graphe" / "graphe.json").read_bytes())["nodes"])
    assert f"({nodes} nodes, built 2 h ago)" in line and "\n" not in line, line
    assert all(f"`graphe {command}" in line for command in ("explain", "callers", "affected")), line


def _search(host: Path, command: str, session: str | None = "s1") -> subprocess.CompletedProcess:
    """T-0124: a Bash grep of a Claude Code session."""
    return _run(host, "hook", input=json.dumps({"hook_event_name": "PreToolUse", "cwd": str(host), "session_id": session,
                                                "tool_name": "Bash", "tool_input": {"command": command}}))


def _edit(host: Path, file: str, old: str, session: str | None = "s1", tool: str = "Edit") -> subprocess.CompletedProcess:
    """T-0178: an Edit of a Claude Code session, or a MultiEdit of each line of `old`."""
    given = {"file_path": str(host / file)} | ({"edits": [{"old_string": o, "new_string": ""} for o in old.split("\n")]}
                                               if tool == "MultiEdit" else {"old_string": old, "new_string": ""})
    return _run(host, "hook", input=json.dumps({"hook_event_name": "PreToolUse", "cwd": str(host), "session_id": session,
                                                "tool_name": tool, "tool_input": given}))


def _silent(r: subprocess.CompletedProcess) -> None:
    assert (r.returncode, r.stdout) == (0, ""), (r.stdout, r.stderr)


def test_the_hook_answers_each_name_once_a_session(tmp_path: Path):
    """T-0178: a name answered is not answered again in that session; an alternation answers the names left."""
    host = _host(tmp_path, AREAS, tracked=".")
    assert _run(host, "build").returncode == 0
    assert _hint(_search(host, "grep -rn 'def aider' .")) == AIDER
    _silent(_search(host, "rg aider"))
    assert _hint(_search(host, "rg aider", session="s2")) == AIDER
    lines = _hint(_search(host, "grep -rn 'aider\\|travailler' .")).splitlines()
    assert len(lines) == 1 and lines[0].startswith("graphe: `travailler`: travailler at travail.py:4, 2 callers"), lines
    assert _hint(_search(host, "grep -rn aider .", session=None)) == AIDER  # no session: every time


def test_a_name_the_five_lines_cut_out_is_answered_later(tmp_path: Path):
    """T-0178: only the names the kept lines show are remembered; one cut out is answered by a later search."""
    host = _host(tmp_path, {**{f"m{i}.py": "def f():\n    return 0\n" for i in range(5)}, "g.py": "def g():\n    return 0\n"},
                 tracked=".")
    assert _run(host, "build").returncode == 0
    lines = _hint(_search(host, "rg 'f|g'")).splitlines()
    assert len(lines) == 5 and "`g`" not in "".join(lines) and lines[-1].startswith("graphe: and 2 more"), lines
    assert _hint(_search(host, "rg g")) == "graphe: `g`: g at g.py:1, no caller in the graph."
    _silent(_search(host, "rg f"))


def test_the_hook_tells_what_a_file_s_first_edit_changes(tmp_path: Path):
    """T-0178: before an Edit, the innermost nodes whose body holds the replaced text, their callers by area and the
    tests that reach them; once a file and session, an edit that changes no node of code leaving the file unanswered.
    Silent on a test file, a text not in the file, a file outside the repository."""
    host = _host(tmp_path, AREAS, tracked=".")  # CRLF files on Windows (write_text): the edit's text in \n
    assert _run(host, "build").returncode == 0
    _silent(_edit(host, "travail.py", "from outils import aider"))  # an import: no node
    _silent(_edit(host, "tests/test_travail.py", "assert travailler() == 1"))
    assert _hint(_edit(host, "travail.py", "    return aider()")) == (
        "graphe: this edit changes travailler (travail.py:4-5): 2 callers: tests 2; 2 tests reach it: tests/ 2.")
    _silent(_edit(host, "travail.py", "    return aider()"))  # once a file
    _silent(_edit(host, "outils.py", "return 3", session="s2"))  # not in the file: the edit fails
    lines = _hint(_edit(host, "paquet/moteur.py", "aider()\n\n\ndef deux():\n    return un()", session="s2",
                        tool="MultiEdit")).splitlines()  # two nodes
    assert lines == ["graphe: this edit changes un (paquet/moteur.py:4-5): 1 caller: paquet/moteur.py 1; no test "
                     "reaches it in the graph.", "graphe: this edit changes deux (paquet/moteur.py:8-9): 1 caller: "
                     "paquet/roues.py 1; no test reaches it in the graph."], lines
    (tmp_path.parent / f"{tmp_path.name}-ailleurs.py").write_text("x = 1\n", encoding="utf-8")
    _silent(_edit(host, f"../{tmp_path.name}-ailleurs.py", "x = 1", session="s3"))


def test_the_hook_tells_an_absence_as_an_unknown_when_calls_of_its_name_went_unattributed(tmp_path: Path):
    """T-0186: "no caller" and "no test" count the calls of the node's name the graph could not attribute, as
    `explain`'s `+ 4 calls named...`; a name with none keeps the plain line."""
    host = _host(tmp_path, {"requete.py": "class Requete:\n    def filtrer(self):\n        return 1\n\n\n"
                                          "class Autre:\n    def filtrer(self):\n        return 2\n\n\n"
                                          "def f(x):\n    return x.filtrer()\n"}, tracked=".")
    assert _run(host, "build").returncode == 0
    unknown = "(1 call of its name it could not attribute)"
    lines = _hint(_search(host, "rg filtrer")).splitlines()
    assert sorted(lines) == [f"graphe: `filtrer`: Autre.filtrer at requete.py:7, no caller in the graph {unknown}.",
                             f"graphe: `filtrer`: Requete.filtrer at requete.py:2, no caller in the graph {unknown}."
                             ], lines
    assert _hint(_edit(host, "requete.py", "        return 1")) == (
        f"graphe: this edit changes Requete.filtrer (requete.py:2-3): no caller in the graph {unknown}; "
        f"no test reaches it in the graph {unknown}.")
    assert _hint(_search(host, "rg f")) == "graphe: `f`: f at requete.py:11, no caller in the graph."


def test_the_hook_s_memory_fails_open(tmp_path: Path):
    """T-0178: a memory it cannot read starts afresh, one it cannot write answers every time; an index missing (a graph
    an older graphe built) leaves the hook silent."""
    host = _host(tmp_path, AREAS, tracked=".")
    assert _run(host, "build").returncode == 0
    memory = host / "graphe" / "hook-seen.json"
    memory.write_text("not json", encoding="utf-8")
    assert _hint(_search(host, "grep -rn aider .")) == AIDER
    memory.unlink()
    memory.mkdir()
    assert _hint(_search(host, "grep -rn aider .")) == _hint(_search(host, "grep -rn aider .")) == AIDER
    (host / "graphe" / "hook.json").unlink()
    _silent(_search(host, "grep -rn aider .", session="s2"))


def _imported(host: Path, stdin: dict) -> tuple[str, set[str]]:
    """What `graphe hook` prints and imports, through the command's entry point (pyproject.toml)."""
    r = subprocess.run([sys.executable, "-c", "import json, sys, graphe; rc = graphe.main(['hook']); "
                                              "print(json.dumps(sorted(sys.modules)), file=sys.stderr); sys.exit(rc)"],
                       cwd=host, env={**os.environ, "GRAPHE_ROOT": str(host)}, input=json.dumps(stdin),
                       capture_output=True, text=True, encoding="utf-8")
    assert r.returncode == 0, r.stderr
    return r.stdout, set(json.loads(r.stderr.splitlines()[-1]))


def test_the_hook_loads_neither_networkx_nor_a_reader(tmp_path: Path):
    """T-0084: the hook runs before every Bash call; a command that is no grep makes no git call either."""
    host = _host(tmp_path, {"outils.py": CALLEE, "travail.py": CALLER})
    assert _run(host, "build").returncode == 0
    heavy = {"networkx", "graphe.cli", "graphe.core", "graphe.python", "graphe.js", "graphe.generic"}
    output, modules = _imported(host, {"cwd": str(host), "tool_name": "Bash", "tool_input": {"command": "git status"}})
    assert output == "" and not modules & (heavy | {"graphe.root"}), modules & (heavy | {"graphe.root"})
    output, modules = _imported(host, {"cwd": str(host), "tool_name": "Grep", "tool_input": {"pattern": "aider"}})
    assert "`aider`: aider at outils.py:1" in output and not modules & heavy, modules & heavy
    output, modules = _imported(host, {"cwd": str(host), "tool_name": "Edit", "tool_input": {
        "file_path": str(host / "outils.py"), "old_string": "return 1", "new_string": "return 2"}})
    assert "this edit changes aider" in output and not modules & heavy, modules & heavy


def test_the_hook_reads_a_stale_graph_as_it_is(tmp_path: Path):
    """T-0077: the hook never rebuilds; a name the graph does not know yet gets no hint."""
    host = _host(tmp_path, {"outils.py": CALLEE, "travail.py": CALLER})
    assert _run(host, "build").returncode == 0
    graph = host / "graphe" / "graphe.json"
    os.utime(graph, (0, 0))  # older than the code and the tool
    _write(host, "neuf.py", "def neuf():\n    return 0\n")
    r = _hook(host, "Grep", {"pattern": "neuf"})
    assert (r.returncode, r.stdout) == (0, "") and REBUILDING not in r.stderr, r.stderr
    assert "`aider`: aider at outils.py:1" in _hint(_hook(host, "Grep", {"pattern": "aider"}))
    assert graph.stat().st_mtime == 0


def test_check_and_the_report_name_the_generated_files_and_the_exclude_line_that_drops_them(tmp_path: Path):
    """T-0079: by git's attributes or by a known header; the count of ambiguous calls their names take part in."""
    message = ("// Generated by the protocol buffer compiler.  DO NOT EDIT!\npackage m;\n"
               "public class Msg { public Msg seal() { return this; } }\n")
    host = _host(tmp_path, {
        "outils.py": CALLEE, "graphe.toml": 'exclude = ["vendor"]\n',
        ".gitattributes": "outils.py linguist-generated\n",
        "v1/Msg.java": message, "v2/Msg.java": message,  # one generated file, twice: `seal` has 2 definitions
        "Main.java": "class Main { void run(Msg m) { m.seal(); m.seal(); } }\n",
        "Late.java": "package m;\n// Generated by the protocol buffer compiler.  DO NOT EDIT!\nclass Late {}\n",
    })
    r = _run(host, "check")
    assert r.returncode == 0, r.stdout + r.stderr  # information, no alert
    section = r.stdout[r.stdout.index("== Generated files"):]
    assert section.splitlines()[:5] == [
        "== Generated files: 3",
        "  v1/Msg.java: 2 ambiguous calls on its names",
        "  v2/Msg.java: 2 ambiguous calls on its names",
        "  outils.py: 0 ambiguous calls on its names",
        '  to drop those whose names are ambiguous, in graphe.toml: exclude = ["vendor", "v1/Msg.java", "v2/Msg.java"]',
    ]
    assert _run(host, "build").returncode == 0
    report = (host / "graphe" / "REPORT.md").read_text(encoding="utf-8")
    assert '`exclude = ["vendor", "v1/Msg.java", "v2/Msg.java"]`' in report
    assert "- `v1/Msg.java`: 2 ambiguous calls on its names" in report
    assert "Late.java" not in report[report.index("## Generated files"):]


def test_the_report_s_import_cycles_skip_a_package_s_re_exports(tmp_path: Path):
    """T-0170: a cycle through `__init__.py` or a JS/TS `index` is noise (16 of the 20 Django's REPORT.md showed); a real one
    stays, in Python shorter, by the importer's direct link to the name's file."""
    host = _host(tmp_path, {
        "a.py": "import b\n", "b.py": "import a\n",
        "pkg/__init__.py": "from pkg.m import f\n",
        "pkg/m.py": "import pkg\nimport x\n\n\ndef f():\n    return 1\n",
        "x.py": "from pkg import f\n",
        "web/index.js": "export * from './a.js'\n",
        "web/a.js": "import * as all from './index.js'\n\nexport function a() {\n  return 1\n}\n",
    }, tracked=".")
    assert _run(host, "build").returncode == 0
    report = (host / "graphe" / "REPORT.md").read_text(encoding="utf-8")
    section = report[report.index("## Import cycles"):report.index("## Communities")]
    cycles = [line[2:].split(" → ")[:-1] for line in section.splitlines() if line.startswith("- ")]
    assert {frozenset(cy) for cy in cycles} == {frozenset({"a.py", "b.py"}), frozenset({"x.py", "pkg/m.py"})}, section


def test_the_callers_of_a_python_override_are_those_whose_call_may_run_it(tmp_path: Path):
    """T-0191: a call to `Base.m` may run `Leaf.m`, which overrides it, by the class it is sent on: not a
    `super().m()`, a `Base.m(self)`, a `Base()` built there (a local, an attribute, another module's variable), nor a
    sister class's `self`; a copy of `self` is of its receiver's class. No `__init__` nor `__private` overrides."""
    host = _host(tmp_path, {
        "base.py": """\
import copy


class Base:
    def __init__(self):
        self.__hidden()

    def __hidden(self):
        pass

    def m(self):
        pass

    @property
    def size(self):
        return 1

    def __call__(self):
        pass

    def clone(self):
        return copy.copy(self)

    def by_self(self):
        self.m()

    def by_copy(self):
        twin = self.clone()
        twin.m()

    def by_property(self):
        return self.size

    def by_instance(self):
        self()


class Leaf(Base):
    def __init__(self):
        super().__init__()

    def __hidden(self):
        pass

    def m(self):
        super().m()

    @property
    def size(self):
        return 2

    def __call__(self):
        pass


class Sister(Base):
    def m(self):
        super().m()

    def sister_super(self):
        super().m()

    def sister_base(self):
        Base.m(self)


class Quiet(Base):
    def quiet_self(self):
        self.m()

    def quiet_copy(self):
        twin = self.clone()
        twin.m()

    def quiet_property(self):
        return self.size

    def quiet_instance(self):
        self()


shared = Base()
""",
        "use.py": """\
from base import Base, shared


class Holder:
    def __init__(self):
        self.kept = Base()

    def by_attribute(self):
        self.kept.m()


def by_parameter(x: Base):
    x.m()


def by_local():
    x = Base()
    x.m()


def by_shared():
    shared.m()


def by_both(x: Base):
    Base().m()
    x.m()
""",
        # two modules that import a name from each other: no endless walk
        "left.py": "from right import thing\n\n\ndef go():\n    thing.m()\n",
        "right.py": "from left import thing\n",
    }, tracked=".")

    def callers(name: str) -> set[str]:
        r = _run(host, "callers", name)
        assert r.returncode == 0, r.stderr
        level = r.stdout.split("level 2")[0]
        return set(re.findall(r"[\w.]+(?=:\d+)", level))

    assert callers("Leaf.m") == {"Base.by_self", "Base.by_copy", "by_parameter", "by_both"}
    assert callers("Leaf.size") == {"Base.by_property"}
    assert callers("Leaf.__call__") == {"Base.by_instance"}
    assert callers("Base.m") >= {"Leaf.m", "Sister.sister_base", "Quiet.quiet_self", "by_local", "by_shared"}
    overrides = {(e["source"], e["target"], e["confidence"]) for e in _graph(host)["links"]
                 if "overrides" in e["relations"]}
    assert overrides == {(f"base_{c}_{m}", f"base_base_{m}", "EXTRACTED")
                         for c, m in (("leaf", "m"), ("leaf", "size"), ("leaf", "__call__"), ("sister", "m"))}


def test_a_python_override_keeps_the_callers_whose_receiver_is_not_known_for_sure(tmp_path: Path):
    """T-0191: no caller that runs `Leaf.m` is left out: a parameter with a default built there, a copy of `self` in a
    subclass of `Leaf`, a bound method kept in an attribute, one class among several, a nested class read on `self`, a
    variable a function rebinds, an attribute redefined as a property, a class with its own `__new__`, a call of an
    unknown receiver beside a sure one."""
    host = _host(tmp_path, {"a.py": """\
import copy


class Base:
    def m(self):
        pass

    def clone(self):
        return copy.copy(self)

    def me(self):
        return self

    @property
    def size(self):
        return 1


class Leaf(Base):
    def m(self):
        pass


class Quiet(Base):
    size = 3


class Grand(Leaf):
    @property
    def size(self):
        return 2

    def by_grand_copy(self):
        twin = self.clone()
        twin.m()


class Holder:
    def __init__(self, x: Base):
        self.cb = x.m

    def by_bound(self):
        self.cb()


class Cousin(Base):
    def __init__(self, x: Base):
        self.cb = x.m

    def by_cousin_bound(self):
        self.cb()


class Far:
    kept = Base()


class Near(Far):
    @property
    def kept(self) -> Base:
        return self._k

    def by_near_property(self):
        self.kept.m()


shared = Base()
run = shared.m


def setup():
    global shared
    shared = Leaf()


def by_default(x=None):
    if x is None:
        x = Base()
    x.m()


def by_unpacking(pair):
    x = Base()
    [x, y] = pair
    x.m()


def by_union(x: Quiet | Leaf):
    x.m()


def by_list():
    for x in [Quiet(), Leaf()]:
        x.m()


def by_either(c):
    (Quiet() if c else Leaf()).m()


def by_global():
    shared.m()


def by_unknown():
    Base().m()
    run()


def by_quiet(x: Quiet):
    x.m()
    return x.size


def by_expression(c, x: Base):
    y = (x.me if c else x.clone)()
    y.m()
""", "b.py": """\
class Outer:
    class Options:
        def n(self):
            pass

    def by_nested(self):
        self.Options().n()

    def by_named(self):
        Outer.Options().n()


class Sub(Outer):
    class Options(Outer.Options):
        def n(self):
            pass


class Made:
    def __new__(cls, kind=None):
        return object.__new__(Special if kind else cls)

    def o(self):
        pass


class Special(Made):
    def o(self):
        pass


def by_new():
    Made("special").o()
"""}, tracked=".")

    def callers(name: str) -> set[str]:
        r = _run(host, "callers", name)
        assert r.returncode == 0, r.stderr
        return set(re.findall(r"[\w.]+(?=:\d+)", r.stdout.split("level 2")[0])) - {"a.py", "b.py"}

    assert callers("Leaf.m") == {
        "Grand.by_grand_copy", "Holder.by_bound", "Holder.__init__", "Cousin.by_cousin_bound", "Cousin.__init__",
        "Near.by_near_property", "by_default", "by_unpacking", "by_union", "by_list", "by_either", "by_global",
        "by_unknown", "by_expression"}
    assert callers("Grand.size") == set()  # `Quiet` holds a plain `size`: no getter runs
    assert callers("Sub.Options.n") == {"Outer.by_nested"}
    assert callers("Special.o") == {"by_new"}

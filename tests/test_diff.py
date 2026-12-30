"""T-0220, `graphe diff REV [REV2]`: the dependencies between areas that appear or disappear between two versions."""

from __future__ import annotations

import subprocess
from pathlib import Path

from test_host import _commit, _host, _run, _write

from graphe.diff import compare

A = "from b import g\n\n\ndef f():\n    return g()\n"
B = "def g():\n    return 1\n"
C = "def h():\n    return 2\n"


def _versions(tmp_path: Path) -> tuple[Path, str]:
    """a.py calls b.py; since then b.py calls c.py, c.py calls b.py, a.py no longer calls it, d.py is new. The old
    version's json.py is not the standard library's."""
    host = _host(tmp_path, {"a.py": A, "b.py": B, "c.py": C, "json.py": "raise SystemExit('the host s json.py ran')\n"},
                 tracked=".")
    base = _commit(host)
    (host / "json.py").unlink()
    _write(host, "a.py", "def f():\n    return 1\n")
    _write(host, "b.py", "from c import h\n\n\ndef g():\n    return h()\n")
    _write(host, "c.py", "import b\n\n\ndef h():\n    return b.g()\n")
    _write(host, "d.py", "from c import h\n\n\ndef k():\n    return h()\n")
    return host, base


def test_diff_gives_the_dependencies_that_appear_and_disappear(tmp_path: Path):
    host, base = _versions(tmp_path)
    r = _run(host, "diff", "HEAD")
    assert r.returncode == 0, r.stderr
    assert r.stdout.startswith(f"from {base[:7]} (HEAD) to the working tree: 3 areas, then 4"), r.stdout
    assert "\nappear, between areas of both versions (2):\n- b.py -> c.py: " in r.stdout, r.stdout
    assert "\n    b.py:5 g -> h (c.py:4)\n" in r.stdout, r.stdout
    assert r.stdout.count(", both ways now\n") == 2, r.stdout
    assert "\ndisappear, between areas of both versions (1), their lines in the old version:\n- a.py -> b.py: " in r.stdout
    assert "\n    a.py:5 f -> g (b.py:1)\n" in r.stdout, r.stdout
    assert "\nnew areas (1), their links out to the other areas and in from them:\n- d.py; out " in r.stdout, r.stdout
    assert not (host / "graphe" / "graphe.json").exists()  # the host's graph is not built, nor replaced
    assert "gone" not in r.stdout

    end = _commit(host)
    two = _run(host, "diff", base, end)
    assert two.stdout.partition(": ")[2] == r.stdout.partition(": ")[2], two.stdout + two.stderr
    back = _run(host, "diff", end, base).stdout
    assert "\n- a.py -> b.py: " in back.partition("disappear, ")[0] and "\nareas gone (1)" in back, back
    r = _run(host, "diff", "nonexistent-rev")
    assert r.returncode == 1 and "nonexistent-rev" in r.stderr and "Traceback" not in r.stderr, r.stderr


def test_diff_against_a_branch_that_moved_on_starts_where_the_working_tree_left_it(tmp_path: Path):
    host, _ = _versions(tmp_path)
    subprocess.run(["git", "checkout", "-q", "-b", "travail"], cwd=host, check=True)
    _commit(host)
    subprocess.run(["git", "checkout", "-q", "-b", "amont", "HEAD~1"], cwd=host, check=True)
    _write(host, "c.py", "import a\n\n\ndef h():\n    return a.f()\n")
    _commit(host)
    subprocess.run(["git", "checkout", "-q", "travail"], cwd=host, check=True)
    r = _run(host, "diff", "amont")
    assert "(where HEAD left amont)" in r.stdout and "\n- b.py -> c.py: " in r.stdout and "c.py -> a.py" not in r.stdout, r.stdout + r.stderr


def test_diff_reads_both_versions_with_the_newer_configuration(tmp_path: Path):
    """An `exclude` added since makes no dependency disappear; a local extension that runs on one version only is left
    out of both, and named."""
    extension = ("def contribute(project):\n"
                 "    (project.root / 'd.py').read_text()\n"  # d.py: in the new version only
                 "    return {'nodes': [], 'links': [{'source': 'a_f', 'target': 'c_h', 'relation': 'calls',\n"
                 "            'confidence': 'EXTRACTED', 'context': '', 'source_file': 'a.py', 'source_location': 'L1'}]}\n")
    host, _ = _versions(tmp_path)
    _write(host, "graphe.toml", 'exclude = ["b.py", "ext.py"]\n[[extensions]]\npath = "ext.py"\n')
    _write(host, "ext.py", extension)
    assert _run(host, "trust").returncode == 0
    r = _run(host, "diff", "HEAD")
    assert r.returncode == 0, r.stderr
    assert "b.py" not in r.stdout and "disappear, between areas of both versions: none" in r.stdout, r.stdout
    assert "a.py -> c.py" not in r.stdout and "left out of both" in r.stderr, r.stdout + r.stderr
    # Runs on both: its link is no change. `./`, another size: written in the same second, Python would run the old .pyc.
    _write(host, "ext.py", extension.replace("'d.py'", "'./c.py'"))
    assert _run(host, "trust").returncode == 0
    r = _run(host, "diff", "HEAD")
    assert "left out" not in r.stderr and "not run" not in r.stderr and "a.py -> c.py" not in r.stdout, r.stdout + r.stderr


def test_a_value_that_a_new_file_writes_too_moves_no_dependency(tmp_path: Path):
    """A `value` node lies in the first Python file that writes the string: no area's code."""
    host = _host(tmp_path, {"z.py": "def z(s):\n    return s == 'coupee'\n",
                            "godot/ligne.gd": 'func f(s):\n\treturn s == "coupee"\n'}, tracked=".")
    _commit(host)
    _write(host, "b.py", "def b(s):\n    return s == 'coupee'\n")
    assert '"coupee"' in _run(host, "explain", '"coupee"').stdout  # the value is a node
    r = _run(host, "diff", "HEAD")
    assert "appear, between areas of both versions: none\ndisappear, between areas of both versions: none" in r.stdout
    assert r.stdout.endswith("\n- b.py\n"), r.stdout


def _side(sizes: dict[str, int], *links: tuple[str, str]) -> dict:
    return {"sizes": sizes, "links": [[s, t, sure != "?", f"{s}:1 x -> y"] for s, t, *rest in links
                                      for sure in (rest or [""])]}


def test_an_area_that_opens_or_is_renamed_changes_no_dependency():
    old = _side({"jeu/a.py": 1, "jeu/b.py": 1, "noyau/c.py": 40, "avis/d.py": 3, "avis/e.py": 3},
                ("jeu/a.py", "noyau/c.py"), ("avis/d.py", "noyau/c.py"))
    new = _side({"jeu/a.py": 30, "jeu/b.py": 30, "noyau/c.py": 40, "web/d.py": 3, "web/e.py": 3},
                ("jeu/a.py", "noyau/c.py"), ("web/d.py", "noyau/c.py"))
    lines = compare(old, new, {"avis/d.py": "web/d.py", "avis/e.py": "web/e.py"})
    assert lines[1:] == ["renamed: avis/ => web/", "appear, between areas of both versions: none",
                         "disappear, between areas of both versions: none"], lines
    lines = compare(old, new, {"avis/d.py": "web/d.py"})  # half of its files: gone, and a new one
    assert "- web/; out 1: noyau/c.py 1" in lines and "- avis/; out 1: noyau/c.py 1" in lines, lines


def test_a_dependency_shows_its_sure_links_first_and_says_when_it_has_none():
    sizes = {"a.py": 1, "b.py": 1, "c.py": 1}
    new = _side(sizes, ("a.py", "b.py", "?", "", "", "", ""), ("c.py", "b.py", "?"))
    lines = compare(_side(sizes), new, {})
    assert lines[2:8] == ["- a.py -> b.py: 5 links", *["    a.py:1 x -> y"] * 3, "    ... 2 more (--all)",
                          "- c.py -> b.py: 1 link [by name]"], lines
    assert "    a.py:1 x -> y [by name]" in compare(_side(sizes), new, {}, all_=True)

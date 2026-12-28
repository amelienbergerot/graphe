"""T-0003: the host's root is the current git repository, not the tool's location."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from graphe import root


def test_the_root_is_the_git_repository_of_the_current_directory(tmp_path: Path, monkeypatch):
    monkeypatch.delenv("GRAPHE_ROOT", raising=False)
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    (tmp_path / "a" / "b").mkdir(parents=True)
    monkeypatch.chdir(tmp_path / "a" / "b")
    assert root.root() == tmp_path.resolve()
    monkeypatch.setenv("GRAPHE_ROOT", str(tmp_path / "a"))  # the frozen tree of the reference test
    assert root.root() == (tmp_path / "a").resolve()


def test_a_pattern_designates_its_files_and_folders_with_their_contents():
    """T-0169: graphe's own glob (PurePath.full_match is 3.13's): `*` and `?` within a folder, `**` zero or more
    folders; a folder designated takes its contents."""
    designated = {
        "build": ["build", "build/x/y.py"],
        "**/tests": ["tests/a.py", "a/b/tests/c.py"],
        "*.py": ["a.py"],
        "web/**/tests.php": ["web/tests.php", "web/a/b/tests.php"],
        "a?c": ["abc"],
        "build/": ["build/x.py"],
        "tickets/T-[0-9][0-9]*.md": ["tickets/T-07 jeu.md"],  # Grid Zero's [documents] pattern, shortened
        "[!.]*.py": ["a.py"],
    }
    not_designated = {
        "build": ["src/build", "build.py", "Build/x.py"],
        "**/tests": ["a/testsx/c.py"],
        "*.py": ["a/b.py"],
        "web/**/tests.php": ["web/tests.phpx", "x/web/tests.php"],
        "a?c": ["a/c", "ac"],
        "tickets/T-[0-9][0-9]*.md": ["tickets/T-0x.md", "tickets/T-[0-9][0-9].md"],
        "[!.]*.py": [".a.py", "/a.py"],
    }
    for pattern, rels in designated.items():
        for rel in rels:
            assert root.designates(rel, [pattern]), (pattern, rel)
    for pattern, rels in not_designated.items():
        for rel in rels:
            assert not root.designates(rel, [pattern]), (pattern, rel)


def test_a_file_open_elsewhere_is_replaced_once_it_is_free(tmp_path: Path, monkeypatch):
    """T-0210: Windows refuses to replace a file another program has open, for milliseconds as a rule."""
    file, refused, replace = tmp_path / "REPORT.md", [], root.os.replace
    monkeypatch.setattr(root.time, "sleep", lambda _: None)

    def refuse(times: int) -> None:
        refused.clear()

        def tried(old, new):
            refused.append(new)
            if len(refused) <= times:
                raise PermissionError(5, "Access is denied")
            replace(old, new)
        monkeypatch.setattr(root.os, "replace", tried)

    refuse(3)
    root.write(file, "é\n")
    assert file.read_bytes() == "é\n".encode() and len(refused) == 4
    refuse(1000)
    with pytest.raises(PermissionError):
        root.write(file, "new")
    assert file.read_bytes() == "é\n".encode()
    assert [f.name for f in tmp_path.iterdir()] == ["REPORT.md"]  # no temporary file left

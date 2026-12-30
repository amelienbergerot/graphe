"""The host project's root (T-0003) and its files (T-0004).

The root: GRAPHE_ROOT, else the git repository of the current directory,
else that directory. GRAPHE_ROOT serves a host's reference test (its frozen
tree), and the tool's tests.

The files: those git tracks, plus untracked files that are not ignored,
minus those that `exclude` (graphe.toml, at the root, optional) designates.
Each goes to the reader of its extension; a file no reader takes is ignored.

An external program a reader runs (T-0005): the `executable` key of the
reader's section (`[godot]`), relative to the root; else the PATH; else
nothing, with a warning that names the key.

The other keys of graphe.toml (T-0009): `displayed_text`, the pattern of the
call that displays a text, and `[documents]`, `patterns` and `identifier`
(T-0010, core.py); `[tickets] github`, the host's GitHub issues as its
tickets (T-0095, issues.py); `[communities]`, `separate` and `strip_prefixes`
(cli.py); `[[extensions]]` (docs/contribution.md); `[c] test_macros`, the
host's gtest macros (T-0144, generic.py).
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import time
import tomllib
from pathlib import Path

def root() -> Path:
    if os.environ.get("GRAPHE_ROOT"):
        return Path(os.environ["GRAPHE_ROOT"]).resolve()
    try:
        r = subprocess.run(["git", "rev-parse", "--show-toplevel"], capture_output=True, text=True, timeout=10)
        if r.returncode == 0 and r.stdout.strip():
            return Path(r.stdout.strip()).resolve()
    except (OSError, subprocess.SubprocessError):
        pass
    return Path.cwd().resolve()


ROOT = root()
OUTPUT = ROOT / "graphe"  # the output: never read as a host file (its cache/ serves the Python reader)
CONFIGURATION = "graphe.toml"
# Where graphe.toml, the local extensions and the programs it names are: the host, but for a version `graphe diff` reads
# with another's (diff.py).
CONFIGURED = Path(os.environ.get("GRAPHE_CONFIGURED") or ROOT)


def configuration(root: Path = ROOT) -> dict:
    path = (CONFIGURED if root == ROOT else root) / CONFIGURATION
    return tomllib.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}


def designates(rel: str, patterns: list[str]) -> bool:
    """True if one of the patterns designates `rel`: `build`, the build/ folder at the root; `**/tests`, any tests/
    folder. Serves `exclude` and `[documents] patterns`."""
    return any(re.fullmatch(glob(m), rel + "/") for m in patterns)


def glob(pattern: str) -> str:
    """T-0169: the regex of `pattern` and what it holds, over a path followed by `/`: `*`, `?`, `[...]` and `[!...]`
    within a folder, `**` zero or more folders (PurePath.full_match's, 3.13 only)."""
    folders = [f for f in pattern.split("/") if f not in ("", ".")]
    return "".join("(?:[^/]+/)*" if f == "**" else re.sub(GLOB, _regex, f) + "/" for f in folders) + ".*"


GLOB = re.compile(r"\*|\?|\[(!?)([^\]]+)\]|[^*?\[]+|\[")


def _regex(token: re.Match) -> str:
    t = token[0]
    if t == "*":
        return "[^/]*"
    if t == "?":
        return "[^/]"
    if token[2]:  # a class; its `\`, `[`, `^` and set operators taken literally, as fnmatch does
        return ("[^/" if token[1] else "[") + re.sub(r"([\\\[^&~|])", r"\\\1", token[2]) + "]"
    return re.escape(t)


def listing(root: Path = ROOT) -> set[str]:
    """What git lists of the host, relative: one walk, which a build makes once and serves every suffix (T-0087)."""
    r = subprocess.run(["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"], cwd=root,
                       capture_output=True, text=True, encoding="utf-8", timeout=60)
    if r.returncode:
        raise RuntimeError(f"{root} is not a git repository: graphe reads the files git tracks")
    return set(r.stdout.split("\0"))


def excluded(root: Path = ROOT) -> list[str]:
    """The patterns of what graphe never reads: its output, and `exclude`."""
    return [OUTPUT.name, *configuration(root).get("exclude", [])]


def files(suffix: str, root: Path = ROOT, listed: set[str] | None = None) -> list[Path]:
    """The host's files that end with `suffix` (`.py`), sorted; taken from `listed`, `listing(root)`, when given."""
    patterns = excluded(root)
    # Sorted Paths, like the old rglob: the reading order does not change.
    return sorted(root / rel for rel in (listing(root) if listed is None else listed)
                  if rel.endswith(suffix) and not designates(rel, patterns) and (root / rel).is_file())


def executable(section: str, name: str, root: Path = ROOT) -> Path | None:
    """A reader's program `name`: `[section] executable` of graphe.toml, else the PATH, else None."""
    given = configuration(root).get(section, {}).get("executable")
    if given:
        if (path := (CONFIGURED if root == ROOT else root) / given).is_file():  # an absolute path stays absolute
            return path
        print(f"graphe: {path} not found ([{section}] executable, {CONFIGURATION})", file=sys.stderr)
    if found := shutil.which(name):
        return Path(found)
    print(f"graphe: {name} not found, neither by [{section}] executable in {CONFIGURATION} nor in the PATH:"
          f" the reader goes on without it", file=sys.stderr)
    return None


def write(path: Path, text: str) -> None:
    """Writes alongside then replaces: two builds in a row never leave a half-written file. T-0210: Windows refuses to
    replace a file another program has open (an editor, an antivirus, the hook): tried again for 2.5 s."""
    import tempfile  # noqa: PLC0415 - the hook imports this module and writes nothing by it
    with tempfile.NamedTemporaryFile("wb", dir=path.parent, delete=False, suffix=".tmp") as f:
        f.write(text.encode("utf-8"))
    for attempt in range(9):
        try:
            return os.replace(f.name, path)
        except OSError as e:
            if attempt == 8 or not isinstance(e, PermissionError):
                os.unlink(f.name)
                raise
        time.sleep(0.01 * 2 ** attempt)

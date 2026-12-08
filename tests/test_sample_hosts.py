"""T-0146: scripts/sample_hosts.py reads the hosts pinned in docs/sample-hosts.md and diffs a host's graph."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("sample_hosts", REPO / "scripts" / "sample_hosts.py")
sample_hosts = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(sample_hosts)


def test_every_host_of_the_document_is_pinned_to_a_commit():
    pinned = sample_hosts.hosts(sample_hosts.DOC.read_text(encoding="utf-8"))
    assert {"django", "protobuf", "rails", "okio", "duckdb", "flatbuffers"} <= set(pinned)
    assert len(pinned) == 26
    assert all(url.startswith("https://github.com/") and len(commit) == 40 for url, commit in pinned.values())


def test_a_section_without_its_url_gives_no_host():
    doc = "## a\n\n- **URL**: https://github.com/o/A\n- **Commit**: `" + "1" * 40 + "`\n\n## b\n\n- **Commit**: `" \
          + "2" * 40 + "`\n"
    assert sample_hosts.hosts(doc) == {"a": ("https://github.com/o/A", "1" * 40)}


def _graph(path: Path, nodes: list[str], links: list[tuple[str, str, list[str]]]) -> Path:
    path.write_text(json.dumps({"nodes": [{"id": n} for n in nodes],
                                "links": [{"source": s, "target": t, "relations": r} for s, t, r in links]}),
                    encoding="utf-8")
    return path


def test_the_diff_counts_nodes_and_links_per_relation(tmp_path: Path):
    last = _graph(tmp_path / "last.json", ["a", "b"], [("a", "b", ["calls", "references"])])
    new = _graph(tmp_path / "new.json", ["a", "b", "c"], [("a", "b", ["calls"]), ("a", "c", ["calls"]),
                                                         ("c", "gone", ["imports"])])
    assert sample_hosts.diff(last, new) == ("nodes 3, links 3, dangling 1; nodes +1 -0; "
                                            "calls +1 -0, imports +1 -0, references +0 -1")
    assert sample_hosts.diff(None, last) == "nodes 2, links 2, dangling 0; no last graph"
    assert sample_hosts.diff(last, last).endswith("links identical")

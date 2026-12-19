"""T-0168: scripts/accuracy.py draws call sites without graphe's readers, reads a labeller's answer and scores a graph."""

from __future__ import annotations

import importlib.util
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("accuracy", REPO / "scripts" / "accuracy.py")
accuracy = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(accuracy)


def _drawn(rel: str, text: str) -> list[tuple[int, str]]:
    return [(s["line"], s["callee"]) for s in accuracy.calls_in(rel, text)]


def test_python_calls_are_every_call_expression_by_the_line_of_its_name():
    text = "import os\n\ndef f(x):\n    g(x).h(\n        os.path.join('a'))\n    return Foo()\n"
    assert sorted(_drawn("a/b.py", text)) == [(4, "g"), (4, "h"), (5, "join"), (6, "Foo")]


def test_a_file_that_does_not_parse_gives_no_site():
    assert accuracy.calls_in("a.py", "def f(:\n    g()\n") == []


def test_go_calls_are_call_expressions_a_chain_by_its_name_s_line():
    text = "package a\n\nfunc f() {\n\tg()\n\tx.\n\t\tM(fmt.Sprint(1))\n\tfunc() {}()\n}\n"
    sites = accuracy.calls_in("a/b.go", text)
    assert sorted((s["line"], s["callee"]) for s in sites) == [(4, "g"), (6, "M"), (6, "Sprint"), (7, "")]
    assert next(s for s in sites if s["callee"] == "M")["start"] == 5


def test_java_calls_are_method_invocations_not_constructions():
    text = "class A {\n  A() { super(); }\n  void f() {\n    g(new B());\n    this.h().k();\n  }\n}\n"
    assert sorted(_drawn("A.java", text)) == [(4, "g"), (5, "h"), (5, "k")]


def test_rust_calls_are_call_expressions_a_chain_by_its_name_s_line_a_macro_no_site():
    text = "fn f() {\n    g(1);\n    a::b::h::<u8>(x\n        .\n        m());\n    println!(\"{}\", k());\n    x.n::<T>();\n}\n"
    sites = accuracy.calls_in("src/a.rs", text)
    assert sorted((s["line"], s["callee"]) for s in sites) == [(2, "g"), (3, "h"), (5, "m"), (7, "n")]
    assert next(s for s in sites if s["callee"] == "m")["start"] == 3


def test_kotlin_calls_are_call_expressions_a_chain_by_its_name_s_line_a_trailing_lambda_a_call():
    text = "fun f() {\n    run { h() }\n    t(1) { 2 }\n    x?.m(2)\n    a.b\n        .n<T>()\n    Foo(x)\n    v()()\n}\n"
    sites = accuracy.calls_in("src/A.kt", text)
    assert sorted((s["line"], s["callee"]) for s in sites) == [
        (2, "h"), (2, "run"), (3, "t"), (4, "m"), (6, "n"), (7, "Foo"), (8, ""), (8, "v")]
    assert next(s for s in sites if s["callee"] == "n")["start"] == 5
    assert accuracy.calls_in("src/A.kt", "fun f( {\n    g()\n}\n") == []


def test_a_labeller_s_answer_is_the_last_json_block_of_its_reply():
    reply = 'Reading...\n```json\n[{"site": "a.py:3:5", "target": "b.py:10", "reason": "imported", "needed": "name"}, ' \
            '{"site": "a.py:4:1", "target": "outside", "reason": "os.path", "needed": "name"}]\n```\n'
    assert accuracy.answer(reply) == {
        "a.py:3:5": {"target": "b.py:10", "reason": "imported", "needed": "name"},
        "a.py:4:1": {"target": "outside", "reason": "os.path", "needed": "name"}}


def test_a_malformed_answer_labels_nothing():
    assert accuracy.answer("no json here") == {}
    assert accuracy.answer('```json\n[{"site": "a.py:1:1", "target": "b.py", "reason": "", "needed": "name"}]\n```') \
        == {}
    assert accuracy.answer('```json\n[{"site": "a.py:1:1", "target": 12}\n```') == {}


def _node(nid, name, kind, rel, start, end=None):
    node = {"id": nid, "name": name, "kind": kind, "source_file": rel, "source_location": f"L{start}"}
    return node | ({"end": end} if end else {})


GRAPH = {
    "nodes": [_node("a", "a.py", "file", "a.py", 1), _node("b", "b.py", "file", "b.py", 1),
              _node("f", "f", "function", "a.py", 1, 9),
              _node("C", "C", "class", "b.py", 1, 30), _node("C.m", "C.m", "method", "b.py", 2, 5),
              _node("C.run", "C.run", "method", "b.py", 6, 9),
              _node("D.run", "D.run", "method", "b.py", 12, 15), _node("E.go", "E.go", "method", "b.py", 20),
              _node("E.go2", "E.go", "overload", "b.py", 20, 22), _node("E.go3", "E.go", "overload", "b.py", 23, 25)],
    "links": [
        {"source": "f", "target": "C.m", "relations": ["calls"], "confidence": "EXTRACTED",
         "locations": ["a.py:2"]},  # right
        {"source": "f", "target": "C.run", "relations": ["calls"], "confidence": "INFERRED",
         "locations": ["a.py:3"]},  # false, narrowed: `run` borne by two
        {"source": "f", "target": "C", "relations": ["uses"], "confidence": "EXTRACTED",
         "locations": ["a.py:4"]},  # right: a class called
        {"source": "f", "target": "E.go", "relations": ["calls"], "confidence": "INFERRED",
         "locations": ["a.py:5", "a.py:7"]},  # right at 5 (the group of the labelled overload), false at 7: outside
        {"source": "f", "target": "C.m", "relations": ["references"], "confidence": "EXTRACTED",
         "locations": ["a.py:6"]},  # not a call's link
    ]}


def test_a_class_called_scores_by_its_references_link():
    graph = GRAPH | {"links": [{"source": "f", "target": "C", "relations": ["references"], "confidence": "INFERRED",
                                "locations": ["a.py:4"]}]}
    assert accuracy.score(graph, [_labelled(4, "C", "b.py:1")])["recall"]["all"] == (1, 1)


def _labelled(line, callee, target, needed="name"):
    return {"file": "a.py", "line": line, "col": 1, "callee": callee, "target": target, "reason": "",
            "needed": needed}


def test_the_score_counts_right_links_and_reached_sites_per_confidence():
    sites = [_labelled(2, "m", "b.py:2"), _labelled(3, "run", "b.py:12", "type"), _labelled(4, "C", "b.py:1"),
             _labelled(5, "go", "b.py:23"), _labelled(6, "m", "b.py:2", "framework"),
             _labelled(7, "go", "outside"), _labelled(8, "h", "dynamic"), _labelled(9, "k", "b.py:40"),
             _labelled(9, "x", None)]
    s = accuracy.score(GRAPH, sites)
    assert s["sites"] == {"drawn": 9, "labelled": 8, "in-host": 6, "outside": 1, "dynamic": 1, "no node": 1}
    assert s["precision"] == {"all": (3, 5), "EXTRACTED": (2, 2), "INFERRED": (1, 3),
                              "INFERRED by narrowing": (0, 1), "INFERRED by a unique name": (1, 2)}
    assert s["recall"] == {"all": (3, 6), "EXTRACTED": (2, 6), "INFERRED": (1, 6)}
    assert [(w["line"], w["why"]) for w in s["wrong"]] == [(3, "false"), (6, "missed"), (7, "false"), (9, "missed")]


def test_a_link_to_a_definition_of_the_same_name_in_another_file_is_false():
    graph = {"nodes": GRAPH["nodes"] + [_node("C.m@c", "C.m", "method", "c.py", 2, 5)],
             "links": [{"source": "f", "target": "C.m@c", "relations": ["calls"], "confidence": "EXTRACTED",
                        "locations": ["a.py:2"]}]}
    s = accuracy.score(graph, [_labelled(2, "m", "b.py:2")])
    assert (s["precision"]["all"], s["recall"]["all"]) == ((0, 1), (0, 1))


def test_a_chain_s_call_is_found_at_any_line_from_its_start_to_its_name():
    site = _labelled(4, "m", "b.py:2") | {"start": 2}
    assert accuracy.score(GRAPH, [site])["recall"]["all"] == (1, 1)

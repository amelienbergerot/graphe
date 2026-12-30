"""The Java reader (T-0180): its imports, its package and its classes' inheritance, over the JVM family's nodes."""
from __future__ import annotations

from pathlib import Path

from test_generic import Project

from graphe import generic
from graphe.readers import READERS


def _calls(contribution: dict) -> dict[tuple[str, str], str]:
    return {(e["source"], e["target"]): e["confidence"] for e in contribution["links"] if e["relation"] == "calls"}


def _verdicts(contribution: dict) -> dict[str, str]:
    return {f"{s['file']}:{s['line']}": s["verdict"] for s in contribution["sites"]}


def test_a_bare_java_call_goes_up_its_class_s_chain_of_host_classes(tmp_path: Path):
    """guava's `e0()` (T-0168): a bare call to the nearest `f` up the class's `extends`, an abstract one too, then up
    its outer classes'; a chain through a class outside the host that defines no `f` of the host is `external`, a
    namesake elsewhere in the host notwithstanding, but for a name the file imports statically, one by one."""
    project = Project(tmp_path, {
        "a/Base.java": """\
            package a;

            public abstract class Base extends Root {
                protected abstract void make();
            }
            """,
        "a/Root.java": """\
            package a;

            public class Root {
                protected final int e0() { return 0; }
            }
            """,
        "b/Child.java": """\
            package b;

            import a.Base;

            class Child extends Base {
                void t() {
                    e0();
                    make();
                    this.helper();
                    hashCode();
                }
                private void helper() {}
                class Inner {
                    void i() { e0(); }
                }
            }
            """,
        "c/CaseTest.java": """\
            package c;

            import junit.framework.TestCase;
            import static c.Asserts.check;

            class CaseTest extends TestCase {
                void testIt() { assertEquals(1, 1); }
                void testCheck() { check(); }
            }
            """,
        "c/Asserts.java": """\
            package c;

            class Asserts {
                static void assertEquals(int a, int b) {}
                static void check() {}
            }
            """,
    })
    java = READERS["java"](project)
    calls = _calls(java)
    assert calls[("b_child_java_child_t", "a_root_java_root_e0")] == "EXTRACTED"
    assert calls[("b_child_java_child_t", "a_base_java_abstract_base_make")] == "EXTRACTED"
    assert calls[("b_child_java_child_t", "b_child_java_child_helper")] == "EXTRACTED"
    assert calls[("b_child_java_child_inner_i", "a_root_java_root_e0")] == "EXTRACTED"
    assert not [t for s, t in calls if s == "c_casetest_java_casetest_testit"]
    assert calls[("c_casetest_java_casetest_testcheck", "c_asserts_java_asserts_check")] == "EXTRACTED"
    verdicts = _verdicts(java)
    assert verdicts["b/Child.java:10"] == "external"  # `Object`'s
    assert verdicts["c/CaseTest.java:7"] == "external"  # `TestCase`'s


def test_a_java_class_s_static_call_is_resolved_by_the_file_s_imports_and_package(tmp_path: Path):
    """`C.f()` through a single-type import, an on-demand one, the file's package; `f()` through a static import,
    single or on demand; all sure. A class outside the host is `external`, never linked to a host namesake; an
    unresolved name (a Kotlin file's class, `FooKt` or its `@file:JvmName`, moshi's) is linked by name, as before."""
    project = Project(tmp_path, {
        "p/Range.java": """\
            package p;

            public class Range {
                public static Range closed() { return null; }
            }
            """,
        "q/Floats.java": """\
            package q;

            public class Floats {
                public static String join() { return ""; }
            }
            """,
        "q/Maps.java": """\
            package q;

            public class Maps {
                public static void immutableEntry() {}
            }
            """,
        "r/Checks.java": """\
            package r;

            public class Checks {
                public static void checkNotNull() {}
            }
            """,
        "r/Util.java": """\
            package r;

            public class Util {
                public static void asList() {}
            }
            """,
        "p/Tool.kt": """\
            package p

            fun fromKotlin() {}
            """,
        "p/Testing.kt": """\
            @file:JvmName("MoshiTesting")
            package p

            fun jsonValueWriter() {}
            """,
        "p/User.java": """\
            package p;

            import java.util.Arrays;
            import q.*;
            import r.Checks;
            import static q.Maps.immutableEntry;
            import static r.Checks.*;

            class User {
                void u() {
                    Range.closed();
                    Floats.join();
                    Checks.checkNotNull();
                    immutableEntry();
                    checkNotNull();
                    Arrays.asList();
                    ToolKt.fromKotlin();
                    MoshiTesting.jsonValueWriter();
                }
            }
            """,
    })
    java = READERS["java"](project)
    calls = _calls(java)
    user = "p_user_java_user_u"
    assert calls[(user, "p_range_java_range_closed")] == "EXTRACTED"
    assert calls[(user, "q_floats_java_floats_join")] == "EXTRACTED"
    assert calls[(user, "r_checks_java_checks_checknotnull")] == "EXTRACTED"
    assert calls[(user, "q_maps_java_maps_immutableentry")] == "EXTRACTED"
    assert calls[(user, "p_tool_kt_fromkotlin")] == "INFERRED"
    assert calls[(user, "p_testing_kt_jsonvaluewriter")] == "INFERRED"
    assert (user, "r_util_java_util_aslist") not in calls
    assert _verdicts(java)["p/User.java:16"] == "external"


def test_a_class_declared_in_two_source_trees_is_the_caller_s_nearest(tmp_path: Path):
    """guava's `android/` and root trees: a class path declared twice is taken in the tree that shares the longest
    folder with the caller, else in the shortest source root; a tie is no link."""
    range_ = """\
        package p;

        public class Range {
            public static Range closed() { return null; }
        }
        """
    user = """\
        package p;

        class User {
            void u() { Range.closed(); }
        }
        """
    project = Project(tmp_path, {
        "android/lib/src/p/Range.java": range_,
        "lib/src/p/Range.java": range_,
        "gwt/src-super/p/super/p/Range.java": range_,
        "android/tests/p/User.java": user,
        "tests/p/User.java": user,
        "one/p/Range.java": range_.replace("package p;", "package x.p;"),
        "two/p/Range.java": range_.replace("package p;", "package x.p;"),
        "three/p/User.java": user.replace("package p;", "package x.p;"),
    })
    calls = _calls(READERS["java"](project))
    assert calls[("android_tests_p_user_java_user_u", "android_lib_src_p_range_java_range_closed")] == "EXTRACTED"
    assert calls[("tests_p_user_java_user_u", "lib_src_p_range_java_range_closed")] == "EXTRACTED"
    assert not [t for s, t in calls if s == "three_p_user_java_user_u"]


def test_the_java_reader_s_nodes_are_the_generic_reader_s_and_kotlin_reaches_java(tmp_path: Path):
    """T-0042's family through the reader: a Kotlin call to a Java method is linked, for sure since T-0141."""
    project = Project(tmp_path, {
        "src/Foo.java": """\
            class Foo {
                long nativeHandle() { return 0; }
            }
            """,
        "src/Foo.kt": """\
            class Bar {
                fun m() {
                    Foo().nativeHandle()
                }
            }
            """,
    })
    java, jvm = READERS["java"](project), generic.contribute(generic.JVM, project)
    assert java["nodes"] == jvm["nodes"]
    assert _calls(java) == {("src_foo_kt_bar_m", "src_foo_java_foo_nativehandle"): "EXTRACTED"}


def test_a_class_whose_file_does_not_parse_is_no_outside_one(tmp_path: Path):
    """guava's `Preconditions.java` until T-0195 (here an annotated varargs still not read, its `shortcut:`):
    `Preconditions.check()` from its package is left to the name, never `external`."""
    project = Project(tmp_path, {
        "p/Preconditions.java": """\
            package p;

            public class Preconditions {
                public static void check(Object @Size((3)) ... args) {}
            }
            """,
        "p/User.java": """\
            package p;

            class User {
                void u() { Preconditions.check(); }
            }
            """,
        "q/Other.java": """\
            package q;

            class Other {
                static void check() {}
            }
            """,
    })
    assert _verdicts(READERS["java"](project))["p/User.java:4"] == "ours?"


def _named(contribution: dict, rel: str) -> dict[tuple[int, str], str]:
    """A file's sites' verdicts by their line and name: a line may hold several (a chain)."""
    return {(s["line"], s["name"]): s["verdict"] for s in contribution["sites"] if s["file"] == rel}


def test_a_send_on_a_variable_is_linked_by_its_declared_type(tmp_path: Path):
    """T-0181: `x.f()` by the declared type of `x`, a local, a parameter, a field (its own class's, or inherited from a
    host class), `this.x`; `f` on that type or up its chain, sure. A namesake elsewhere never wins, a type outside the
    host (`String`, `java.util.List`) is `external`, a type parameter is left to the name."""
    project = Project(tmp_path, {
        "p/Shape.java": """\
            package p;

            public abstract class Shape {
                public abstract double area();
                public void draw() {}
            }
            """,
        "p/Circle.java": """\
            package p;

            public class Circle extends Shape {
                public double area() { return 1; }
            }
            """,
        "p/Square.java": """\
            package p;

            public class Square extends Shape {
                public double area() { return 2; }
                public void length() {}
                public void fill() {}
            }
            """,
        "p/Holder.java": """\
            package p;

            public class Holder {
                protected Circle held;
            }
            """,
        "p/User.java": """\
            package p;

            import java.util.List;

            class User<T> extends Holder {
                private Square square;
                void u(Circle c, String s, List<Square> all, T t) {
                    Shape shape = c;
                    shape.area();
                    c.draw();
                    square.area();
                    this.square.area();
                    held.area();
                    s.length();
                    all.size();
                    t.fill();
                    {
                        Circle x = c;
                        x.area();
                    }
                    {
                        Square x = square;
                        x.area();
                    }
                }
            }
            """,
    })
    java = READERS["java"](project)
    calls, named = _calls(java), _named(java, "p/User.java")
    user = "p_user_java_user_u"
    assert calls[(user, "p_shape_java_abstract_shape_area")] == "EXTRACTED"
    assert calls[(user, "p_shape_java_shape_draw")] == "EXTRACTED"
    assert calls[(user, "p_square_java_square_area")] == "EXTRACTED"
    assert calls[(user, "p_circle_java_circle_area")] == "EXTRACTED"
    assert (user, "p_square_java_square_length") not in calls
    assert [named[site] for site in ((9, "area"), (11, "area"), (12, "area"), (13, "area"), (14, "length"),
                                     (15, "size"), (19, "area"), (23, "area"))] == \
        ["ours", "ours", "ours", "ours", "external", "external", "ours", "ours"]
    assert calls[(user, "p_square_java_square_fill")] == "INFERRED"  # a type parameter's: by name, as before


def test_a_send_on_a_call_s_result_is_linked_by_its_declared_return_type(tmp_path: Path, monkeypatch):
    """T-0181: a chain by each call's declared return type, a builder's self type `B` (`B extends Builder<B>`) the
    receiver's; a static call's, a field's (`Graph.directed()`, `Holder.INSTANCE`), `var`'s. A method outside the
    host (`List.get`) or returning a type parameter leaves its result to the name."""
    project = Project(tmp_path, {
        "p/Builder.java": """\
            package p;

            public abstract class Builder<B extends Builder<B>> {
                public B named(String n) { return null; }
                public abstract Object build();
            }
            """,
        "p/Graph.java": """\
            package p;

            public class Graph extends Builder<Graph> {
                public static final Graph INSTANCE = null;
                public static Graph directed() { return null; }
                public Graph loops() { return this; }
                public Object build() { return null; }
                public <T> T cast() { return null; }
            }
            """,
        "p/Order.java": """\
            package p;

            public class Order {
                public static <T extends Comparable<? super T>> T max(T a, T b) { return a; }
                public <E extends Enum<E>> E pick() { return null; }
            }
            """,
        "p/Tree.java": """\
            package p;

            public class Tree {
                public Object build() { return null; }
                public void grow() {}
            }
            """,
        "p/User.java": """\
            package p;

            import java.util.List;

            class User {
                void u(List<Tree> trees) {
                    Graph.directed().loops().build();
                    new Graph().named("a").build();
                    Graph.INSTANCE.loops();
                    var g = Graph.directed();
                    g.build();
                    trees.get(0).grow();
                    Graph.directed().cast().grow();
                    new Graph().loops().loops().loops().loops().loops().loops().build();
                }
            }
            """,
        "p/Case.java": """\
            package p;

            import junit.framework.TestCase;

            class Case extends TestCase {
                void t() {
                    Graph.directed().build();
                    Order.max(null, null).build();
                    new Order().pick().build();
                }
            }
            """,
    })
    java = READERS["java"](project)
    calls, named = _calls(java), _named(java, "p/User.java")
    user = "p_user_java_user_u"
    assert calls[(user, "p_graph_java_graph_build")] == "EXTRACTED"
    assert (user, "p_tree_java_tree_build") not in calls
    assert [named[site] for site in ((7, "build"), (8, "build"), (9, "loops"), (11, "build"))] == ["ours"] * 4
    assert calls[(user, "p_tree_java_tree_grow")] == "INFERRED"
    assert named[12, "grow"] == named[13, "grow"] == "ours?"
    assert named[14, "build"] == "ours"  # a chain longer than a site's text (60 characters)
    case = _named(java, "p/Case.java")
    assert case[7, "build"] == "ours"  # a class's name, in a class that extends junit's
    # a type parameter bound by itself but not by its class (`Comparable<? super T>`, `Enum<E>`) is no self type
    assert case[8, "build"] == case[9, "build"] == "common"  # left to the name
    # the receivers read over processes, past the generic reader's threshold (ADR 0005): the same contribution
    monkeypatch.setattr(generic, "SPLIT_BYTES", 0)
    assert READERS["java"](project) == java


def test_a_java_send_on_a_value_never_reaches_a_kotlin_file_s_function(tmp_path: Path):
    """T-0139: to Java, a function or an extension of a Kotlin file is a static method of the file's class. So protobuf's
    `container.getValue().unpack(..)`, on a class generated at build time, is not the extension `ProtoAny.unpack`;
    `AnysKt.unpack(..)`, the class `@file:JvmName` names and a static import still reach it, by name. A name that a
    method, or an extension declared in a class, bears too is left to the name."""
    java = READERS["java"](Project(tmp_path, {
        "m/Anys.kt": """\
            package m

            class Holder {
                fun member() {}
                fun String.inside() {}
            }
            fun ProtoAny.unpack() {}
            fun plain() {}
            """,
        "m/Named.kt": """\
            @file:JvmName("Tool")
            package m

            fun ProtoAny.renamed() {}
            """,
        "m/Use.java": """\
            package m;

            import static m.AnysKt.plain;
            import gen.TestAny;

            class Use {
                void go(TestAny container, String s) {
                    container.getValue().unpack();
                    container.getValue().plain();
                    container.value.inner.renamed();
                    container.getValue().member();
                    container.getValue().inside();
                    container.getValueOfTheFirstOne().getValueOfTheSecondOne().unpack();
                    AnysKt.unpack(container.getValue());
                    m.AnysKt.unpack(container.getValue());
                    Tool.renamed(container.getValue());
                    plain();
                }
            }
            """}))
    settled = _named(java, "m/Use.java")
    for line, name in ((8, "unpack"), (9, "plain"), (10, "renamed"), (13, "unpack")):
        assert settled[line, name] == "external"
    for line, name in ((11, "member"), (12, "inside"), (14, "unpack"), (15, "unpack"), (16, "renamed"), (17, "plain")):
        assert settled[line, name] == "ours?"


def test_a_java_send_reaches_a_kotlin_class_by_its_receiver_s_type(tmp_path: Path):
    """T-0181: a receiver of a Kotlin class of the host goes to its method, or one up its chain; a Kotlin property
    (moshi's `reader.getPath()`, `JsonReader.path`) has no node, so no link, never the namesake by name; a library's
    type (protobuf's `Any`, T-0139) is `external`, never Kotlin's `ProtoAny.unpack`."""
    project = Project(tmp_path, {
        "m/JsonReader.kt": """\
            package m

            abstract class JsonReader : Closeable {
                val path: String = ""
                fun peek(): Int = 0
            }
            """,
        "m/BufferedReader.kt": """\
            package m

            class BufferedReader : JsonReader() {
                fun skip() {}
            }
            """,
        "m/JsonScope.kt": """\
            package m

            object JsonScope {
                fun getPath(): String = ""
            }
            """,
        "m/ProtoAny.kt": """\
            package m

            class ProtoAny {
                fun unpack() {}
            }
            """,
        "m/Adapter.java": """\
            package m;

            import com.google.protobuf.Any;

            class Adapter {
                void read(JsonReader reader, BufferedReader buffered, Any any) {
                    reader.peek();
                    reader.getPath();
                    buffered.peek();
                    any.unpack();
                }
            }
            """,
    })
    java = READERS["java"](project)
    calls, named = _calls(java), _named(java, "m/Adapter.java")
    adapter = "m_adapter_java_adapter_read"
    assert calls[(adapter, "m_jsonreader_kt_jsonreader_peek")] == "EXTRACTED"
    assert (adapter, "m_jsonscope_kt_jsonscope_getpath") not in calls
    assert (adapter, "m_protoany_kt_protoany_unpack") not in calls
    assert [named[site] for site in ((7, "peek"), (8, "getPath"), (9, "peek"), (10, "unpack"))] == \
        ["ours", "external", "ours", "external"]


def test_a_class_s_supertypes_do_not_depend_on_the_order_its_types_are_read(tmp_path: Path):
    """Review of T-0181 (guava's `ForwardingNavigableSet`): a return type read in a class, named like one of its own
    supertypes (`NavigableSet`), while that class's supertypes are resolved, leaves them whole: the bare call to a
    statically imported `pollNext()` up a chain that reaches `java.util`'s `NavigableSet` is still linked."""
    project = Project(tmp_path, {
        "p/Iterators.java": """\
            package p;

            public class Iterators {
                public static Object pollNext(Object o) { return o; }
            }
            """,
        "p/Forwarding.java": """\
            package p;

            public abstract class Forwarding {}
            """,
        "p/ForwardingSet.java": """\
            package p;

            import static p.Iterators.pollNext;

            import java.util.NavigableSet;

            public abstract class ForwardingSet extends Forwarding implements NavigableSet {
                public NavigableSet descending() { return null; }
                void use() { descending().size(); }
                Object first() { return pollNext(null); }
            }
            """,
    })
    calls = _calls(READERS["java"](project))
    assert calls[("p_forwardingset_java_forwardingset_first", "p_iterators_java_iterators_pollnext")] == "EXTRACTED"


def test_java_s_own_scoping_shadows_what_an_outer_class_or_the_package_declares(tmp_path: Path):
    """Review of T-0180: an inner class's `toString()` is its own `Object`'s, not its outer class's override; a
    supertype's nested class shadows the package's namesake; a single-type import of a host class the reader does not
    know shadows the package's namesake too (left to the name)."""
    project = Project(tmp_path, {
        "b/Base.java": """\
            package b;

            public class Base {
                public static class Builder {
                    public static void make() {}
                }
            }
            """,
        "c/Builder.java": """\
            package c;

            class Builder {
                static void make() {}
            }
            """,
        "c/Gone.java": """\
            package c;

            class Gone {
                static void f() {}
            }
            """,
        "d/Known.java": """\
            package d;

            class Known {}
            """,
        "c/Child.java": """\
            package c;

            import b.Base;
            import d.Gone;

            class Child extends Base {
                public String toString() { return ""; }
                void t() {
                    Builder.make();
                    Gone.f();
                }
                class Inner {
                    void i() { toString(); }
                }
            }
            """,
    })
    java = READERS["java"](project)
    calls = _calls(java)
    assert calls[("c_child_java_child_t", "b_base_java_base_builder_make")] == "EXTRACTED"
    assert ("c_child_java_child_t", "c_builder_java_builder_make") not in calls
    assert calls.get(("c_child_java_child_t", "c_gone_java_gone_f")) != "EXTRACTED"
    assert ("c_child_java_child_inner_i", "c_child_java_child_tostring") not in calls
    assert _verdicts(java)["c/Child.java:13"] == "external"


def test_a_file_with_an_annotated_varargs_is_read(tmp_path: Path):
    """T-0195: guava's `Preconditions`: the grammar (0.23.5) reads no annotation before `...`; it is blanked, so the
    file's methods are there, and the types its calls go by (the Java reader's own parse)."""
    project = Project(tmp_path, {
        "a/Checks.java": """\
            package a;

            public class Checks {
                static String format(String t, @Nullable Object @Nullable ... args) { return t; }
                static Checks of(Object @a.Size(max = 3) [] x, int @NonNull... rest) { return new Checks(); }
                Checks and() { return this; }
            }
            """,
        "b/User.java": """\
            package b;

            import a.Checks;

            class User {
                void t() {
                    Checks.format("x");
                    Checks.of(null).and();
                }
            }
            """})
    contribution = READERS["java"](project)
    assert contribution["skipped"] == {}
    calls = _calls(contribution)
    assert {t: c for (s, t), c in calls.items() if s == "b_user_java_user_t"} \
        == {f"a_checks_java_checks_{m}": "EXTRACTED" for m in ("format", "of", "and")}

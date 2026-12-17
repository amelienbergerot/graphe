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


def test_the_java_reader_s_nodes_are_the_generic_reader_s_and_kotlin_keeps_its_links(tmp_path: Path):
    """T-0042's family through the reader: a Kotlin call to a Java method is linked by name, as before."""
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
    assert _calls(java) == {("src_foo_kt_bar_m", "src_foo_java_foo_nativehandle"): "INFERRED"}


def test_a_class_whose_file_does_not_parse_is_no_outside_one(tmp_path: Path):
    """guava's `Preconditions.java` (an annotated varargs, BACKLOG.md): `Preconditions.check()` from its package is
    left to the name, as before, never `external`."""
    project = Project(tmp_path, {
        "p/Preconditions.java": """\
            package p;

            public class Preconditions {
                public static void check(@Nullable Object @Nullable ... args) {}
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

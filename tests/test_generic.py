"""The generic reader (T-0030, ADR 0003): its two seams, `read(language, file, source)` and `contribute(project)`."""

from __future__ import annotations

import posixpath
import re
import textwrap
from collections import defaultdict
from pathlib import Path

import networkx as nx
import pytest

from graphe import cli, generic, swift
from graphe.generic import C, CSHARP, JAVA, JVM, KOTLIN, PHP, RUBY, RUST, SWIFT
from graphe.readers import READERS


def _read(language, file: str, source: str):
    """The definitions (kind, name, line) and the uses (kind, name, line, owner's name) an agent would see."""
    definitions, uses, _ = generic.read(language, file, textwrap.dedent(source).encode())
    return ({(d.kind, d.name, d.line) for d in definitions},
            {(u.kind, u.name, u.line, u.owner.name if u.owner else None) for u in uses
             if u.kind not in ("member", "header", "parameter", "modifier")})


def test_a_rust_file_with_a_lifetime_first_in_a_trait_object_is_read_for_its_valid_part():
    """libsignal (T-0040): grammar 0.24.2 rejects `dyn 's + Trait`; the file is read all the same, even the method
    whose signature holds the error."""
    definitions, uses = _read(RUST, "src/tokio.rs", """\
        struct Context;

        impl Context {
            fn run_boxed<'s>(&'s self, make: Box<dyn 's + FnOnce() -> u8>) -> u8 {
                prepare();
                make()
            }

            fn spawn_it(&self) {
                self.run_boxed(Box::new(|| 1));
            }
        }

        fn after() {
            helper();
        }
        """)
    assert definitions == {("class", "Context", 1), ("method", "Context.run_boxed", 4),
                           ("method", "Context.spawn_it", 9), ("function", "after", 14)}
    assert uses == {("call", "prepare", 5, "Context.run_boxed"), ("call", "make", 6, "Context.run_boxed"),
                    ("send", "run_boxed", 10, "Context.spawn_it"), ("send", "new", 10, "Context.spawn_it"),
                    ("call", "helper", 15, "after")}


def test_the_calls_in_a_rust_macros_arguments_are_its_functions():
    """libsignal (T-0112): a macro's arguments, tokens to the grammar, are parsed again as an expression, nested ones
    too; their calls are the enclosing function's, on their own line, the text as written. A code-generating macro
    (`quote!`) and one of its own syntax (a guard in `assert_matches!`) are left; a definition among the arguments is
    none, its calls the enclosing function's."""
    source = """        fn check() {
            assert_eq!(compute(1), Timestamp::from_epoch_millis(2));
            let v = vec![make(),
                         other.build()];
            assert_eq!(vec![a::deep()], x);
            quote! { generated() };
            assert_matches!(r, Ok(x) if x > 0);
            m! { fn inner() { helper() } }
        }
        """
    definitions, uses = _read(RUST, "a/t.rs", source)
    assert definitions == {("function", "check", 1)}
    assert uses == {("call", "compute", 2, "check"), ("send", "from_epoch_millis", 2, "check"),
                    ("call", "make", 3, "check"), ("send", "build", 4, "check"), ("send", "deep", 5, "check"),
                    ("call", "helper", 8, "check")}
    _, read, _ = generic.read(RUST, "a/t.rs", textwrap.dedent(source).encode())
    assert {u.text for u in read} >= {"Timestamp::from_epoch_millis", "other.build", "a::deep"}


def test_a_rust_function_of_an_impl_is_a_method_of_its_type():
    definitions, uses = _read(RUST, "src/t.rs", """\
        struct T;

        impl<K> Display for T<K> {
            fn f(&self) {
                g();
                self.h();
                T::new();
                let _ = T {};
            }
        }

        trait Shape {
            fn area(&self) -> f64 { 0.0 }
            fn sides(&self);
        }

        fn g() {
            println!("x");
        }

        impl<'a> From<&'a U> for &'a mut U {
            fn from(u: &'a U) -> Self { u }
        }
        """)
    assert definitions == {("class", "T", 1), ("method", "T.f", 4), ("class", "Shape", 12),
                           ("method", "Shape.area", 13), ("function", "g", 17), ("class", "U", 21),
                           ("method", "U.from", 22)}
    assert uses == {("call", "g", 5, "T.f"), ("send", "h", 6, "T.f"), ("send", "new", 7, "T.f"),
                    ("reference", "T", 8, "T.f")}



def test_rust_functions_of_one_name_in_a_file_are_one():
    """libsignal (T-0033): `impl Debug for T` and `impl Display for T` both define `fmt`, one `T.fmt`; the `fn f` of two
    `mod`s of one file, one `f`; each declaration an `overload` of its group (T-0157)."""
    definitions, _ = _read(RUST, "src/t.rs", """        impl Debug for T {
            fn fmt(&self) {}
        }
        impl Display for T {
            fn fmt(&self) {}
        }
        mod a { fn f() {} }
        mod b { fn f() {} }
        """)
    assert definitions == {("class", "T", 1), ("method", "T.fmt", 2), ("function", "f", 7), ("overload", "T.fmt", 2),
                           ("overload", "T.fmt", 5), ("overload", "f", 7), ("overload", "f", 8)}
def test_a_java_class_its_methods_and_what_it_builds():
    definitions, uses = _read(JAVA, "src/C.java", """\
        class C extends B implements I {
            C() {
                init();
            }

            void m() {
                list.add(new D());
                this.n();
            }
        }

        interface I {
            void abstractOne();
            default void n() {}
        }
        """)
    assert definitions == {("class", "C", 1), ("method", "C.C", 2), ("method", "C.m", 6), ("class", "I", 12),
                           ("abstract", "I.abstractOne", 13), ("method", "I.n", 14)}
    assert uses == {("reference", "B", 1, "C"), ("reference", "I", 1, "C"), ("call", "init", 3, "C.C"),
                    ("send", "add", 7, "C.m"), ("reference", "D", 7, "C.m"), ("send", "n", 8, "C.m")}


def test_java_overloads_are_one_method_and_a_scoped_type_is_its_last_name():
    """protobuf (T-0033): `o(int)` and `o(String)` are one `A.o`, else every call to it is ambiguous; generated code
    builds and extends `Outer.Inner` and `com.x.D`. Each `o` is also an `overload` of `A.o` (T-0157)."""
    definitions, uses = _read(JAVA, "src/A.java", """        class A extends GeneratedMessage.Builder<A> {
            void o(int i) {
                new com.x.D();
            }

            void o(String s) {
                o(1);
                new Outer.Inner<A>();
            }
        }

        interface AOrBuilder extends I, com.google.protobuf.MessageOrBuilder {}
        """)
    assert definitions == {("class", "A", 1), ("method", "A.o", 2), ("class", "AOrBuilder", 12), ("overload", "A.o", 2),
                           ("overload", "A.o", 6)}
    assert uses == {("reference", "Builder", 1, "A"), ("reference", "D", 3, "A.o"), ("call", "o", 7, "A.o"),
                    ("reference", "Inner", 8, "A.o"), ("reference", "I", 12, "AOrBuilder"),
                    ("reference", "MessageOrBuilder", 12, "AOrBuilder")}


def test_a_java_nested_class_is_outer_dot_inner():
    """protobuf (T-0043): each generated message's `Builder` is `Message.Builder`, else the `Builder`s of one file are
    one class; an anonymous class is named by its type in its enclosing class (T-0103)."""
    definitions, uses = _read(JAVA, "src/Outer.java", """        class Outer {
            void m() { new Inner(); new Runnable() { public void run() { go(); } }; }

            static class Inner {
                void m() { helper(); }

                class Deeper {
                    Deeper() {}
                }
            }
        }

        class Top {}
        """)
    assert definitions == {("class", "Outer", 1), ("method", "Outer.m", 2), ("class", "Outer.Runnable", 2),
                           ("method", "Outer.Runnable.run", 2),
                           ("class", "Outer.Inner", 4), ("method", "Outer.Inner.m", 5),
                           ("class", "Outer.Inner.Deeper", 7), ("method", "Outer.Inner.Deeper.Deeper", 8),
                           ("class", "Top", 13)}
    assert uses == {("reference", "Inner", 2, "Outer.m"), ("reference", "Runnable", 2, "Outer.m"),
                    ("call", "go", 2, "Outer.Runnable.run"), ("call", "helper", 5, "Outer.Inner.m")}


def test_an_anonymous_class_is_named_by_its_type_in_its_enclosing_class_and_is_no_reference_target(tmp_path: Path):
    """protobuf (T-0103): `new Runnable() { .. }` in `A` is the class `A.Runnable`, its methods its own; two of one
    class are one, generic or qualified; Kotlin's `object : Runnable` the same, and a bare `object { }` stays none. The
    built type's references stay the enclosing method's and linked to the host's interface, not to the anonymous class."""
    definitions, uses = _read(JAVA, "src/A.java", """\
        class A { void f() { new Runnable() { public void run() { g(); } }; } }
        class B {
            Comparator<X> c = new java.util.Comparator<X>() { public int compare(X a, X b) { return 0; } };
            void h() { new Runnable() { public void run() {} }; }
        }
        """)
    assert definitions == {("class", "A", 1), ("method", "A.f", 1), ("class", "A.Runnable", 1),
                           ("method", "A.Runnable.run", 1), ("class", "B", 2), ("class", "B.Comparator", 3),
                           ("method", "B.Comparator.compare", 3), ("method", "B.h", 4), ("class", "B.Runnable", 4),
                           ("method", "B.Runnable.run", 4)}
    assert ("call", "g", 1, "A.Runnable.run") in uses and ("reference", "Runnable", 1, "A.f") in uses
    assert ("reference", "Comparator", 3, "B") in uses

    definitions, uses = _read(KOTLIN, "src/k.kt", """\
        class K {
            fun f() {
                val r = object : Runnable, B() {
                    override fun run() { g() }
                }
                val s = object {
                    fun bare() { h() }
                }
            }
        }
        """)
    assert definitions == {("class", "K", 1), ("method", "K.f", 2), ("class", "K.Runnable", 3),
                           ("method", "K.Runnable.run", 4)}
    assert ("call", "g", 4, "K.Runnable.run") in uses and ("call", "h", 7, "K.f") in uses
    assert ("reference", "Runnable", 3, "K.f") in uses
    definitions, _ = _read(KOTLIN, "src/f.kt", """\
        class F {
            val r = object : () -> Unit {
                override fun invoke() {}
            }
        }
        """)
    assert definitions == {("class", "F", 1)}  # in review: a function type names no class, its functions none

    project = Project(tmp_path / "qualified", {
        "src/Retriever.java": "class Retriever {\n    static void get() {}\n}\n",
        "src/A.java": "class A {\n    void f() {\n        new Retriever() { void get() {} };\n    }\n}\n",
        "src/U.java": "class U {\n    void u() {\n        Retriever.get();\n    }\n}\n",
    })
    java = generic.contribute(JAVA, project)  # in review: an anonymous `Retriever`'s `get` is no `Retriever.get()`
    assert ("src_u_java_u_u", "src_retriever_java_retriever_get", "calls") in {
        (e["source"], e["target"], e["relation"]) for e in java["links"]}

    project = Project(tmp_path / "listener", {
        "src/Listener.java": "interface Listener { void on(); }\n",
        "src/A.java": "class A {\n    void f() {\n        new Listener() { public void on() {} };\n    }\n}\n",
        "src/B.java": "class B {\n    Listener l = new Listener() { public void on() {} };\n}\n",
    })
    java = generic.contribute(JAVA, project)
    assert {(e["source"], e["target"]) for e in java["links"] if e["relation"] == "references"} == {
        ("src_a_java_a_f", "src_listener_java_listener"), ("src_b_java_b", "src_listener_java_listener")}


def test_a_cpp_method_defined_outside_its_class_is_named_by_its_innermost_scope():
    """protobuf (T-0034): `ns::Foo::Bar`, `Foo<T>::Bar`, a constructor, a destructor, an operator; a prototype and a
    method declared in its class are not definitions; a file with a macro the grammar does not know is read; an
    anonymous `enum : int` is no class; the macros of `class PROTOBUF_EXPORT Foo` and
    `Get() const ABSL_ATTRIBUTE_LIFETIME_BOUND {` are erased: the grammar would read a function `Foo`, and no `Get`."""
    definitions, uses = _read(C, "src/foo.cc", """        namespace ns {
        class PROTOBUF_EXPORT PROTOBUF_DECLSPEC_EMPTY_BASES Foo : public Base, public ns::Mixin<int> {
          int declared();
          int inline_one() { return helper<int>(); }
          Foo(const Foo&) = default;
        };
        }
        int prototype(int);
        void ns::Foo::Bar() { p->m(); std::move(x); a::b::c(); }
        template <typename T> const T& Foo<T>::Get() const { return new ns::Thing<T>(); }
        Foo::Foo() : x(1) { init(); }
        Foo::~Foo() {}
        bool Foo::operator==(const Foo& o) const { return true; }
        static char** names(void) { return 0; }
        PROTOBUF_EXPORT void exported() { f(); }
        class Bits { enum : int { kA = 1 }; };
        struct URL final { void Parse() {} };
        const T& Holder::Get() const ABSL_ATTRIBUTE_LIFETIME_BOUND { return v(); }
        """)
    assert definitions == {("class", "Foo", 2), ("method", "Foo.inline_one", 4), ("method", "Foo.Bar", 9),
                           ("method", "Foo.Get", 10), ("method", "Foo.Foo", 11), ("method", "Foo.~Foo", 12),
                           ("method", "Foo.operator==", 13), ("function", "names", 14),
                           ("function", "exported", 15), ("class", "Bits", 16),
                           ("class", "URL", 17), ("method", "URL.Parse", 17),
                           ("method", "Holder.Get", 18)}
    assert uses == {("reference", "Base", 2, "Foo"), ("reference", "Mixin", 2, "Foo"),
                    ("call", "helper", 4, "Foo.inline_one"), ("send", "m", 9, "Foo.Bar"),
                    ("send", "move", 9, "Foo.Bar"), ("send", "c", 9, "Foo.Bar"), ("reference", "Thing", 10, "Foo.Get"),
                    ("call", "init", 11, "Foo.Foo"), ("call", "f", 15, "exported"),
                    ("call", "v", 18, "Holder.Get")}


def test_a_cpp_constant_named_like_a_macro_is_kept_and_a_directive_is_blanked():
    """protobuf (T-0115): `erased` blanked any upper-case name with an underscore, the constants too, so
    `enum { CLEAN, MAP_DIRTY }`, `ns::FOO_BAR`, `#if PROTOBUF_RTTI` and a test's suite `TEST(MY_SUITE, N)` left error
    nodes that swallowed what followed. A name after `::`, `(`, `,`, `=`, `case`, `return`, `#define` or `#undef`,
    or before `,`, `=` or `)`, is a constant and kept; an attribute before `;` or across a line is still erased. A
    conditional directive is blanked whole, both branches read, as C#'s."""
    definitions, uses = _read(C, "src/a_test.cc", """\
        class Mixin final {
          ~Mixin() PROTOBUF_FINAL;
          int size() { return 0; }
        };
        T* PROTOBUF_NONNULL
        Make() { return n(); }
        enum State { CLEAN, MAP_DIRTY, REPEATED_DIRTY };
        int g() { return ns::FOO_BAR + h(FOO_BAZ); }
        void Rtti() {
        #if PROTOBUF_RTTI
          a();
        #else
          b();
        #endif
        }
        TEST(MY_SUITE, N) { k(); }
        #undef MY_MACRO
        TEST(S, After) {}
        """)
    assert definitions == {("class", "Mixin", 1), ("method", "Mixin.size", 3), ("function", "Make", 6),
                           ("class", "State", 7), ("function", "g", 8), ("function", "Rtti", 9),
                           ("function", "MY_SUITE.N", 16), ("function", "S.After", 18)}
    assert uses == {("call", "n", 6, "Make"), ("call", "h", 8, "g"), ("call", "a", 11, "Rtti"),
                    ("call", "b", 13, "Rtti"), ("call", "k", 16, "MY_SUITE.N")}


def test_a_cpp_name_qualified_four_levels_deep_is_read_as_a_shorter_one():
    """protobuf (T-0147): a definition, a base class and a `new` qualified four levels deep or more, a leading `::`
    one of them, are read as `ns::C::m` is: the method `C.m`, references to `Base` and `Impl`."""
    definitions, uses = _read(C, "src/impl.cc", """\
        class D : public ::google::protobuf::internal::Base {};
        void google::protobuf::internal::a::C::m() {
          new ::google::protobuf::internal::a::Impl();
        }
        """)
    assert definitions == {("class", "D", 1), ("method", "C.m", 2)}
    assert uses == {("reference", "Base", 1, "D"), ("reference", "Impl", 3, "C.m")}


def test_a_cpp_class_declared_with_an_attribute_macro_with_arguments_is_a_class():
    """protobuf (T-0133): `PROTOBUF_ALIGNAS(8)`, a known attribute with its arguments, is erased as the argument-less
    ones are: `Arena` is a class, `Arena::Create` its method, not a function `Arena` and a function `Create`."""
    definitions, uses = _read(C, "src/arena.h", """\
        class PROTOBUF_EXPORT PROTOBUF_ALIGNAS(8)
        #ifdef __clang__
            ABSL_ATTRIBUTE_WARN_UNUSED
        #endif  // __clang__
            Arena final {
         public:
          static Arena* Create() { return make(); }
        };
        """)
    assert definitions == {("class", "Arena", 5), ("method", "Arena.Create", 7)}
    assert uses == {("call", "make", 7, "Arena.Create")}


def test_a_cpp_macro_statement_the_grammar_does_not_read_is_erased_and_the_tests_after_it_are_read():
    """protobuf (T-0143): `EXPECT_BOOL_FIELD(bool, true, "true");` (a type for an argument) and `EXPECT_DEATH(X env({}),
    ..);` (a declaration) opened an error node that took the tests after them. Erased, they are read; a macro statement
    the grammar reads keeps its calls, a statement's next line is none, and the lines hold. A banner `//////` is read
    in linear time."""
    definitions, uses = _read(C, "src/text_format_unittest.cc", """\
        TEST(TextFormatParserTest, ParseFieldValueFromString) {
          EXPECT_FIELD(int32, Parse(1), "1");  // ///////////////////////////////////////////////////////////
          upb_Array** arr_p =
              UPB_PTR_AT(msg, GetOffset(data), upb_Array*);
          // bool
          EXPECT_BOOL_FIELD(bool, true, "true");
          TEST_REPEATED(nested_enum, int,
                        unittest::TestAllTypes::FOO);
          EXPECT_DEATH(internal::ScopedGlobalConformanceEnvironment env(
                           {/*runner=*/&runner}),
                       "Exactly one");
          Check();
        }

        TEST(TextFormatParserTest, InvalidToken) {
          Expect();
        }
        """)
    assert definitions == {("function", "TextFormatParserTest.ParseFieldValueFromString", 1),
                           ("function", "TextFormatParserTest.InvalidToken", 15)}
    test = "TextFormatParserTest.ParseFieldValueFromString"
    assert uses == {("call", "EXPECT_FIELD", 2, test), ("call", "Parse", 2, test), ("call", "UPB_PTR_AT", 4, test),
                    ("call", "GetOffset", 4, test), ("call", "Check", 12, test),
                    ("call", "Expect", 16, "TextFormatParserTest.InvalidToken")}


def test_cpp_macro_statements_after_an_include_are_erased_as_after_a_statement():
    """protobuf (T-0143): `ABSL_FLAG(bool, ..);` after an `#include` and after `if (c)` is a statement too; the first
    one kept, its error took the class after it."""
    definitions, _ = _read(C, "src/analyze_profile_proto_main.cc", """\
        #include "absl/flags/flag.h"
        ABSL_FLAG(bool, all, false, "Print all fields");
        ABSL_FLAG(std::string, message_filter, "", "Regex match for message name");
        ABSL_FLAG(bool, analysis, false, "Print field analysis");
        ABSL_FLAG(std::string, out_file, "", "If set, will write the output.");

        namespace google::protobuf::compiler::tools {
        class ErrorSink : public DescriptorPool::ErrorCollector {
         public:
          void RecordError() {
            if (c)
              EXPECT_BOOL_FIELD(bool, true, "true");
            Record();
          }
        };
        }  // namespace google::protobuf::compiler::tools
        """)
    assert definitions == {("class", "ErrorSink", 8), ("method", "ErrorSink.RecordError", 10)}


@pytest.mark.parametrize(("line", "kept"), [
    # A constant, kept: each line by one rule of `_C_KEPT_AFTER` or of the names before which a constant stands.
    ("x = ns::A_B + 1;", {"A_B"}), ("#define A_B 1", {"A_B"}), ("#undef A_B", {"A_B"}), ("f(A_B + 1);", {"A_B"}),
    ("f(x,A_B + 1);", {"A_B"}), ("f(x, A_B + 1);", {"A_B"}), ("y=A_B + 1;", {"A_B"}), ("y = A_B + 1;", {"A_B"}),
    ("case A_B:", {"A_B"}), ("return A_B;", {"A_B"}), ("  A_B,", {"A_B"}), ("  A_B = 1,", {"A_B"}),
    ("f(x + A_B);", {"A_B"}),
    # An attribute, erased; and a constant no rule covers (`==`); a macro with arguments is kept, but a known attribute
    # (T-0133), erased with its arguments, and kept where its `#define` names it.
    ("if (x && A_B == y)", set()), ("class PROTOBUF_EXPORT Foo {", set()), ("~C() PROTOBUF_FINAL;", set()),
    ("T* PROTOBUF_NONNULL Make();", set()), ("f(A_B(1));", {"A_B"}),
    ("class PROTOBUF_EXPORT PROTOBUF_ALIGNAS(alignof(T)) Foo {", set()),
    ("#define PROTOBUF_ALIGNAS(n) alignas(n)", {"PROTOBUF_ALIGNAS"}),
])
def test_cpp_erased_keeps_a_constant_and_blanks_an_attribute_macro(line: str, kept: set[str]):
    """protobuf (T-0115): a name made like a macro is a constant, kept, where only a constant stands."""
    erased = C.erased.sub(lambda m: b" " * len(m[0]), line.encode())
    assert len(erased) == len(line.encode())
    assert set(re.findall(rb"\b[A-Z][A-Z0-9]*_[A-Z0-9_]*[A-Z0-9]\b", erased)) == {k.encode() for k in kept}


@pytest.mark.parametrize("line", ["#if PROTOBUF_RTTI", "#  elif X_Y > 2", "#ifdef A_B", "#ifndef A_B_H_",
                                  "#elifdef A_B", "#else", "#endif  // A_B"])
def test_cpp_erased_blanks_a_conditional_directive_whole(line: str):
    """protobuf (T-0115): both branches of an `#if` are read, as C#'s (T-0035)."""
    assert C.erased.sub(lambda m: b" " * len(m[0]), line.encode()) == b" " * len(line)


def test_a_c_function_its_structs_and_a_forward_declaration_that_is_none():
    """upb (T-0034): `UPB_INLINE` erased, a `typedef struct {..} T` is a class `T`, `struct upb_Arena;` no class."""
    definitions, uses = _read(C, "upb/a.c", """        typedef struct { int a; } Anon;
        struct upb_Arena { int b; };
        struct upb_Arena;
        UPB_INLINE void* upb_Arena_Malloc(upb_Arena* a) { return a->alloc(_upb_size(a)); }
        """)
    assert definitions == {("class", "Anon", 1), ("class", "upb_Arena", 2), ("function", "upb_Arena_Malloc", 4)}
    assert uses == {("send", "alloc", 4, "upb_Arena_Malloc"), ("call", "_upb_size", 4, "upb_Arena_Malloc")}


def test_a_csharp_class_its_members_and_both_kinds_of_call():
    """protobuf (T-0035): the upstream `tags.scm` captures only `x.M()`; a bare `F()` is ours too. A base given by
    the `pb::` alias of generated code, a generic or a qualified name is a reference by its last name, as what `new`
    builds; an abstract or interface method without a body is no definition, where Java's is one (T-0081); a constructor is `C.C`."""
    definitions, uses = _read(CSHARP, "src/C.cs", """        namespace N.M {
        sealed partial class C : pb::IMessage<C>, global::System.IEquatable<C>, B {
            C() { Init(); }
            void M() { list.Add(new D()); this.N(); x?.O(); F<int>(1); }
            int L() => new pb::E<int>().P();
            abstract void A();
        }
        interface I { void X(); void Y() {} }
        struct S {}
        enum K {}
        record R(int A) : Q(A);
        }
        """)
    assert definitions == {("class", "C", 2), ("method", "C.C", 3), ("method", "C.M", 4), ("method", "C.L", 5),
                           ("class", "I", 8), ("method", "I.Y", 8), ("class", "S", 9), ("class", "K", 10),
                           ("class", "R", 11)}
    assert uses == {("package", "M", 1, None), ("reference", "IMessage", 2, "C"), ("reference", "IEquatable", 2, "C"), ("reference", "B", 2, "C"),
                    ("call", "Init", 3, "C.C"), ("send", "Add", 4, "C.M"), ("reference", "D", 4, "C.M"),
                    ("send", "N", 4, "C.M"), ("send", "O", 4, "C.M"), ("call", "F", 4, "C.M"),
                    ("reference", "E", 5, "C.L"), ("send", "P", 5, "C.L"),
                    ("reference", "Q", 11, "R")}


def test_a_csharp_nested_class_is_outer_dot_inner():
    """protobuf (T-0043): each generated message's `Types` is `Message.Types`, else the `Types` of one file are one."""
    definitions, uses = _read(CSHARP, "src/Person.cs", """        namespace N {
        public sealed partial class Person {
            public static partial class Types {
                public enum PhoneType { Mobile }
                public sealed partial class PhoneNumber {
                    public void M() { F(); }
                }
            }
        }
        }
        """)
    assert definitions == {("class", "Person", 2), ("class", "Person.Types", 3), ("class", "Person.Types.PhoneType", 4),
                           ("class", "Person.Types.PhoneNumber", 5), ("method", "Person.Types.PhoneNumber.M", 6)}
    assert uses == {("package", "N", 1, None), ("call", "F", 6, "Person.Types.PhoneNumber.M")}


def test_a_csharp_property_is_the_method_c_dot_p_owning_its_accessors_calls():
    """protobuf (T-0041): a generated setter's `CheckNotNull` is `Person.Name`'s, not `Person`'s; `=> expr` and
    `get => expr` too. An auto-property is a node with no call; its initial value's call is its own. An interface's or
    abstract property has no body, as a signature: no node."""
    definitions, uses = _read(CSHARP, "src/Person.cs", """        class Person {
            string name_;
            public string Name {
                get { return name_; }
                set { name_ = ProtoPreconditions.CheckNotNull(value, "value"); }
            }
            int Size => Compute();
            int Id { get => Read(); }
            int Age { get; set; }
            int Tag { get; } = Init();
        }
        interface IPerson { string Name { get; } }
        abstract class Base { public abstract string Name { get; } }
        """)
    assert definitions == {("class", "Person", 1), ("method", "Person.Name", 3), ("method", "Person.Size", 7),
                           ("method", "Person.Id", 8), ("method", "Person.Age", 9), ("method", "Person.Tag", 10),
                           ("class", "IPerson", 12), ("class", "Base", 13)}
    assert uses == {("send", "CheckNotNull", 5, "Person.Name"), ("call", "Compute", 7, "Person.Size"),
                    ("call", "Read", 8, "Person.Id"), ("call", "Init", 10, "Person.Tag")}


def test_a_csharp_preprocessor_directive_cutting_a_base_list_or_an_expression_costs_nothing():
    """protobuf (T-0035): generated code cuts its base list with `#if`, which the grammar does not parse (44 of its
    224 files skipped, 42 of them for that): the directives are erased, both branches read; one expression whose two branches then follow
    each other (`= new[] {1}; new[] {2};`) leaves an error, read all the same."""
    definitions, uses = _read(CSHARP, "src/Person.pb.cs", """        public sealed partial class Person : pb::IMessage<Person>
          #if !GOOGLE_PROTOBUF_REFSTRUCT_COMPATIBILITY_MODE
            , pb::IBufferMessage
          #endif
        {
            void M() {
                var e =
        #if NET5_0_OR_GREATER
                    new[] { 1 };
        #else
                    new[] { 2 };
        #endif
                Check(e);
            }
        }
        """)
    assert definitions == {("class", "Person", 1), ("method", "Person.M", 6)}
    assert uses == {("reference", "IMessage", 1, "Person"), ("reference", "IBufferMessage", 3, "Person"),
                    ("call", "Check", 13, "Person.M")}


def test_a_ruby_class_its_methods_and_its_explicit_calls():
    """protobuf (T-0036): a module is a class, a `class << self` none, `X.class_eval do` reopens `X`
    (well_known_types.rb's `Any.pack`); `b()`, `c arg`, `x.c`, `self.f` are calls; `C.new` and a superclass are
    references by the last name."""
    definitions, uses = _read(RUBY, "lib/c.rb", """\
        module Google::Protobuf
          class C < Google::Protobuf::B
            def initialize(a); b(); d 1; x.c; self.f; Foo::Bar.new(1); end
            def self.s; end
            def x=(v); end
            class << self
              def t; y&.z; end
            end
          end
          Any.class_eval do
            def pack; end
          end
          def self.encode(m); end
        end
        def top; end
        """)
    # a class in a module is `Module.Class` (T-0043), the module by its last name
    assert definitions == {("class", "Protobuf", 1), ("class", "Protobuf.C", 2), ("method", "Protobuf.C.initialize", 3),
                           ("method", "Protobuf.C.s", 4), ("method", "Protobuf.C.x=", 5), ("method", "Protobuf.C.t", 7),
                           ("class", "Protobuf.Any", 10), ("method", "Protobuf.Any.pack", 11),
                           ("method", "Protobuf.encode", 13), ("function", "top", 15)}
    init = "Protobuf.C.initialize"
    # `x` and `y`, no local, are bare calls (T-0137)
    assert uses == {("reference", "B", 2, "Protobuf.C"), ("call", "b", 3, init), ("call", "d", 3, init),
                    ("call", "x", 3, init), ("send", "c", 3, init), ("send", "f", 3, init), ("send", "new", 3, init),
                    ("reference", "Bar", 3, init), ("call", "y", 7, "Protobuf.C.t"), ("send", "z", 7, "Protobuf.C.t"),
                    ("send", "class_eval", 10, "Protobuf.Any")}


def test_a_ruby_method_a_macro_defines_is_a_method():
    """T-0151: a symbol of `attr_reader`, `attr`, `cattr_reader`, `class_attribute`, `define_method`, `delegate` defines
    the method of its name; a writer (`attr_writer`), a `to:` and a name computed at runtime define none."""
    definitions, uses = _read(RUBY, "lib/s.rb", """\
        class S
          attr_reader :subtype, :coder
          private attr :type
          cattr_reader :events
          class_attribute :root, default: nil
          define_method(:day) { }
          delegate :size, to: :list
          attr_writer :w
          %w(a b).each { |m| define_method(m) { } }
          def load; coder; end
        end
        """)
    assert definitions == {("class", "S", 1), ("method", "S.subtype", 2), ("method", "S.coder", 2),
                           ("method", "S.type", 3), ("method", "S.events", 4), ("method", "S.root", 5),
                           ("method", "S.day", 6), ("method", "S.size", 7), ("method", "S.load", 10)}
    assert ("call", "coder", 10, "S.load") in uses


def test_an_rspec_let_defines_the_name_its_spec_calls(tmp_path: Path):
    """httparty (T-0152): `let(:encoding)` defines `encoding`, which its spec's `described_class.new(body, encoding)`
    calls, not `Decompressor`'s `attr_reader`; `let!(:x)` and `subject(:x)` too, a bare `subject { }` defines none. A `let` is its file's: `lib/` reaches none (`attach_ssl_certificates`'s `cert`)."""
    project = Project(tmp_path, {
        "lib/decompressor.rb": """\
            class Decompressor
              attr_reader :encoding
            end
            """,
        "lib/adapter.rb": """\
            def attach; decompressed; end
            """,
        "spec/decompressor_spec.rb": """\
            RSpec.describe Decompressor do
              let(:encoding) { "gzip" }
              let!(:body) { "x" }
              subject(:decompressed) { described_class.new(body, encoding) }
              subject { 1 }
            end
            """,
    })
    definitions, _ = _read(RUBY, "spec/decompressor_spec.rb", (tmp_path / "spec/decompressor_spec.rb").read_text())
    assert definitions == {("function", "encoding", 2), ("function", "body", 3), ("function", "decompressed", 4)}
    ruby = generic.contribute(RUBY, project)
    calls = {(e["source"], e["target"]) for e in ruby["links"] if e["relation"] == "calls"}
    assert ("spec_decompressor_spec_rb_decompressed", "spec_decompressor_spec_rb_encoding") in calls
    assert not any(t == "lib_decompressor_rb_decompressor_encoding" for _, t in calls)
    assert not any(s == "lib_adapter_rb_attach" for s, _ in calls)


def test_a_ruby_local_variable_is_no_call():
    """T-0036: the upstream `tags.scm` takes a bare identifier for a call; it may be a variable. T-0137: the grammar's
    `locals.scm` tells them apart: a bare `e` is a call unless a parameter, an assignment before it in its scope (a
    block sees its method's, a method no other's), a `rescue => e` or a `for` binds it."""
    _, uses = _read(RUBY, "lib/v.rb", """\
        def m(a, k: 1)
          u
          v = 1
          v
          e
          v.succ + a + k
          [1].each { |x| w = x; w; v }
          w
        rescue => err
          err
        end
        def n
          v
          for i in [1] do i end
        end
        def o=(value); end
        """)
    assert uses == {("call", "u", 2, "m"), ("call", "e", 5, "m"), ("send", "succ", 6, "m"), ("send", "each", 7, "m"),
                    ("call", "w", 8, "m"), ("call", "v", 13, "n")}


def test_a_php_function_its_classes_methods_and_top_level_calls():
    """4cast (T-0044): a top-level call is its file's (as the PHP reader's since T-0023), a method is `Class.method`, an
    interface's signature is none, the HTML outside `<?php ?>` holds no call; `x->m()`, `x?->m()`, `X::m()` are sends,
    `new C`, `extends`, `implements` and a trait's `use` references by the last name."""
    definitions, uses = _read(PHP, "api/index.php", """\
        <?php
        $db = ouvrir();
        \\A\\route_zones($db);
        function route_zones($db) { return array_map(fn($z) => $z->nom(), (new \\A\\Zone())->all()); }
        class Zone extends Base implements I { use T;
          public function __construct() { parent::__construct(); self::make(); $this?->go(); $f(); }
        }
        interface I { function f(); }
        ?>
        <p>aide(x)</p>
        """)
    assert definitions == {("function", "route_zones", 4), ("class", "Zone", 5), ("method", "Zone.__construct", 6),
                           ("class", "I", 8)}
    init = "Zone.__construct"
    assert uses == {("call", "ouvrir", 2, None), ("call", "route_zones", 3, None),
                    ("call", "array_map", 4, "route_zones"), ("send", "nom", 4, "route_zones"),
                    ("reference", "Zone", 4, "route_zones"), ("send", "all", 4, "route_zones"),
                    ("reference", "Base", 5, "Zone"), ("reference", "I", 5, "Zone"), ("reference", "T", 5, "Zone"),
                    ("send", "__construct", 6, init), ("send", "make", 6, init), ("send", "go", 6, init)}


def test_a_php_class_named_readonly_is_read():
    """protobuf (T-0145): `class readonly` (a keyword since PHP 8.1, which the grammar rejects as a name) was skipped;
    it is a class of that name, its method and uses read. `readonly class C` stays a class `C`."""
    definitions, uses = _read(PHP, "Previous/readonly.php", """\
        <?php
        class readonly extends \\Google\\Message
        {
            public function __construct($data = NULL) { parent::__construct($data); }
        }
        readonly class Point {}
        """)
    assert definitions == {("class", "readonly", 2), ("method", "readonly.__construct", 4), ("class", "Point", 6)}
    assert uses == {("reference", "Message", 2, "readonly"), ("send", "__construct", 4, "readonly.__construct")}


def test_a_php_class_named_readonly_is_read_past_any_space_and_built_by_new():
    """T-0145, review: `class  readonly` (two spaces, a newline) is the class too, and `new readonly()`, which the
    grammar rejects as a name too, a reference to it; `new readonly class() {}` (an anonymous class) stays one."""
    definitions, uses = _read(PHP, "a.php", """\
        <?php
        class
          readonly {}
        function make() { return new  readonly(); }
        $x = new readonly class() {};
        """)
    assert definitions == {("class", "readonly", 3), ("function", "make", 4)}
    assert uses == {("reference", "readonly", 4, "make")}


def test_a_swift_type_its_methods_and_its_calls():
    """libsignal (T-0037): a class, a struct, an enum, an actor and a protocol are classes; `init` is the method
    `C.init`, a computed property `p` the method `C.p`; `b()` is a call, `x.c()`, `y?.z()` and `.make()` are sends; a call to a capitalised name, `C(..)`,
    `Foo.Bar(..)`, `Foo.Array<Int>()`, and an inherited type, generic too, are references by the last name."""
    definitions, uses = _read(SWIFT, "Sources/c.swift", """\
        import Foundation
        public class C: B, P {
            init(a: Int) { b(); x.c(); self.f(1); y?.z(); Foo.Bar(x: 1) }
            func m() -> Int { return .make() }
            static func s() { C.s() }
            var p: Int { g() }
        }
        struct S: Base<T> { func t() { let q = C(a: 1); q.m(); Foo.Array<Int>() } }
        protocol P { func v() }
        func top() { [1].map { $0.u() } }
        """)
    assert definitions == {("class", "C", 2), ("method", "C.init", 3), ("method", "C.m", 4), ("method", "C.s", 5),
                           ("method", "C.p", 6), ("class", "S", 8), ("method", "S.t", 8), ("class", "P", 9),
                           ("abstract", "P.v", 9), ("function", "top", 10)}
    assert uses == {("reference", "B", 2, "C"), ("reference", "P", 2, "C"), ("call", "b", 3, "C.init"),
                    ("send", "c", 3, "C.init"), ("send", "f", 3, "C.init"), ("send", "z", 3, "C.init"),
                    ("reference", "Bar", 3, "C.init"), ("send", "make", 4, "C.m"), ("send", "s", 5, "C.s"),
                    ("call", "g", 6, "C.p"), ("reference", "C", 8, "S.t"), ("send", "m", 8, "S.t"),
                    ("reference", "Base", 8, "S"), ("reference", "Array", 8, "S.t"), ("send", "map", 10, "top"), ("send", "u", 10, "top"),
                    ("using", "Foundation", 1, None)}


def test_a_swift_extension_is_no_class_its_methods_are_its_types():
    """T-0037: `extension Foo.Bar` gives its methods to `Bar` (`@receiver`, as Go's) without being a class itself: a
    type extended in several files stays one class, its references linked."""
    definitions, uses = _read(SWIFT, "Sources/e.swift", """\
        extension Foo.Bar: P {
            func k() { s() }
            init(n: Int) { self.init(a: n) }
            struct Inner { func f() {} }
        }
        extension Array where Element == UInt8 { func h() {} }
        """)
    assert definitions == {("method", "Bar.k", 2), ("method", "Bar.init", 3), ("class", "Inner", 4),
                           ("method", "Inner.f", 4), ("method", "Array.h", 6)}
    assert uses == {("reference", "P", 1, None), ("call", "s", 2, "Bar.k"), ("send", "init", 3, "Bar.init")}


def test_a_swift_nested_function_owns_its_calls():
    """T-0104: a `func` in a function, a method or a closure is a definition, the owner of its body's calls (libsignal's
    `check` in `ChatServiceTests.swift`): in a type, its method (the generic reader's rule); elsewhere, a function."""
    definitions, uses = _read(SWIFT, "Sources/n.swift", """\
        class C {
            func m() {
                func check(_ x: Int) { g() }
                if true { func inner() { h() } }
                k()
            }
        }
        func top() { func nested() { z() } }
        extension D { func em() { func en() { y() } } }
        """)
    assert definitions == {("class", "C", 1), ("method", "C.m", 2), ("method", "C.check", 3), ("method", "C.inner", 4),
                           ("function", "top", 8), ("function", "nested", 8), ("method", "D.em", 9),
                           ("function", "en", 9)}
    assert uses == {("call", "g", 3, "C.check"), ("call", "h", 4, "C.inner"), ("call", "k", 5, "C.m"),
                    ("call", "z", 8, "nested"), ("call", "y", 9, "en")}


def test_a_swift_operator_and_subscript_are_methods():
    """T-0104: an operator is the method named by its operator (`T.==`), in a type or an extension, a function at the
    file's level (libsignal's `internal func ==`); a subscript is the method `T.subscript`; each owns its calls."""
    definitions, uses = _read(SWIFT, "Sources/o.swift", """\
        struct T: Equatable {
            static func == (a: T, b: T) -> Bool { eq() }
            static prefix func - (a: T) -> T { neg() }
            subscript(i: Int) -> Int { get { at() } set { put() } }
            func f() -> [Int] { [] }
        }
        extension D { static func <=> (a: D, b: D) -> Bool { cmp() }
            subscript(i: Int) -> Int { at() } }
        func != (a: T, b: T) -> Bool { ne() }
        """)
    assert definitions == {("class", "T", 1), ("method", "T.==", 2), ("method", "T.-", 3),
                           ("method", "T.subscript", 4), ("method", "T.f", 5), ("method", "D.<=>", 7),
                           ("method", "D.subscript", 8), ("function", "!=", 9)}
    assert uses == {("reference", "Equatable", 1, "T"), ("call", "eq", 2, "T.=="), ("call", "neg", 3, "T.-"),
                    ("call", "at", 4, "T.subscript"), ("call", "put", 4, "T.subscript"), ("call", "cmp", 7, "D.<=>"),
                    ("call", "at", 8, "D.subscript"), ("call", "ne", 9, "!=")}


def test_a_swift_nested_function_is_no_member(tmp_path: Path):
    """T-0104, libsignal: its test's nested `check` is no member of `ChatServiceTests`, so `client.check()` and
    `ChatServiceTests.check()` still reach `Client.check` alone, and it overrides no protocol's `check`; a bare
    `check()` is a candidate by name, beside `Client.check`, and its file's (T-0148): the nested one."""
    project = Project(tmp_path / "nested", {
        "Sources/client.swift": """\
            protocol Checking {
                func check()
            }
            class Client: Checking {
                func check() {}
            }
            """,
        "Tests/t.swift": """\
            class ChatServiceTests: Checking {
                func testIt() {
                    func check() { client.check() }
                    check()
                    ChatServiceTests.check()
                }
            }
            """,
    })
    swift = generic.contribute(SWIFT, project)
    links = {(e["source"], e["target"], e["relation"]) for e in swift["links"]}
    nested, client = "tests_t_swift_chatservicetests_check", "sources_client_swift_client_check"
    assert {(s, t) for s, t, r in links if r == "calls"} == {
        (nested, client), ("tests_t_swift_chatservicetests_testit", client),
        ("tests_t_swift_chatservicetests_testit", nested)}
    assert {(s, t) for s, t, r in links if r == "overrides"} == {
        (client, "sources_client_swift_abstract_checking_check")}
    assert {(s["text"], s["verdict"]) for s in swift["sites"]} == {
        ("client.check", "ours?"), ("check", "ours?"), ("ChatServiceTests.check", "ours?")}


def test_a_swift_defer_or_a_standard_function_libsignal_shadows_is_no_call():
    """T-0037: the grammar reads `defer { }` as a call `defer`; the standard `withUnsafePointer(to:)` (24 on
    libsignal) would be linked to libsignal's method of that name."""
    _, uses = _read(SWIFT, "Sources/d.swift", """\
        func f() {
            defer { g() }
            withUnsafePointer(to: 1) { _ in }
        }
        """)
    assert uses == {("call", "g", 2, "f")}


def test_a_kotlin_class_its_methods_and_its_calls():
    """libsignal (T-0038): a class, an interface, an enum and an `object` are classes, a companion object's functions
    its class's; a secondary constructor is the method `C.constructor`; an anonymous object is named by its type
    (T-0103); a function without a body is `abstract` (T-0141), a local one no definition. `b()` is a call, `x.c()`, `y?.z()` and `this.m()` are sends; a call to a
    capitalised name, `D(..)`, `Foo.Bar(..)`, `Box<Int>(..)`, and a supertype are references by the last name."""
    definitions, uses = _read(KOTLIN, "src/c.kt", """\
        class C(val x: Int) : B(), P, a.Q<Int> {
            constructor(y: String) : this(1) {
                b()
            }
            fun m(): Int {
                x.c(); y?.z(); Foo.Bar(1)
                val r = object : Runnable {
                    override fun run() { this@C.m() }
                }
                return D(2).k()
            }
            companion object {
                fun s() = C.s()
            }
        }
        interface P {
            fun v()
            fun w() {}
        }
        object O : P by d {
            private fun <T> o() { fun local() {} }
        }
        enum class E {
            A, B;
            fun e() {}
        }
        fun top() { listOf(1).map { it.u() }; Box<Int>(1) { 0 } }
        """)
    assert definitions == {("class", "C", 1), ("method", "C.constructor", 2), ("method", "C.m", 5),
                           ("class", "C.Runnable", 7), ("method", "C.Runnable.run", 8),
                           ("method", "C.s", 13), ("class", "P", 16), ("abstract", "P.v", 17), ("method", "P.w", 18), ("class", "O", 20),
                           ("method", "O.o", 21), ("class", "E", 23), ("method", "E.e", 25), ("function", "top", 27)}
    assert uses == {("reference", "B", 1, "C"), ("reference", "P", 1, "C"), ("reference", "Q", 1, "C"),
                    ("call", "b", 3, "C.constructor"), ("send", "c", 6, "C.m"), ("send", "z", 6, "C.m"),
                    ("reference", "Bar", 6, "C.m"), ("reference", "Runnable", 7, "C.m"), ("send", "m", 8, "C.Runnable.run"),
                    ("reference", "D", 10, "C.m"), ("send", "k", 10, "C.m"), ("send", "s", 13, "C.s"),
                    ("reference", "P", 20, "O"), ("call", "listOf", 27, "top"), ("send", "map", 27, "top"),
                    ("send", "u", 27, "top"), ("reference", "Box", 27, "top")}


def test_a_kotlin_extension_function_is_a_method_of_its_receiver():
    """T-0038: `fun Foo.Bar.f()` is the method `Bar.f` (`@receiver`, as Go's), so that libsignal's `toFfiArgType` of
    each type stay apart; nullable and generic receivers too."""
    definitions, _ = _read(KOTLIN, "src/e.kt", """\
        public fun UnauthProfileAuthorization.GroupSend.toFfiArgType() = 1
        suspend fun <T> CompletableFuture<T>.await(): T = get()
        fun Throwable?.toResult() {}
        class K {
            fun String.inside() {}
        }
        """)
    assert definitions == {("method", "GroupSend.toFfiArgType", 1), ("method", "CompletableFuture.await", 2),
                           ("method", "Throwable.toResult", 3), ("class", "K", 4), ("method", "String.inside", 5)}


def test_a_kotlin_trailing_comma_in_type_parameters_is_erased():
    """protobuf (T-0109): `tree-sitter-kotlin` 1.1.0 does not read `T : Any,` then `>`, which skipped
    `ExtendableMessageExtensions.kt` whole; the JVM entry blanks that comma, on one line or before the next."""
    definitions, uses = _read(JVM, "src/x.kt", """\
        fun <T : Any,> f() { g() }
        operator fun <
          M : Message<M>,
          T : Any,
        > M.get(e: T): T = h(e)
        """)
    assert definitions == {("function", "f", 1), ("method", "M.get", 5)}
    assert uses == {("call", "g", 1, "f"), ("call", "h", 5, "M.get")}


def test_an_overload_is_a_node_its_group_contains_and_a_call_picks_it_by_its_arguments(tmp_path: Path):
    """protobuf (T-0157): `o(int)` and `o(String, int)` are each a node `overload`, which `A.o` (its id unchanged)
    contains. A call picks the one of its arguments' count, when each one's is known: `o(1)` and `o("s", 1)`; else the
    group: `p(1)`, `p(int...)` beside `p(int)`. A call from an overload to another of its group is drawn, no longer a
    recursion on one node (protobuf's 6 lost sites)."""
    project = Project(tmp_path, {"src/A.java": """        class A {
          void o(int i) { o("s", i); }
          void o(String s, int i) { }
          void p(int i) { }
          void p(int... xs) { }
          void q() { o(1); p(1); }
        }
        """})
    java = generic.contribute(JAVA, project)
    kinds = {n["id"]: n["kind"] for n in java["nodes"]}
    assert {i for i, k in kinds.items() if k == "overload"} == {
        "src_a_java_overload_a_o", "src_a_java_overload_a_o_2", "src_a_java_overload_a_p", "src_a_java_overload_a_p_2"}
    assert kinds["src_a_java_a_o"] == "method"
    contains = {(e["source"], e["target"]) for e in java["links"] if e["relation"] == "contains"}
    assert {("src_a_java_a_o", "src_a_java_overload_a_o"), ("src_a_java_a_o", "src_a_java_overload_a_o_2"),
            ("src_a_java_a", "src_a_java_a_o")} <= contains
    calls = {(e["source"], e["target"]) for e in java["links"] if e["relation"] == "calls"}
    assert calls == {("src_a_java_overload_a_o", "src_a_java_overload_a_o_2"), ("src_a_java_a_q", "src_a_java_overload_a_o"),
                     ("src_a_java_a_q", "src_a_java_a_p")}


def test_a_file_that_does_not_parse_is_returned_as_skipped(tmp_path: Path):
    """ktor (T-0155): a file of a language that is not `tolerant` and does not parse is in the contribution's
    `skipped`, with its reason; a `tolerant` language's is read."""
    project = Project(tmp_path, {"src/Ok.java": "class Ok {}\n", "src/Broken.java": "class Broken {\n",
                                 "src/broken.cc": "class Broken {\n"})
    assert generic.contribute(JAVA, project)["skipped"] == {"src/Broken.java": "does not parse (java)"}
    assert generic.contribute(C, project)["skipped"] == {}


class Project:
    """What `contribute(project)` receives (docs/contribution.md), over files in a temporary folder."""

    def __init__(self, root: Path, files: dict[str, str]) -> None:
        self.root, self.configuration, self.graph, self.checking = root, {}, {"nodes": {}, "links": []}, False
        for rel, text in files.items():
            (root / rel).parent.mkdir(parents=True, exist_ok=True)
            (root / rel).write_text(textwrap.dedent(text), encoding="utf-8")

    def files(self, suffix: str) -> list[Path]:
        return sorted(p for p in self.root.rglob(f"*{suffix}") if p.name.endswith(suffix))


def test_a_language_contributes_only_with_its_files_and_links_only_its_own_definitions(tmp_path: Path):
    project = Project(tmp_path, {
        "a/a.go": "package a\n\nfunc Unique() {}\n",
        "lib/shared.rs": "fn Shared() {}\nfn helper() { Unique(); }\n",
    })
    # a host without Java: no contribution at all, no coverage (T-0031)
    assert generic.contribute(JAVA, project) == {}
    # Go's `Unique` is no Rust call's
    rust = generic.contribute(RUST, project)
    assert not [e for e in rust["links"] if e["relation"] == "calls"]
    assert {s["text"]: s["verdict"] for s in rust["sites"]} == {"Unique": "external"}


def test_a_java_class_is_referenced_by_what_extends_and_builds_it_and_its_overloads_are_one_callee(tmp_path: Path):
    """protobuf (T-0033): `extends B` and `new B()` are `references` links; a call to `B`'s overloaded `o` is linked."""
    project = Project(tmp_path, {
        "b/B.java": """            class B {
                void o(int i) {}
                void o(String s) {}
            }
            """,
        "c/C.java": """            class C extends B {
                void m() {
                    new B();
                    o(1);
                }
            }
            """,
    })
    java = generic.contribute(JAVA, project)
    assert [n["id"] for n in java["nodes"] if n["kind"] == "method"] == ["b_b_java_b_o", "c_c_java_c_m"]
    assert {(e["source"], e["target"], e["relation"]) for e in java["links"] if e["relation"] != "contains"} == {
        ("c_c_java_c", "b_b_java_b", "references"), ("c_c_java_c_m", "b_b_java_b", "references"),
        ("c_c_java_c_m", "b_b_java_b_o", "calls")}


def test_a_cpp_call_to_a_c_function_is_linked_and_its_header_prototype_is_no_definition(tmp_path: Path):
    """protobuf (T-0034): `upb/arena.h` declares, `upb/arena.c` defines, a `.cc` calls; the `.h`'s struct and its
    inline method are read, its prototype is not a second `upb_Arena_New`."""
    project = Project(tmp_path, {
        "upb/arena.h": """\
            extern "C" {
            upb_Arena* upb_Arena_New(void);
            }
            struct Holder {
              void Reset() { upb_Arena_New(); }
            };
            """,
        "upb/arena.c": "upb_Arena* upb_Arena_New(void) { return 0; }\n",
        "src/user.cc": "void Use() { upb_Arena_New(); }\n",
    })
    c = generic.contribute(C, project)
    assert {(n["kind"], n["name"]) for n in c["nodes"] if n["kind"] != "file"} == {
        ("class", "Holder"), ("method", "Holder.Reset"), ("function", "upb_Arena_New"), ("function", "Use")}
    assert sorted((e["source"], e["target"]) for e in c["links"] if e["relation"] == "calls") == [
        ("src_user_cc_use", "upb_arena_c_upb_arena_new"), ("upb_arena_h_holder_reset", "upb_arena_c_upb_arena_new")]


def test_a_gtest_test_is_a_function_named_by_its_suite_and_name(tmp_path: Path):
    """protobuf (T-0105): `TEST_F(S, A) {..}` reads as a function `TEST_F`, so a file's tests were one. Each is now
    `S.A`, owning its calls; no call reaches it by `A`, so a function `A` stays linked. A host's wrapper named like
    gtest's (protobuf's `PB_TEST`, `PB_TEST_F`, T-0117) is a test too; another macro, and a constructor of two unnamed
    parameters, stay what their name says."""
    project = Project(tmp_path, {
        "src/s_test.cc": """\
            TEST_F(S, A) { A(); }
            TEST_F(S, B) { helper(); }
            TEST(T, A) {}
            namespace n { TYPED_TEST(U, C) {} TEST_P(P, D) {} TYPED_TEST_P(W, F) {} }
            PB_TEST(X, G) {} PB_TEST_F(Y, H) { helper(); } GTEST_TEST(Z, J) {}
            TEST_2D(V, E) { helper(); } CONTEST(Q, R) {}
            class K { K(A, B) {} }; class LATEST { LATEST(A, B) {} };
            """,
        "src/a.cc": "void A() {}\nvoid helper() {}\n",
    })
    c = generic.contribute(C, project)
    assert {(n["kind"], n["name"]) for n in c["nodes"] if n["kind"] != "file"} == {
        ("function", "S.A"), ("function", "S.B"), ("function", "T.A"), ("function", "U.C"), ("function", "P.D"), ("function", "W.F"),
        ("function", "X.G"), ("function", "Y.H"), ("function", "Z.J"), ("function", "TEST_2D"), ("function", "CONTEST"), ("class", "K"), ("method", "K.K"),
        ("class", "LATEST"), ("method", "LATEST.LATEST"),
        ("function", "A"), ("function", "helper")}
    assert sorted((e["source"], e["target"]) for e in c["links"] if e["relation"] == "calls") == [
        ("src_s_test_cc_s_a", "src_a_cc_a"), ("src_s_test_cc_s_b", "src_a_cc_helper"),
        ("src_s_test_cc_test_2d", "src_a_cc_helper"), ("src_s_test_cc_y_h", "src_a_cc_helper")]


def test_the_gtest_macros_a_host_names_replace_the_pattern(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """T-0144: `[c] test_macros` of graphe.toml names the host's test macros, in place of the pattern: a wrapper named
    otherwise (`MY_CASE`) is a test, a macro the pattern takes but the list leaves out (`MY_TEST`, `TEST`) is not."""
    project = Project(tmp_path, {
        "src/s_test.cc": """\
            TEST_F(S, A) { helper(); }
            MY_CASE(T, B) { helper(); }
            MY_TEST(U, C) {}
            TEST(V, D) {}
            """,
        "src/a.cc": "void helper() {}\n",
    })
    project.configuration = {"test_macros": ["TEST_F", "MY_CASE"]}
    c = generic.contribute(C, project)
    assert {(n["kind"], n["name"]) for n in c["nodes"] if n["kind"] != "file"} == {
        ("function", "S.A"), ("function", "T.B"), ("function", "MY_TEST"), ("function", "TEST"),
        ("function", "helper")}
    # read over processes, the same contribution
    monkeypatch.setattr(generic, "SPLIT_BYTES", 0)
    assert generic.contribute(C, project) == c
    project.configuration = {"test_macros": "MY_CASE"}
    with pytest.raises(RuntimeError, match=r"\[c\] test_macros"):
        generic.contribute(C, project)


def test_a_kotlin_call_to_a_java_method_is_linked_and_the_reverse(tmp_path: Path):
    """libsignal (T-0042): its Kotlin calls its Java's `nativeHandle`; Java calls a Kotlin top-level function through
    its file class (`FooKt.fromKotlin()`). `Foo.java` and `Foo.kt` keep their own ids."""
    project = Project(tmp_path, {
        "src/Foo.java": """\
            class Foo {
                long nativeHandle() { return 0; }
                void useKotlin() { FooKt.fromKotlin(); }
            }
            """,
        "src/Foo.kt": """\
            class Bar {
                fun m() {
                    Foo().nativeHandle()
                }
            }

            fun fromKotlin() {}
            """,
    })
    jvm = generic.contribute(JVM, project)
    ids = [n["id"] for n in jvm["nodes"]]
    assert "src_foo_java" in ids and "src_foo_kt" in ids and len(ids) == len(set(ids))
    assert {(e["source"], e["target"], e["relation"]) for e in jvm["links"] if e["relation"] != "contains"} == {
        ("src_foo_kt_bar_m", "src_foo_java_foo_nativehandle", "calls"),
        ("src_foo_kt_bar_m", "src_foo_java_foo", "references"),
        ("src_foo_java_foo_usekotlin", "src_foo_kt_fromkotlin", "calls")}


def test_a_kotlin_file_references_the_host_s_classes_it_sees_only(tmp_path: Path):
    """libsignal (T-0108, T-0140): a Kotlin file sees a class of the host it imports (by its alias too), of its own
    package (Java's too), of its file or of a star import's package; any other name is the standard library's or a library's, bare, qualified
    (`kotlin.ByteArray(1)`, `Map.Entry`) or a supertype: its Java `zkgroup.internal.ByteArray` is no `ByteArray(32)`'s.
    Java's `new ByteArray()` stays linked by name."""
    project = Project(tmp_path, {
        "src/ByteArray.java": "package z.internal;\nclass ByteArray {}\nclass Exception {}\nclass Entry {}\n",
        "src/Use.java": "package z.use;\nclass Use { void m() { new ByteArray(); } }\n",
        "src/Pair.kt": "package z.kt\nclass Pair\nclass Outer {\n    class Inner\n}\nclass Same\n",
        "src/Use.kt": """\
            package z.app

            import z.kt.Pair;
            import z.kt.Outer
            import z.internal.ByteArray as SignalByteArray;

            fun k() {
                ByteArray(32)
                Pair(1, 2)
                SignalByteArray(1)
                Exception("e")
                Outer.Inner()
                Local()
            }
            fun q() { kotlin.ByteArray(1) }
            fun p() { z.internal.ByteArray(1) }
            class K : Exception(), Map.Entry<Int, Int>
            class Local
            """,
        "src/Same.kt": "package z.kt\nfun s() { Same() }\n",
        "src/Star.kt": "package z.star\nimport z.kt.*\nfun t() { Pair(1, 2) }\n",
    })
    jvm = generic.contribute(JVM, project)
    assert {(e["source"], e["target"]) for e in jvm["links"] if e["relation"] == "references"} == {
        ("src_use_java_use_m", "src_bytearray_java_bytearray"), ("src_use_kt_k", "src_pair_kt_pair"),
        ("src_use_kt_k", "src_bytearray_java_bytearray"), ("src_use_kt_k", "src_pair_kt_outer_inner"),
        ("src_use_kt_k", "src_use_kt_local"), ("src_use_kt_p", "src_bytearray_java_bytearray"),
        ("src_same_kt_s", "src_pair_kt_same"), ("src_star_kt_t", "src_pair_kt_pair")}


def test_two_nested_builders_of_one_file_are_two_nodes_and_a_call_both_define_is_ambiguous(tmp_path: Path):
    """protobuf (T-0043): `Foo.Builder.build` and `Bar.Builder.build` are two methods, so `build()` is linked to
    neither; a nested class is still referenced by its own name; `explain` designates it by either name."""
    project = Project(tmp_path, {
        "src/Msgs.java": """            class Foo {
                static class Builder {
                    Foo build() { return null; }
                }
            }

            class Bar {
                static class Builder {
                    Bar build() { return null; }
                }

                static class Only {}

                void use() {
                    build();
                    new Only();
                }
            }
            """,
    })
    java = generic.contribute(JAVA, project)
    names = {n["id"]: n["name"] for n in java["nodes"]}
    assert names["src_msgs_java_foo_builder"] == "Foo.Builder" and names["src_msgs_java_bar_builder"] == "Bar.Builder"
    assert names["src_msgs_java_foo_builder_build"] == "Foo.Builder.build"
    assert names["src_msgs_java_bar_builder_build"] == "Bar.Builder.build"
    links = {(e["source"], e["target"], e["relation"]) for e in java["links"]}
    assert ("src_msgs_java_foo_builder", "src_msgs_java_foo_builder_build", "contains") in links
    assert {(s, t, r) for s, t, r in links if r != "contains"} == {
        ("src_msgs_java_bar_use", "src_msgs_java_bar_only", "references")}
    assert {s["text"]: s["verdict"] for s in java["sites"]} == {"build": "ambiguous"}

    graph = nx.DiGraph()
    graph.add_nodes_from((n["id"], n) for n in java["nodes"])
    assert cli.find(graph, "Foo.Builder.build") == ["src_msgs_java_foo_builder_build"]
    assert cli.find(graph, "Builder.build") == ["src_msgs_java_bar_builder_build", "src_msgs_java_foo_builder_build"]
    assert cli.find(graph, "Only") == ["src_msgs_java_bar_only"]
    assert cli._designation(graph, "src_msgs_java_foo_builder_build") == "Foo.Builder.build"


def test_a_qualifier_naming_a_host_class_narrows_the_candidates_to_its_methods(tmp_path: Path):
    """libsignal (T-0080): `DeviceId::new` names its class; linked by name though `new` is common and defined twice,
    Java's and Kotlin's `C.f()` likewise. A class named twice (`Line`), or none of the host's (`Vec`), leaves the call
    as before."""
    project = Project(tmp_path, {
        "src/a.rs": """\
            struct Point {}
            struct Line {}
            impl Line { fn new() {} }
            fn main() {
                Point::new();
                Point::length();
                Line::new();
                Vec::new();
                HashMap::from();
            }
            """,
        "src/b.rs": "impl Point { fn new() {} fn length() {} }\nimpl Line { fn length() {} }\n",
        # a type the host only implements a trait for is not the host's: `HashMap::from` is std's (libsignal, 30 sites)
        "src/d.rs": "impl From<X> for HashMap<K, V> { fn from() {} }\n",
        "src/c.rs": "mod legacy { struct Line {} impl Line { fn new() {} } }\n",
    })
    rust = generic.contribute(RUST, project)
    calls = {(e["source"], e["target"], e["confidence"]) for e in rust["links"] if e["relation"] == "calls"}
    assert calls == {("src_a_rs_main", "src_b_rs_point_new", "INFERRED"),
                     ("src_a_rs_main", "src_b_rs_point_length", "INFERRED")}
    assert {s["text"]: s["verdict"] for s in rust["sites"]} == {
        "Point::new": "ours?", "Point::length": "ours?", "Line::new": "ambiguous", "Vec::new": "common",
        "HashMap::from": "common"}

    project = Project(tmp_path / "jvm", {
        "src/Circle.java": """\
            class Circle {
                static Circle create() { return null; }
                static Circle of() { return null; }
                void use() { Circle.create(); Circle.of(); Square.create(); Board.make(); }
            }
            """,
        "src/Square.java": "class Square { static Square create() { return null; } }\n",
        "src/Board.kt": "class Board {\n    companion object {\n        fun make() {}\n    }\n}\n\nfun fill() {\n    Circle.create()\n}\n",
    })
    jvm = generic.contribute(JVM, project)
    calls = {(e["source"], e["target"], e["confidence"]) for e in jvm["links"] if e["relation"] == "calls"}
    assert calls == {("src_circle_java_circle_use", "src_circle_java_circle_create", "INFERRED"),
                     ("src_circle_java_circle_use", "src_circle_java_circle_of", "INFERRED"),
                     ("src_circle_java_circle_use", "src_square_java_square_create", "INFERRED"),
                     ("src_circle_java_circle_use", "src_board_kt_board_make", "INFERRED"),
                     ("src_board_kt_fill", "src_circle_java_circle_create", "INFERRED")}


def test_a_cpp_send_qualified_by_a_host_class_goes_to_its_method(tmp_path: Path):
    """protobuf (T-0133): `Arena::Create<T>(..)` names its class by its innermost scope, as Rust's `T::f()` (T-0080):
    linked to `Arena.Create` though `FeatureResolver` defines a `Create` too. A namespace (`absl::`) is no class: the
    name alone decides, as before."""
    project = Project(tmp_path, {
        "src/arena.h": """\
            class PROTOBUF_EXPORT PROTOBUF_ALIGNAS(8) Arena final {
             public:
              template <typename T> static T* Create(Arena* a) { return nullptr; }
            };
            """,
        "src/feature_resolver.cc": """\
            class FeatureResolver { static int Create() { return 0; } };
            void Use() {
              Arena::Create<Foo>(a);
              google::protobuf::Arena::Create<Foo>(a);
              FeatureResolver::Create();
              internal::Create();
              absl::Lone();
            }
            void Lone() {}
            """,
    })
    cpp = generic.contribute(C, project)
    calls = {(e["source"], e["target"]) for e in cpp["links"] if e["relation"] == "calls"}
    assert calls == {("src_feature_resolver_cc_use", "src_arena_h_arena_create"),
                     ("src_feature_resolver_cc_use", "src_feature_resolver_cc_featureresolver_create"),
                     ("src_feature_resolver_cc_use", "src_feature_resolver_cc_lone")}
    assert {s["text"]: s["verdict"] for s in cpp["sites"]} == {
        "Arena::Create": "ours?", "google::protobuf::Arena::Create": "ours?", "FeatureResolver::Create": "ours?",
        "internal::Create": "ambiguous", "absl::Lone": "ours?"}


def test_a_bare_call_prefers_its_own_classs_function(tmp_path: Path):
    """protobuf (T-0148): `TcParser`'s methods call `MutableField(..)`, their class's, though `Reflection` has one too;
    a method of another class finds both and stays ambiguous, so does a function, `Reflection`'s in its file aside."""
    project = Project(tmp_path, {
        "src/parse.h": """\
            class TcParser {
              static int* MutableField(int* m) { return m; }
              static void Parse(int* m) { MutableField(m); }
            };
            """,
        "src/reflection.cc": """\
            int* Reflection::MutableField(int* m) const { return m; }
            void Free(int* m) { MutableField(m); }
            """,
        "src/use.cc": """\
            void Other::Use(int* m) { MutableField(m); }
            """,
    })
    cpp = generic.contribute(C, project)
    calls = {(e["source"], e["target"]) for e in cpp["links"] if e["relation"] == "calls"}
    assert calls == {("src_parse_h_tcparser_parse", "src_parse_h_tcparser_mutablefield")}
    assert sorted(s["verdict"] for s in cpp["sites"]) == ["ambiguous", "ambiguous", "ours?"]


def test_a_bare_call_prefers_its_own_files_function_after_its_class(tmp_path: Path):
    """protobuf (T-0148): `map.cc` calls its own `AlignTo`, not `arena.h`'s; `Reflection`'s methods call its
    `GetRepeatedPtrField` of their file, the `.cc`'s overload, not `message.h`'s. A method of another class of the file
    is no candidate of its file's: `CommandLineInterfaceTest`'s `ExpectNoErrors()`, its base's, is no
    `EncodeDecodeTest`'s; a gtest test is its suite's, its fixture's `Run` its file's."""
    project = Project(tmp_path, {
        "src/arena.h": """\
            inline int AlignTo(int n) { return n; }
            """,
        "src/message.h": """\
            class Reflection {
              template <typename T> int GetRepeatedPtrField(int m) const { return m; }
            };
            """,
        "src/map.cc": """\
            static int AlignTo(int n) { return n; }
            int Map::Size(int n) { return AlignTo(n); }
            """,
        "src/reflection.cc": """\
            template <typename T> const T& Reflection::GetRepeatedPtrField(int m, int i) const { return m; }
            int Reflection::Count(int m) const { return GetRepeatedPtrField<int>(m, 0); }
            """,
        "src/tester.h": """\
            class CommandLineInterfaceTester { void ExpectNoErrors() {} void Run() {} };
            """,
        "src/cli_unittest.cc": """\
            void EncodeDecodeTest::ExpectNoErrors() {}
            void CommandLineInterfaceTest::Basic() { ExpectNoErrors(); }
            void YieldsTest::Run() {}
            TEST_F(YieldsTest, Passes) { Run(); }
            """,
    })
    cpp = generic.contribute(C, project)
    calls = {(e["source"], e["target"]) for e in cpp["links"] if e["relation"] == "calls"}
    assert calls == {("src_map_cc_map_size", "src_map_cc_alignto"),
                     ("src_reflection_cc_reflection_count", "src_reflection_cc_reflection_getrepeatedptrfield"),
                     ("src_cli_unittest_cc_yieldstest_passes", "src_cli_unittest_cc_yieldstest_run")}


def test_a_bare_call_goes_to_its_classs_override_before_the_declaration(tmp_path: Path):
    """protobuf (T-0148): `readRawLittleEndian32()` in `ArrayDecoder` is its own, not the declaration its namesakes
    override (T-0081), which a call from elsewhere still reaches."""
    project = Project(tmp_path, {
        "src/Shape.java": "abstract class Shape { abstract double area(); }\n",
        "src/Circle.java":
            "class Circle extends Shape { double area() { return 1; } double twice() { return area(); } }\n",
        "src/Square.java": "class Square extends Shape { double area() { return 2; } }\n",
        "src/Use.java": "class Use { double use() { return area(); } }\n",
    })
    java = generic.contribute(JAVA, project)
    calls = {(e["source"], e["target"]) for e in java["links"] if e["relation"] == "calls"}
    assert calls == {("src_circle_java_circle_twice", "src_circle_java_circle_area"),
                     ("src_use_java_use_use", "src_shape_java_abstract_shape_area")}


def test_a_cpp_send_qualified_four_levels_deep_or_more_is_sent_as_a_shorter_one(tmp_path: Path):
    """protobuf (T-0147): a leading `::` is a level of its own, so `::google::protobuf::Arena::DefaultConstruct<T>(a)`
    is four deep, and it goes to `Arena.DefaultConstruct` as `Arena::DefaultConstruct` would; a namespace function so
    called (`::google::protobuf::internal::TSanWrite`) is linked by its name alone, six levels deep too."""
    project = Project(tmp_path, {
        "src/arena.h": """\
            class Arena final {
             public:
              template <typename T> static T* DefaultConstruct(Arena* a) { return nullptr; }
            };
            """,
        "src/message.cc": """\
            class Message { static int DefaultConstruct() { return 0; } };
            void TSanWrite(int* p) {}
            void Use() {
              ::google::protobuf::Arena::DefaultConstruct<Foo>(a);
              ::google::protobuf::internal::TSanWrite(p);
              ::google::protobuf::internal::a::b::TSanWrite(p);
            }
            """,
    })
    cpp = generic.contribute(C, project)
    calls = {(e["source"], e["target"]) for e in cpp["links"] if e["relation"] == "calls"}
    assert calls == {("src_message_cc_use", "src_arena_h_arena_defaultconstruct"),
                     ("src_message_cc_use", "src_message_cc_tsanwrite")}
    assert {s["text"]: s["verdict"] for s in cpp["sites"]} == {
        "::google::protobuf::Arena::DefaultConstruct": "ours?", "::google::protobuf::internal::TSanWrite": "ours?",
        "::google::protobuf::internal::a::b::TSanWrite": "ours?"}


def test_an_extension_in_another_file_joins_the_one_class_declared_under_its_name(tmp_path: Path):
    """T-0102: an `impl T` in another file than its `struct T` is no class node of its own: its methods are contained by
    their file and, by name, by the struct's class, and `T { .. }` is linked. Two `struct Line` leave the `impl Line`
    its file's, as before, and a trait's `impl`, which may extend another crate's type of that name
    (`impl Tr for std::time::Duration`) or a type parameter (`impl<T> Tr for T`), too."""
    project = Project(tmp_path, {
        "src/a.rs": "impl Point { fn new() {} }\nimpl Display for Point { fn fmt() {} }\n",  # before its declaration
        "src/b.rs": "struct Point {}\nfn main() { Point { x: 1 }; Line { y: 2 }; Duration {}; T {}; }\n",
        "src/c.rs": "struct Line {}\n",
        "src/d.rs": "struct Line {}\n",
        "src/e.rs": "impl Line { fn length() {} }\nimpl From<X> for HashMap<K, V> { fn from() {} }\n",
        "src/f.rs": "struct Duration {}\nstruct T;\n",
        "src/g.rs": "impl Ms for std::time::Duration { fn ms() {} }\nimpl<T: Clone> Tr for T { fn go() {} }\n",
        # after the second review: a generic path is no class, as before; `::std`, the prelude's `Vec` stay apart;
        # an inherent `impl` beside a std one in its file joins all the same
        "src/h.rs": "impl Tr for std::cell::RefCell<X> { fn borrow_it() {} }\nimpl Ms for ::std::time::Instant {}\n"
                    "impl<T> Tr for Vec<T> {}\n",
        "src/i.rs": "struct Vec {}\nstruct Instant {}\n",
        "src/j.rs": "impl Point { fn secs() {} }\nimpl From<Point> for std::time::Point { fn from() {} }\n",
    })
    rust = generic.contribute(RUST, project)
    ids = {n["id"] for n in rust["nodes"]}
    assert {n["id"] for n in rust["nodes"] if n["kind"] == "class"} == {
        "src_b_rs_point", "src_c_rs_line", "src_d_rs_line", "src_e_rs_line", "src_e_rs_hashmap", "src_f_rs_duration",
        "src_f_rs_t", "src_g_rs_duration", "src_g_rs_t", "src_h_rs_instant", "src_h_rs_vec", "src_i_rs_vec",
        "src_i_rs_instant"}
    assert "src_h_rs_borrow_it" in ids  # a function, as before T-0102
    assert next(n for n in rust["nodes"] if n["id"] == "src_b_rs_point")["also"] == ["src/a.rs:L1", "src/a.rs:L2", "src/j.rs:L1"]
    assert ("src_b_rs_point", "src_j_rs_point_secs", "INFERRED") in {
        (e["source"], e["target"], e["confidence"]) for e in rust["links"]}
    assert all(e["source"] in ids and e["target"] in ids for e in rust["links"])
    contains = {(e["source"], e["target"], e["confidence"]) for e in rust["links"] if e["relation"] == "contains"}
    assert {c for c in contains if c[1] == "src_a_rs_point_new"} == {
        ("src_a_rs", "src_a_rs_point_new", "EXTRACTED"), ("src_b_rs_point", "src_a_rs_point_new", "INFERRED")}
    assert ("src_b_rs_point", "src_a_rs_point_fmt", "INFERRED") in contains
    assert ("src_e_rs_line", "src_e_rs_line_length", "EXTRACTED") in contains
    assert ("src_e_rs_hashmap", "src_e_rs_hashmap_from", "EXTRACTED") in contains
    assert ("src_g_rs_duration", "src_g_rs_duration_ms", "EXTRACTED") in contains
    assert ("src_g_rs_t", "src_g_rs_t_go", "EXTRACTED") in contains
    references = {(e["source"], e["target"]) for e in rust["links"] if e["relation"] == "references"}
    # an `@outside` is no candidate: `Duration {}` and `T {}` are the host's
    assert references == {("src_b_rs_main", "src_b_rs_point"), ("src_b_rs_main", "src_f_rs_duration"),
                          ("src_b_rs_main", "src_f_rs_t")}


def test_a_member_defined_in_another_file_is_contained_by_its_one_class_too(tmp_path: Path):
    """T-0130: C++'s `T::f` in a `.cc`, Swift's `extension T` in another file: their method is contained by its file and,
    by name, by the class one file declares under its receiver's name; two classes of that name leave it its file's.
    Kotlin's `fun T.f()` is no member: its file's only."""
    project = Project(tmp_path, {
        "src/arena.h": "class Arena {\n public:\n  void Reset();\n};\nclass Line {};\n",
        "src/arena.cc": '#include "arena.h"\nvoid Arena::Reset() {}\nvoid Line::Length() {}\n',
        "src/line.h": "class Line {};\n",
    })
    contains = {(e["source"], e["target"], e["confidence"]) for e in generic.contribute(C, project)["links"]
                if e["relation"] == "contains"}
    assert {c for c in contains if c[1] == "src_arena_cc_arena_reset"} == {
        ("src_arena_cc", "src_arena_cc_arena_reset", "EXTRACTED"),
        ("src_arena_h_arena", "src_arena_cc_arena_reset", "INFERRED")}
    assert {c for c in contains if c[1] == "src_arena_cc_line_length"} == {
        ("src_arena_cc", "src_arena_cc_line_length", "EXTRACTED")}
    project = Project(tmp_path / "swift", {
        "Sources/Channel.swift": "class Channel {\n  func close() {}\n}\n",
        "Sources/Channel+Write.swift": "extension Channel {\n  func write() {}\n}\n",
    })
    contains = {(e["source"], e["target"], e["confidence"]) for e in generic.contribute(SWIFT, project)["links"]
                if e["relation"] == "contains"}
    assert {c for c in contains if c[1] == "sources_channel_write_swift_channel_write"} == {
        ("sources_channel_write_swift", "sources_channel_write_swift_channel_write", "EXTRACTED"),
        ("sources_channel_swift_channel", "sources_channel_write_swift_channel_write", "INFERRED")}
    project = Project(tmp_path / "kotlin", {
        "src/Path.kt": "class Path {\n  fun name() {}\n}\n",
        "src/Paths.kt": "fun Path.parent() {}\n",
    })
    contains = {(e["source"], e["target"]) for e in generic.contribute(KOTLIN, project)["links"]
                if e["relation"] == "contains"}
    assert {c for c in contains if c[1] == "src_paths_kt_path_parent"} == {("src_paths_kt", "src_paths_kt_path_parent")}


def test_an_abstract_method_an_interfaces_and_a_protocols_requirement_are_declarations():
    """T-0081: a method without a body is an `abstract` node (a native one is none: its body is in C or Rust); a base
    list is read for the class that inherits, an extension's (`extension B: P`) for its type."""
    definitions, _ = _read(JAVA, "src/S.java", """\
        abstract class S extends B implements I {
            abstract int a();
            native int n();
            int c() { return 1; }
        }
        interface I extends J { int b(); default int d() { return 1; } }
        """)
    assert definitions == {("class", "S", 1), ("abstract", "S.a", 2), ("method", "S.c", 4), ("class", "I", 6),
                           ("abstract", "I.b", 6), ("method", "I.d", 6)}
    _, uses, _ = generic.read(JAVA, "src/S.java", b"class S extends B implements I {}\ninterface I extends J {}\n")
    assert {(u.name, u.heir) for u in uses} == {("B", "S"), ("I", "S"), ("J", "I")}

    definitions, _ = _read(SWIFT, "Sources/p.swift", """\
        protocol P: Q {
            init(untyped: Int)
            func draw() -> String
            var p: Int { get }
        }
        """)
    assert definitions == {("class", "P", 1), ("abstract", "P.draw", 3)}
    # libsignal's `extension OpaquePointer?: SignalMutPointer`: still a reference, its methods no type's
    _, uses, _ = generic.read(SWIFT, "Sources/p.swift",
                              b"protocol P: Q {}\nstruct A: P {}\nextension B: P, R {}\nextension O?: P {}\n")
    assert {(u.name, u.line, u.heir) for u in uses if u.kind == "reference"} == {("Q", 1, "P"), ("P", 2, "A"), ("P", 3, "B"), ("R", 3, "B"),
                                                        ("P", 4, None)}


def test_a_call_whose_candidates_all_override_one_declaration_is_linked_to_it(tmp_path: Path):
    """protobuf's `input.pushLimit(n)` (T-0081): its two implementations override `CodedInputStream.pushLimit`, so the
    call goes to the declaration, by name. A candidate that overrides nothing (`Fence.perimeter`) leaves the call
    unattributed; a single concrete definition is linked as before, a declaration beside it or not."""
    project = Project(tmp_path, {
        "src/Shape.java": """\
            abstract class Shape {
                abstract double area();
                abstract double perimeter();
                double twice() { return 2 * area(); }
            }
            """,
        "src/Circle.java": "class Circle extends Shape { double area() { return 3; } double perimeter() { return 6; } }\n",
        "src/Fence.java": "class Fence { double perimeter() { return 1; } }\n",
        "src/Listener.java": "interface Listener { void onEvent(); }\n",
        "src/Describer.java": "interface Describer { String describe(); String only(); }\n",
        "src/Main.java": """\
            class Main {
                String describe() { return ""; }
                void main(Shape s, Listener l, Describer d) {
                    s.area(); s.perimeter(); l.onEvent(); d.describe(); d.only();
                }
            }
            """,
        "src/Square.kt": """\
            class Square : Shape() {
                override fun area(): Double = 4.0
                override fun perimeter(): Double = 8.0
            }

            class Logger : Listener {
                override fun onEvent() {}
            }
            """,
    })
    jvm = generic.contribute(JVM, project)
    assert {(n["name"], n["label"]) for n in jvm["nodes"] if n["kind"] == "abstract"} == {
        ("Shape.area", "Shape.area()"), ("Shape.perimeter", "Shape.perimeter()"), ("Listener.onEvent", "Listener.onEvent()"),
        ("Describer.describe", "Describer.describe()"), ("Describer.only", "Describer.only()")}
    links = {(e["source"], e["target"], e["relation"], e["confidence"]) for e in jvm["links"] if e["relation"] != "contains"}
    assert {(s, t) for s, t, r, _ in links if r == "overrides"} == {
        ("src_circle_java_circle_area", "src_shape_java_abstract_shape_area"),
        ("src_circle_java_circle_perimeter", "src_shape_java_abstract_shape_perimeter"),
        ("src_square_kt_square_area", "src_shape_java_abstract_shape_area"),
        ("src_square_kt_square_perimeter", "src_shape_java_abstract_shape_perimeter"),
        ("src_square_kt_logger_onevent", "src_listener_java_abstract_listener_onevent")}
    assert {(s, t) for s, t, r, _ in links if r == "calls"} == {
        ("src_shape_java_shape_twice", "src_shape_java_abstract_shape_area"), ("src_main_java_main_main", "src_shape_java_abstract_shape_area"),
        ("src_main_java_main_main", "src_square_kt_logger_onevent"), ("src_main_java_main_main", "src_main_java_main_describe"),
        ("src_main_java_main_main", "src_describer_java_abstract_describer_only")}
    assert {c for *_, r, c in links if r in ("calls", "overrides")} == {"INFERRED"}
    verdicts = {s["text"]: s["verdict"] for s in jvm["sites"]}
    assert verdicts["s.area"] == "ours?" and verdicts["s.perimeter"] == "ambiguous"

    project = Project(tmp_path / "swift", {
        "Sources/a.swift": """\
            protocol Drawable {
                func draw() -> String
            }
            struct Circle: Drawable {
                func draw() -> String { return "circle" }
            }
            func render(_ d: Drawable) -> String { return d.draw() }
            """,
        "Sources/b.swift": "struct Label {}\nextension Label: Drawable {\n    func draw() -> String { return \"\" }\n}\n",
    })
    swift = generic.contribute(SWIFT, project)
    links = {(e["source"], e["target"], e["relation"]) for e in swift["links"]}
    assert ("sources_b_swift_label_draw", "sources_a_swift_abstract_drawable_draw", "overrides") in links
    assert ("sources_a_swift_circle_draw", "sources_a_swift_abstract_drawable_draw", "overrides") in links
    assert ("sources_a_swift_render", "sources_a_swift_abstract_drawable_draw", "calls") in links


def test_a_method_overrides_only_through_its_own_classs_base_list(tmp_path: Path, capsys):
    """T-0081, in review: libsignal's two `ListenerBridge`s, nested in two classes, each implement their own listener; a
    Kotlin anonymous object's supertype is no base of the class that holds it. `callers` of an implementation lists
    the calls through its declaration."""
    project = Project(tmp_path, {
        "src/Listeners.java": "interface ChatListener { void onEvent(); }\ninterface ProvisioningListener { void onEvent(); }\n",
        "src/Chat.java": """\
            class Chat {
                static class ListenerBridge implements ChatListener { public void onEvent() {} }
            }
            class Provisioning {
                static class ListenerBridge implements ProvisioningListener { public void onEvent() {} }
            }
            """,
        "src/A.kt": """\
            class A {
                val l = object : ChatListener {
                    override fun onEvent() {}
                }

                fun onEvent() {}

                fun use(c: ChatListener) {
                    c.onEvent()
                }
            }
            """,
    })
    jvm = generic.contribute(JVM, project)
    assert {(e["source"], e["target"]) for e in jvm["links"] if e["relation"] == "overrides"} == {
        ("src_chat_java_chat_listenerbridge_onevent", "src_listeners_java_abstract_chatlistener_onevent"),
        ("src_chat_java_provisioning_listenerbridge_onevent", "src_listeners_java_abstract_provisioninglistener_onevent")}

    project = Project(tmp_path / "callers", {
        "src/Shape.java": "abstract class Shape {\n    abstract double area();\n}\n",
        "src/Circle.java": "class Circle extends Shape {\n    double area() { return 3; }\n}\n",
        "src/Square.java": "class Square extends Shape {\n    double area() { return 4; }\n}\n",
        "src/Main.java": "class Main {\n    void main(Shape s) {\n        s.area();\n    }\n}\n",
    })
    jvm = generic.contribute(JVM, project)
    graph = nx.DiGraph(unattributed={})
    graph.add_nodes_from((n["id"], n) for n in jvm["nodes"])
    for e in jvm["links"]:
        graph.add_edge(e["source"], e["target"], relations={e["relation"]}, confidence=e["confidence"],
                       locations=[e["source_location"]], contexts=[])
    cli._callers(graph, "src_circle_java_circle_area", 1)
    assert "Main.main" in capsys.readouterr().out
    assert cli._called(graph, "src_square_java_square_area")


def test_a_php_bare_call_is_linked_to_a_function_only_and_a_send_to_a_method_only(tmp_path: Path):
    """protobuf (T-0044): 219 bare calls to PHP's built-ins (`count()` 185, `substr()`, `pack()`) were linked to, or
    ambiguous with, protobuf's methods of that name; in PHP a bare `f()` is a function, `$x->f()` a method."""
    project = Project(tmp_path, {
        "a.php": """\
            <?php
            class Field { function count() {} function pack() {} }
            function pack() {}
            function caller($f) { count($f); $f->count(); pack(); $f->pack(); }
            """,
    })
    php = generic.contribute(PHP, project)
    calls = {(e["target"], e["source_location"]) for e in php["links"] if e["relation"] == "calls"}
    assert calls == {("a_php_field_count", "L4"), ("a_php_pack", "L4"), ("a_php_field_pack", "L4")}
    verdicts = {s["text"]: s["verdict"] for s in php["sites"]}
    assert verdicts == {"count": "external", "$f->count": "ours?", "pack": "ours?", "$f->pack": "ours?"}


def test_a_php_name_is_linked_whatever_its_case(tmp_path: Path):
    """T-0145: PHP's function, method and class names are case-insensitive: `Lire()` calls `lire`, `$x->GetNom()`
    `getNom`, `new carte` and `Carte::Creer()` reach `Carte`; a variable's case is no concern of the links."""
    project = Project(tmp_path, {
        "a.php": """\
            <?php
            class Carte { function getNom() {} static function creer() {} }
            function lire() {}
            function f($x) { Lire(); $x->GetNom(); new carte(); CARTE::Creer(); }
            """,
    })
    php = generic.contribute(PHP, project)
    links = {(e["target"], e["relation"]) for e in php["links"] if e["relation"] != "contains"}
    assert links == {("a_php_lire", "calls"), ("a_php_carte_getnom", "calls"), ("a_php_carte", "references"),
                     ("a_php_carte_creer", "calls")}


def test_a_php_caught_type_is_a_reference_to_its_class(tmp_path: Path):
    """4cast: its 3 `catch (ErreurAmont $e)` were not among `ErreurAmont`'s users; a caught type, alone, qualified or
    in a union, is a reference by the last name, as `new C`."""
    project = Project(tmp_path, {
        "api/lib.php": """\
            <?php
            class ErreurAmont extends Exception {}
            class Autre extends Exception {}
            function lire() {
                try { ouvrir(); } catch (\\App\\ErreurAmont $e) {} catch (Autre | ErreurAmont) {}
            }
            """,
    })
    php = generic.contribute(PHP, project)
    references = {(e["source"], e["target"], e["source_location"]) for e in php["links"]
                  if e["relation"] == "references"}
    assert references == {("api_lib_php_lire", "api_lib_php_erreuramont", "L5"),
                          ("api_lib_php_lire", "api_lib_php_autre", "L5")}


def test_a_php_case_is_an_action_owning_its_calls_an_empty_one_dispatching_to_the_next(tmp_path: Path):
    """Grid Zero (T-0045, as the PHP reader's): a `case 'x':` is an action, its body's calls its own; two `case` in a
    row share a body, the first leads to the second. An action is no function: neither `liste()` nor `$x->liste()`
    is linked to it. A `case` in a function is the function's own switch, no action: its calls stay the function's
    (protobuf's `Message.__debugInfo`)."""
    project = Project(tmp_path, {
        "web/api.php": """\
            <?php
            function gz_lire($x) {
                return gz_valider($x);
            }

            function gz_valider($x) {
                return $x;
            }

            function gz_noter($x): int
            {
                switch ($x) { case 'un': return gz_valider($x); }
            }

            switch ($action) {
                case 'liste':
                case 'relister':
                    gz_lire(1);
                    break;
                case 'noter': gz_noter(liste()); $x->liste(); break;
                case 'deux':
                case 'deux': break;
                case 'vide':
                case "double": break;
                case "pas$une": gz_lire(3); break;
                case 'défi':
                default: break;
            }
            switch ($autre) { case 'apres': switch ($y) { case 'dedans': gz_lire(2); } }
            """,
    })
    php = generic.contribute(PHP, project)
    actions = {n["id"]: (n["label"], n["name"]) for n in php["nodes"] if n["kind"] == "action"}
    f = "web_api_php"
    # an empty case leads to the next case only (not past `default:` or into the next switch); a case in an action's
    # nested switch is none, its calls the action's; `case "x":` is one too (T-0145), not a string with a variable
    assert actions == {f"{f}_action_liste": ("liste", "liste"), f"{f}_action_relister": ("relister", "relister"),
                       f"{f}_action_noter": ("noter", "noter"), f"{f}_action_vide": ("vide", "vide"),
                       f"{f}_action_deux": ("deux", "deux"), f"{f}_action_double": ("double", "double"),
                       f"{f}_action_défi": ("défi", "défi"), f"{f}_action_apres": ("apres", "apres")}
    links = {(e["source"], e["target"], e["relation"], e["confidence"]) for e in php["links"]}
    assert (f, f"{f}_action_liste", "contains", "EXTRACTED") in links
    assert (f"{f}_action_liste", f"{f}_action_relister", "dispatches", "EXTRACTED") in links
    assert {(s, t, r) for s, t, r, _ in links if r != "contains"} == {
        (f"{f}_gz_lire", f"{f}_gz_valider", "calls"), (f"{f}_gz_noter", f"{f}_gz_valider", "calls"),
        (f"{f}_action_liste", f"{f}_action_relister", "dispatches"), (f"{f}_action_relister", f"{f}_gz_lire", "calls"),
        (f"{f}_action_noter", f"{f}_gz_noter", "calls"), (f"{f}_action_vide", f"{f}_action_double", "dispatches"),
        (f, f"{f}_gz_lire", "calls"), (f"{f}_action_apres", f"{f}_gz_lire", "calls")}


def test_a_file_is_generated_when_its_leading_comments_carry_a_known_marker():
    """T-0079: protobuf's compiler and Go's convention, before the first code only; T-0107: upb's amalgamator."""
    protoc = "// Generated by the protocol buffer compiler.  DO NOT EDIT!\n"
    licence = "// Copyright 2026 Google LLC\n\n"

    def generated(language, file: str, source: bytes) -> bool:  # T-0087: on the tree `read` parses
        return generic.read(language, file, source)[2]
    assert generated(JVM, "A.java", (licence + protoc + "package a;\nclass A {}\n").encode())
    assert generated(CSHARP, "A.cs", ("// <auto-generated>\n//     " + protoc[3:]
                                      + "// </auto-generated>\nclass A {}\n").encode())
    assert generated(PHP, "A.php", b"<?php\n# Generated by the protocol buffer compiler.  DO NOT EDIT!\nnamespace A;\n")
    assert generated(RUBY, "a_pb.rb", b"# frozen_string_literal: true\n"
                                      b"# Generated by the protocol buffer compiler.  DO NOT EDIT!\n")
    assert generated(C, "a.pb.h", protoc.encode() + b"#include <x>\n")
    # T-0087: on the tree `read` parses, a line `erased` blanks is no code: the marker below it leads the file
    assert generated(CSHARP, "A.cs", ("#if X\n" + protoc + "#endif\nclass A {}\n").encode())
    amalgamated = b"/* Amalgamated source file */\r\n"  # protobuf's php-upb.{c,h}, ruby-upb.{c,h}: CRLF
    assert generated(C, "a-upb.c", amalgamated + b'#include "a-upb.h"\r\nint f(void) { return 0; }\r\n')
    assert generated(C, "a-upb.h", amalgamated + b"\r\n/*\r\n * upb's own comment\r\n */\r\nint f(void);\r\n")
    assert not generated(C, "a.c", b'#include "a.h"\n' + amalgamated + b"int f(void) { return 0; }\n")
    assert not generated(C, "a.c", b"/* Amalgamated source file */ int f(void) { return 0; }\n")  # no whole line
    # the same text below the first code is no marker
    assert not generated(JVM, "A.java", ("package a;\n" + protoc + "class A {}\n").encode())
    assert not generated(RUST, "a.rs", b"// written by a person\nfn f() {}\n")
    # T-0132: flatc's header, in each language it writes (flatbuffers' `tests/MyGame/Example/`)
    flatc = b"automatically generated by the FlatBuffers compiler, do not modify\n"
    assert generated(JVM, "Monster.java", b"// " + flatc + b"\npackage MyGame.Example;\nclass Monster {}\n")
    assert generated(JVM, "Monster.kt", b"// " + flatc + b"\npackage MyGame.Example\nclass Monster\n")
    assert generated(RUST, "monster_generated.rs", b"// " + flatc + b"\n// @generated\nfn f() {}\n")
    assert generated(SWIFT, "monster_generated.swift", b"// " + flatc + b"\n// swiftlint:disable all\nstruct M {}\n")
    assert not generated(JVM, "A.java", b"package a;\n// " + flatc + b"class A {}\n")


def test_a_csharp_using_alias_is_the_class_it_names(tmp_path: Path):
    """T-0197: Newtonsoft.Json's `using Assert = Newtonsoft.Json.Tests.XUnitAssert;`: in that file, under an `#if` too,
    `Assert.M()`, `new Assert()` and a base `Assert` are `XUnitAssert`'s; an alias to a type outside the host is
    `external`, its last name a host's class or not; one to a namespace changes nothing; a `global using` is every
    file's, a file's own first."""
    contribution = generic.contribute(CSHARP, Project(tmp_path, {
        "XUnit.cs": """\
            namespace N.Tests
            {
                public class XUnitAssert { public static void AreEqual(int a) { } }
                public class StringAssert { public static void AreEqual(int a) { } }
            }
            """,
        "Io.cs": """\
            namespace N.Io;
            public class File { public static bool Exists(string p) { return true; } }
            """,
        "Global.cs": "global using Shared = N.Tests.StringAssert;\nglobal using Own = N.Tests.StringAssert;\n",
        "User.cs": """\
            #if X
            using Assert = N.Tests.XUnitAssert;
            #endif
            using File = System.IO.File;
            using pb = global::N.Tests;
            using Own = global::N.Tests.XUnitAssert;

            class User : Assert
            {
                void A() { Assert.AreEqual(1); }
                void B() { File.Exists("x"); }
                void C() { new Assert(); }
                void D() { new File(); }
                void E() { pb::StringAssert.AreEqual(1); }
                void F() { Shared.AreEqual(1); }
                void G() { Own.AreEqual(1); }
                void H(User Assert2) { Assert2.AreEqual(1); }
            }
            """,
        "Other.cs": """\
            class Other
            {
                void A() { File.Exists("x"); }
            }
            """}))
    links = {(e["source"].removeprefix("user_cs_"), e["relation"], e["target"]) for e in contribution["links"]
             if e["relation"] != "contains"}
    x, s = "xunit_cs_xunitassert", "xunit_cs_stringassert"
    assert links == {("user", "references", x), ("user_a", "calls", f"{x}_areequal"), ("user_c", "references", x),
                     ("user_f", "calls", f"{s}_areequal"),
                     ("user_g", "calls", f"{x}_areequal"), ("other_cs_other_a", "calls", "io_cs_file_exists")}
    verdicts = {s["line"]: s["verdict"] for s in contribution["sites"] if s["file"] == "User.cs"}
    assert verdicts == {10: "ours?", 11: "external", 14: "ambiguous", 15: "ours?", 16: "ours?", 17: "ambiguous"}


def test_a_csharp_send_on_a_library_s_class_is_external(tmp_path: Path):
    """T-0198: xUnit's `Assert.Equal(..)` beside the host's `Equal`s: `external` when no class of the host is `Assert` and
    the send sees no such name: its class's or its outer classes' member, one of a host base's, a parameter, a local, a
    type parameter, a `using static` host class's; a base outside the host may bring one, a library's interface not; in
    a file whose class the grammar loses, by the name as before."""
    csharp = """\
        using static N.Opened;
        using Lib = Outside.Base;
        namespace N;
        class E1 { void Equal() { } }
        class E2 { void Equal() { } }
        class Plain : IDisposable { void M() { Assert.Equal(1); E1.Equal(); x.Equal(); Assert?.Equal(); } }
        class Property { Checker Assert { get; } void M() { Assert.Equal(1); } class In { void M() { Assert.Equal(1); } } }
        class Heir : Property { void M() { Assert.Equal(1); } }
        class Grand : Heir, IThing { void M() { Assert.Equal(1); } }
        class Field { Checker Assert; void M() { Assert.Equal(1); } }
        class Outside : FactAttribute { void M() { Assert.Equal(1); } }
        class Aliased : Lib { void M() { Assert.Equal(1); } }
        class Parameter { void M(Checker Assert) { Assert.Equal(1); } }
        class Local { void M() { var Assert = f(); Assert.Equal(1); } }
        class Query { void M() { var q = from a in b join c in d on a equals c into Rows from r in Rows.Equal() select r; } }
        class Generic<TItem> { void M() { TItem.Equal(1); Assert.Equal(1); } }
        class Opened { static Checker Shown; }
        class User { void M() { Shown.Equal(1); Assert.Equal(1); } }
        """
    contribution = READERS["csharp"](Project(tmp_path, {"A.cs": csharp, "B.cs": "void M() { Assert.Equal(1); }\n"}))
    assert [s["verdict"] for s in contribution["sites"] if s["file"] == "B.cs"] == ["ambiguous"]
    verdicts = {(s["line"], s["text"]): s["verdict"] for s in contribution["sites"]
                if s["name"] == "Equal" and s["file"] == "A.cs"}
    outside = {key for key, verdict in verdicts.items() if verdict == "external"}
    assert outside == {(6, "Assert.Equal"), (16, "Assert.Equal"), (18, "Assert.Equal")}
    assert set(verdicts.values()) == {"external", "ambiguous"}
    assert len(verdicts) == 17


def test_a_csharp_send_on_a_class_of_the_host_is_that_class_s_method(tmp_path: Path):
    """T-0201: `C.M()`, `C` the one class of the host so named and no name the send sees, is `C`'s `M`, a common name
    too, or the one of its nearest host base, `C` its class's property of that type too; left to the name when `C` is a
    property of another, when several classes are `C`, when the send's class has a base outside the host, when `C` has no
    `M`, and when the send does not reach `C` (a namespace the file does not open, a nested class of another), a
    library's then."""
    contribution = READERS["csharp"](Project(tmp_path, {
        "Lib.cs": """\
            namespace N;
            class Tool : ToolBase { public static void Run() { Tool.Run(); Tool.Up(); } public static void Add() { } }
            class ToolBase : IUp { public static void Up() { } }
            interface IUp { static void Only() { } }
            class Heir : Library { public static void Run() { } }
            class Other { void Run() { } void Up() { } void Only() { } void Add() { } void Split() { } }
            class Twin { public static void Run() { } }
            partial class Part { public static void Run() { } }
            """,
        "Part.cs": "namespace N;\npartial class Part { public static void Split() { } }\n",
        "Twin.cs": "namespace O;\nclass Twin { public static void Up() { } }\n",
        "User.cs": """\
            namespace N;
            class User
            {
                void A() { Tool.Run(); }
                void B() { Tool.Add(); }
                void C() { Tool.Up(); }
                void D() { Part.Split(); }
                void E() { Heir.Run(); }
                void F() { Heir.Up(); }
                void G() { Tool.Only(); }
                void H() { Twin.Up(); }
                void I() { x.Tool.Run(); }
            }
            class Colour { Tool Tool { get; } void A() { Tool.Run(); } }
            class Named { Other Tool { get; } void A() { Tool.Run(); } }
            class Outside : Library { void A() { Tool.Run(); } }
            """,
        "Bridge.cs": "namespace N.Bridge;\nclass Linq { public static void Run() { } class In { public static void Up() { } } "
                     "void A() { In.Up(); } }\nclass Below { void A() { Tool.Run(); } }\n",
        "Away.cs": """\
            using System.Linq;
            namespace N;
            class Away { void A() { Linq.Run(); } void B() { In.Up(); } void C() { Shared.Run(); Built.Run(); } }
            """,
        "Near.cs": "using N.Bridge;\nnamespace N;\nclass Near { void A() { Linq.Run(); } }\n",
        "Global.cs": "global using G;\n",
        "Shared.cs": "namespace G;\nclass Shared { public static void Run() { } }\n",
        "Built.cs": "namespace B;\nclass Built { public static void Run() { } }\n",
        "Host.csproj": '<Project><ItemGroup><Using Include="B" /></ItemGroup></Project>\n'}))
    links = {(e["source"], e["target"]) for e in contribution["links"] if e["relation"] == "calls"}
    assert links == {("lib_cs_tool_run", "lib_cs_toolbase_up"), ("user_cs_user_a", "lib_cs_tool_run"),
                     ("user_cs_user_b", "lib_cs_tool_add"), ("user_cs_user_c", "lib_cs_toolbase_up"),
                     ("user_cs_user_d", "part_cs_part_split"), ("user_cs_user_e", "lib_cs_heir_run"),
                     ("bridge_cs_linq_a", "bridge_cs_linq_in_up"), ("bridge_cs_below_a", "lib_cs_tool_run"),
                     ("near_cs_near_a", "bridge_cs_linq_run"), ("away_cs_away_c", "shared_cs_shared_run"),
                     ("user_cs_colour_a", "lib_cs_tool_run"),  # a property of its type's name (T-0208)
                     ("away_cs_away_c", "built_cs_built_run")}
    left = {s["line"]: s["verdict"] for s in contribution["sites"] if s["file"] == "User.cs" and s["line"] > 8}
    assert left == dict.fromkeys((9, 10, 11, 12, 15, 16), "ambiguous") | {14: "ours"}


def test_a_csharp_send_on_a_class_reaches_a_static_method_by_bases_and_names_its_file_sees(tmp_path: Path):
    """T-0201: `C.M()` reaches a static `M` only (`Tool.Equals(a, b)` is `object`'s, not the `Equals(object)` `Tool`
    overrides), a base's where `C`'s own is an instance's; a base is the host's class only where its file sees that
    class; `global using static` and a project's `Static` `<Using>` open a class to every file, an `Alias` one no
    namespace; a library's namespace opened inside the file's own hides the classes of the namespaces around it."""
    contribution = READERS["csharp"](Project(tmp_path, {
        "Tool.cs": """\
            namespace N;
            class Tool : ToolBase
            {
                public static void Run() { }
                public override bool Equals(object o) { return true; }
                public void Make() { }
                public static bool Mixed(int a) { return true; }
                public bool Mixed() { return true; }
                public static System.Action Act { get; } = null;
            }
            class ToolBase { public static void Make(int a) { } }
            class Seen { public static void Run() { } }
            class Also { public static void Run() { } }
            """,
        "Page.cs": "namespace O;\nclass Page { public static void Run() { } }\n",
        "Heirs.cs": """\
            using Lib;
            namespace N;
            class Mine : Page { }
            class Whole : O.Page { }
            class Other : Lib.Tool { }
            """,
        "User.cs": """\
            namespace N;
            class User
            {
                void A() { Tool.Equals(x, y); }
                void B() { Tool.Make(1); }
                void C() { Tool.Mixed(1); }
                void D() { Tool.Act(); }
                void E() { Mine.Run(); }
                void F() { Whole.Run(); }
                void G() { Other.Run(); }
                void H() { Seen.Run(); }
                void I() { Also.Run(); }
                void J() { Aliased.Run(); }
            }
            class Heir : Page { void A() { Tool.Run(); } }
            """,
        "Opened.cs": "namespace K;\nclass Opened { static Page Seen; }\nclass Shown { static Page Also; }\n",
        "Global.cs": "global using static K.Opened;\n",
        "Aliased.cs": "namespace B;\nclass Aliased { public static void Run() { } }\n",
        "Inner.cs": """\
            namespace N.X
            {
                using System.Linq;
                class Inner { void A() { Tool.Run(); } void B() { Near.Run(); } }
                class Near { public static void Run() { } }
            }
            """,
        "Child.cs": "namespace N.Y\n{\n    using Sub;\n    class Child { void A() { Tool.Run(); Kid.Run(); } }\n}\n",
        "Kid.cs": "namespace N.Sub;\nclass Kid { public static void Run() { } }\n",
        "Host.csproj": """\
            <Project><ItemGroup>
              <Using Include="K.Shown" Static="true" />
              <Using Include='B' Alias='Q' />
            </ItemGroup></Project>
            """}))
    links = {(e["source"], e["target"]) for e in contribution["links"] if e["relation"] == "calls"}
    assert links == {("user_cs_user_b", "tool_cs_toolbase_make"), ("user_cs_user_c", "tool_cs_overload_tool_mixed"),
                     ("user_cs_user_d", "tool_cs_tool_act"), ("user_cs_user_f", "page_cs_page_run"),
                     ("inner_cs_inner_b", "inner_cs_near_run"), ("child_cs_child_a", "tool_cs_tool_run"),
                     ("child_cs_child_a", "kid_cs_kid_run")}


def test_a_csharp_base_this_or_bare_call_goes_to_the_nearest_method_of_its_class(tmp_path: Path):
    """T-0205: `base.M()` goes to the nearest host base's `M`, never to the class's own nor to a sibling's; `this.M()` and
    a bare `M()` to the class's own first, a bare one then to an outer class's; a partial class is all its files; sure
    when every base is one class of the host. Left to the name: past a base outside the host, a delegate's or a local
    function's name, an interface's method, a base's private one, an abstract one."""
    contribution = READERS["csharp"](Project(tmp_path, {
        "Top.cs": """\
            namespace N;
            public abstract class Top<T> : ITop
            {
                public virtual void Run() { }
                protected void Up(int a) { }
                protected abstract void Todo();
                private void Mine() { }
                protected Action Act { get; }
                public void Far() { }
            }
            public interface ITop { void Only() { } }
            """,
        "Mid.cs": "namespace N;\npublic partial class Mid : Top<int>\n{\n    void A() { Part(); this.Part(); }\n}\n",
        "Mid2.cs": "namespace N;\npartial class Mid { protected void Part() { } protected void Near() { } }\n",
        "Low.cs": """\
            namespace N;
            class Low(int x) : Mid(x)
            {
                public override void Run() { base.Run(); }
                void B() { Run(); }
                void C() { this.Up(1); }
                void D() { base.Part(); }
                void E() { Todo(); }
                void F() { Mine(); }
                void G() { Act(); }
                void H() { this.Only(); }
                void I(Action Near) { Near(); }
                void J() { void Near() { } Near(); }
                void K() { Up(); }
                class In
                {
                    void Own() { }
                    void L() { Far(); }
                    void M() { Own(); }
                    void N() { this.Far(); }
                }
            }
            class Sibling : Mid { public override void Run() { base.Run(); } public void Part() { } void Mine() { } }
            """,
        "Out.cs": """\
            namespace N;
            class Out : Library
            {
                void Own() { }
                void A() { base.Run(); }
                void B() { Far(); }
                void C() { Own(); }
                class In { void D() { Far(); } }
            }
            class Under : Out { void A() { base.Own(); } void B() { Part(); } }
            class Other { void Todo() { } void Mine() { } void Only() { } void Near() { } void Up() { } void Far() { } }
            class More { void Todo() { } void Mine() { } void Only() { } void Near() { } }
            """}))
    names = {n["id"]: f"{n['source_file'][:-3]}:{n['name']}" for n in contribution["nodes"]}
    links = {(names[e["source"]], names[e["target"]], e["confidence"]) for e in contribution["links"]
             if e["relation"] == "calls"}
    sure = {(s, t) for s, t, c in links if c == "EXTRACTED"}
    assert sure == {("Mid:Mid.A", "Mid2:Mid.Part"), ("Low:Low.Run", "Top:Top.Run"), ("Low:Low.B", "Low:Low.Run"),
                    ("Low:Low.C", "Top:Top.Up"), ("Low:Low.D", "Mid2:Mid.Part"), ("Low:Low.In.L", "Top:Top.Far"),
                    ("Low:Low.In.M", "Low:Low.In.Own"), ("Low:Sibling.Run", "Top:Top.Run")}
    # by name: a base outside the host may bring an overload; the property's own delegate
    assert {(s, t) for s, t, c in links if c == "INFERRED"} == {("Out:Out.C", "Out:Out.Own"), ("Low:Low.G", "Top:Top.Act")}
    verdicts = {s["line"]: s["verdict"] for s in contribution["sites"] if s["file"] == "Low.cs"}
    assert {line for line, v in verdicts.items() if v == "ambiguous"} == {8, 9, 11, 12, 13, 14, 20}


def test_a_csharp_file_with_a_parameter_named_async_is_read(tmp_path: Path):
    """T-0207: `async` is a keyword before a lambda, a method or a `delegate` only; EF Core's `bool async` is a name,
    which the grammar takes for the keyword: the class was lost, or cut."""
    source = """\
        public class Base
        {
            public virtual Task Run(bool async) => async ? Go(async, s => s.Id) : Go(!async, async s => await s.Id);
            public async Task Go(bool async, Func<S, int> f)
            {
                if (async) { await One(async: async); } else { Two(); }
                Assert.Equal(async && f != null, async == true);
                Task.Run(async () => { await One(async); });
                Task.Run(async delegate { await One($"{async}"); });
            }
            static async Task One(object async) { }
            void Two() { }
        }
        public class Low : Base
        {
            public override async Task Run(bool async)
            {
                await base.Run(async);

                AssertSql();
            }
            void AssertSql() { }
        }
        """
    definitions, uses = _read(CSHARP, "Base.cs", source)
    assert {(k, n) for k, n, _ in definitions} == {
        ("class", "Base"), ("method", "Base.Run"), ("method", "Base.Go"), ("method", "Base.One"), ("method", "Base.Two"),
        ("class", "Low"), ("method", "Low.Run"), ("method", "Low.AssertSql")}
    assert not {u for u in uses if "_____" in u[1] or u[3] is None and u[0] in ("call", "send")}
    contribution = READERS["csharp"](Project(tmp_path, {"Base.cs": source}))
    names = {n["id"]: n["name"] for n in contribution["nodes"]}
    assert {(names[e["source"]], names[e["target"]]) for e in contribution["links"] if e["relation"] == "calls"} == {
        ("Base.Run", "Base.Go"), ("Base.Go", "Base.One"), ("Base.Go", "Base.Two"), ("Low.Run", "Base.Run"),
        ("Low.Run", "Low.AssertSql")}


def test_a_csharp_inherited_method_is_told_from_a_namesake_an_overload_and_an_interface_s(tmp_path: Path):
    """T-0205: what the walk up the bases takes for the call's: not another class's of the base's name (`Foo<T>`, a nested
    one, one of a namespace not seen, a library's by an alias), not an overload of another count, nor one of two bases'
    same count, not an explicit implementation, `void I.Run()`, nor a base's private method."""
    contribution = READERS["csharp"](Project(tmp_path, {
        "Foo.cs": "namespace N;\nclass Foo { public virtual void Run() { } }\n",
        "Foo1.cs": "namespace N;\nclass Foo<T> : Foo { public override void Run() { base.Run(); } void A() { Run(); } }\n",
        "Same.cs": """\
            namespace N;
            class Same { protected void Up() { } }
            class Same<T> : Same
            {
                void A() { Up(); }
            }
            """,
        "Two.cs": """\
            namespace N;
            class Base { public void Go(int a) { } public void Only(int a) { } private void Hid() { } public void Two(int a) { } }
            class Heir : Base, I
            {
                void Go() { }
                void I.Only(int a) { Only(a); }
                void Two(string a) { }
                void A() { Go(1); }
                void B() { Go(); }
                void C() { Hid(); }
                void D() { Two(1); }
            }
            class Holder : Library { class Base { public void Go(int a) { } } class In : Base { void A() { Go(1); } } }
            class Holder2 { static void Hid() { } class In : Base { void A() { Hid(); } } }
            class Heir2(int x) : Base2(x, 1), I { void A() { Go(1); } }
            class Base2(int a, int b) { protected void Go(int a) { } }
            """,
        "Alias.cs": "using pb = Lib;\nnamespace N;\nclass Alias : pb::Foo { void A() { Run(); } }\n",
        "Apart.cs": "using Lib;\nnamespace M { class Apart : Seen { void A() { Run(); } } }\n"
                    "namespace O { class Seen { public void Run() { } } }\n"}))
    names = {n["id"]: f"{n['source_file'][:-3]}:{n['name']}" for n in contribution["nodes"]}
    links = {(names[e["source"]], names[e["target"]], e["confidence"][:3]) for e in contribution["links"]
             if e["relation"] == "calls"}
    assert links == {("Foo1:Foo.Run", "Foo:Foo.Run", "EXT"), ("Foo1:Foo.A", "Foo1:Foo.Run", "EXT"),
                     ("Same:Same.A", "Same:Same.Up", "EXT"), ("Two:Heir.Only", "Two:Base.Only", "EXT"),
                     ("Two:Heir.A", "Two:Base.Go", "EXT"), ("Two:Heir.B", "Two:Heir.Go", "EXT"),
                     ("Two:Heir.D", "Two:Base.Two", "EXT"),  # `Two(1)`: not the `Two(string a)` of its class (T-0214)
                     ("Two:Holder.In.A", "Two:Holder.Base.Go", "EXT"), ("Two:Holder2.In.A", "Two:Holder2.Hid", "EXT"),
                     ("Two:Heir2.A", "Two:Base2.Go", "EXT")}


def test_a_csharp_base_is_told_from_a_namesake_and_object_s_methods_are_every_class_s(tmp_path: Path):
    """T-0205: `Equals(a, b)` may be `object`'s; a base has its type arguments' count, is looked for in the classes
    around by where they are, not by their names, and through a `using X =`; each part of a partial class has its base,
    and a base that an `#if` chooses is not told, but where it only adds an interface."""
    run = "public void Run() { }"
    contribution = READERS["csharp"](Project(tmp_path, {
        "Object.cs": """\
            namespace N;
            class Key { public bool Equals(string a, string b) => true; bool A(object a) => Equals(a, a); }
            class Text { public override string ToString() => ""; public bool Equals(Text a) => true; }
            class Long : Text { string A() => base.ToString(); bool B(object a) => base.Equals(a); }
            record Pair(int A) { string B() => ToString(); }
            class Outer { string ToString() => ""; class In { string A() => ToString(); } }
            """,
        "Rank.cs": f"namespace N;\nclass Repo {{ {run} }}\nclass Rank : Repo<int> {{ void A() {{ Run(); }} }}\n",
        "Near.cs": f"namespace N;\nclass Both<T> {{ {run} }}\n",
        "Far.cs": f"namespace M;\npublic class Both {{ {run} }}\n",
        "Open.cs": "using M;\nnamespace N;\nclass Open : Both { void A() { Run(); } }\n",
        "One.cs": f"namespace N1;\nclass Base {{ {run} }}\nclass Test {{ class X : Base {{ void A() {{ Run(); }} }} }}\n",
        "Two.cs": f"namespace N2;\nclass Test {{ class Base {{ {run} }} }}\n",
        "Part.cs": f"""\
            namespace N3;
            class Root {{ {run} }}
            partial class Part : IFoo {{ void A() {{ Run(); }} void Go() {{ }} }}
            partial class Part : Root {{ }}
            """,
        "Split.cs": f"namespace N4 {{ class Root {{ {run} }} partial class Split : Root {{ void A() {{ Run(); }} }} }}\n"
                    "namespace N5 { class Other { } }\n",
        "Split2.cs": f"namespace N4;\npartial class Split {{ {run} }}\n",
        "If.cs": f"""\
            namespace N6;
            class Base1 {{ {run} }}
            class Base2 {{ {run} }}
            #if A
            class If : Base1
            #else
            class If : Base2
            #endif
            {{
                void A() {{ Run(); }}
            }}
            class Add : Base1
            #if A
                , IAsync
            #endif
            {{
                void A() {{ Run(); }}
            }}
            """,
        "Path.cs": f"class Zero<T> {{ public class Root {{ {run} }} }}\nclass Root {{ {run} }}\n"
                   "class Path : Zero<int>.Root { void A() { Run(); } }\n",
        "Alias.cs": "using N;\nusing Repo = Lib.Repo;\nnamespace N7;\nclass Alias : Repo { void A() { Run(); } }\n",
        "Alias2.cs": "using N;\nusing Repo = M.Both;\nnamespace N8;\nclass Alias2 : Repo { void A() { Run(); } }\n"}))
    names = {n["id"]: f"{n['source_file'][:-3]}:{n['name']}" for n in contribution["nodes"]}
    sure = {(names[e["source"]], names[e["target"]]) for e in contribution["links"]
            if e["relation"] == "calls" and e["confidence"] == "EXTRACTED"}
    assert sure == {("Object:Long.A", "Object:Text.ToString"), ("Open:Open.A", "Far:Both.Run"),
                    ("One:Test.X.A", "One:Base.Run"), ("Part:Part.A", "Part:Root.Run"), ("If:Add.A", "If:Base1.Run"),
                    ("Alias2:Alias2.A", "Far:Both.Run")}


def _csharp_verdicts(tmp_path: Path, files: dict[str, str]) -> dict[str, list[str]]:
    """The verdicts of the calls of each line that has a `// name`, by it."""
    named = {(rel, i): line.rpartition("// ")[2] for rel, text in files.items()
             for i, line in enumerate(text.splitlines(), 1) if "// " in line}
    verdicts = defaultdict(list)
    for s in READERS["csharp"](Project(tmp_path, files))["sites"]:
        if (s["file"], s["line"]) in named:
            verdicts[named[s["file"], s["line"]]].append(s["verdict"])
    return verdicts


def test_a_csharp_call_that_only_object_s_method_suits_is_external(tmp_path: Path):
    """T-0211: when no `M` of the host suits the count and `object`'s does, in a class whose bases are read; an outer
    class's is never reached. Else by the name, as before: `Else` has each name once."""
    verdicts = _csharp_verdicts(tmp_path, {
        "Object.cs": """\
            namespace N;
            class Key : Low
            {
                public bool Equals(Key o) => Equals(A, o.A); // other count
                public static bool ReferenceEquals(int a, int b) => ReferenceEquals(1, 2); // own of the count
                static string GetType(Key k) => GetType().Name; // zero
                object C() => this.MemberwiseClone(); // this
                int D() => base.GetHashCode(); // base's own
            }
            class Lists { static bool Equals<T>(T a, T b) => true; class In { bool A() => Equals<int>(1, 2); // type arguments
            } }
            class Low { public override int GetHashCode() => base.GetHashCode(); // base
            }
            class Outer { static bool Equals(int a, int b) => true; class In { bool A() => Equals(1, 2); // outer
            } }
            struct Point { bool Equals(Point p) => Equals(1, 2); // struct
            }
            interface IKey { bool A() => Equals(1, 2); // interface
            }
            record Pair(int I) { bool A() => Equals(1, 2); // record
                string B() => ToString(); // record's own
            }
            record Sealed(int I) { public sealed override string ToString() => ""; }
            record Heir(int I) : Sealed(I) { string A() => ToString(); // record's base
            }
            class Ext { void A() => this.Equals(1, 2); // extension
            }
            static class Exts { public static bool Equals(this Ext e, int a, int b) => true; }
            """,
        "Split.cs": "namespace N { partial class Split { int A() => base.GetHashCode(); // split\n} }\nnamespace M { }\n"})
    assert verdicts == {
        "other count": ["external"], "own of the count": ["ours?"], "zero": ["external"], "this": ["external"],
        "base's own": ["ours"], "base": ["external"], "outer": ["external"], "struct": ["external"],
        "interface": ["ambiguous"], "record": ["external"], "record's own": ["external"], "record's base": ["ours?"],
        "extension": ["common"], "split": ["common"], "type arguments": ["ours?"]}


def test_a_csharp_bare_call_that_nothing_of_the_host_can_answer_is_external(tmp_path: Path):
    """T-0211: when one of the classes around has a library's base, or the file opens a library's class by `using
    static`. By the name, as before, when something is not read: a base's namesake, a misread file, an alias."""
    verdicts = _csharp_verdicts(tmp_path, {
        "Use.cs": """\
            using static N.Tools;
            using static N.Gen<Lib.X<int>>.Deep<string>;
            using Named = Lib.Named;
            namespace N;
            class Else { void Visit(int a) { } void Only(int a) { } void Far(int a) { } void Fire(int a) { }
                void Par(int a) { } }
            class Heir : Library { void Visit() { }
                void A() { Visit(1); // other count
                    Only(1); // no one's
                    Go(1); // using static
                    this.Only(1); // this
                    Visit( // pragma
            #pragma warning disable
                        );
                    Visit( // an argument by a branch
            #if X
                        1
            #else
                        2
            #endif
                        );
                    Visit(() => { // a branch in a block
            #if X
                        F();
            #endif
                    });
                    Own(1); // using static, nested
                    Listed(1); // a project's list
                }
                void B(Action<int> Par) { Par(1); // parameter
                }
                event Action<int> Fire; void C() { Fire(1); // delegate
                }
                class In { void A() { Far(1); // outer's library
                    Visit(); // outer's own
                } }
                void Two(int a
            #if X
                    , int b
            #endif
                    ) { }
                void D() { Two(1); // branch
                }
            }
            class Low : Heir { void A() { Only(1); // farther base
            } }
            class Outer { static void Under(int a) { } class In : Library { void A() { Under(1); // hidden by a library's
            } } }
            interface ITop { class In { void A() { Only(1); // in an interface
            } } }
            class Plain { void A() { Only(1); // no library
            } }
            class Same : Lib.Else { void A() { Only(1); // namesake
            } }
            class Alias : Named { void A() { Only(1); // alias
            } }
            class Lost : Missing { void A() { Only(1); // misread
            } }
            class Project : Aliased { void A() { Only(1); // a project's alias
            } }
            class Record : Lost2 { void A() { Only(1); // misread record
            } }
            static class Tools { public static void Go(int a) { } }
            class Gen<T> { public static class Deep<U> { public static void Own(int a) { } } }
            static class More { public static void Listed(int a) { } }
            """,
        "P.csproj": '<Project><Using Include="N.Else" Alias="Aliased" />'
                    '<Using Include="N.More;N.None" Static="true" /></Project>\n',
        "Static.cs": "using static System.Math;\nclass Static { void A() { Only(1); // static\n} }\n",
        "Bad.cs": "void Oops( {\nclass Missing { { }\nrecord class Lost2 { { }\nRun();\n"})
    assert verdicts == {
        "other count": ["external"], "no one's": ["external"], "using static": ["ours?"], "this": ["ours?"],
        "pragma": ["ours?"], "parameter": ["ours?"], "delegate": ["ours?"], "outer's library": ["external"],
        "outer's own": ["ours?"], "branch": ["ours?"], "farther base": ["external"],
        "hidden by a library's": ["ours?"], "in an interface": ["ours?"], "no library": ["ours?"],
        "namesake": ["ours?"], "alias": ["ours?"], "misread": ["ours?"], "static": ["external"],
        "an argument by a branch": ["ours?"], "a branch in a block": ["external"], "using static, nested": ["ours?"],
        "a project's list": ["ours?"], "a project's alias": ["ours?"], "misread record": ["ours?"]}


# What no `M` nor `S` is alone in the host for: a send the reader leaves to the name links nothing
_CSHARP_TWO = """\
namespace N;
public class C { public void M() { } public static void S() { } public D Next { get; } public D far; }
public class D { public void M() { } public static void S() { } public C Next { get; } }
public class Gen<T> { public void M() { } public T Item { get; } }
"""


def test_a_csharp_extern_method_is_a_node_and_its_calls_reach_the_class_their_file_sees(tmp_path: Path):
    """T-0213: efcore's generated `DataUnsafeAccessors`, one per model, in one namespace: a send goes to its folder's, and
    from another folder, where nothing tells them apart, stays with the name. An abstract method is no node, as before."""
    access = "namespace T;\nstatic class Access { public static extern ref int Id(int x); static void Own() { Id(1); } }\n"
    use = "namespace T;\nclass Use { void A() { Access.Id(1); } }\n"
    contribution = READERS["csharp"](Project(tmp_path, {
        "a/Access.cs": access, "a/Use.cs": use, "b/Access.cs": access, "b/Use.cs": use, "c/Use.cs": use,
        "o/Access.cs": 'namespace O;\nstatic class Access { [DllImport("k")] internal static extern int Id(int x); }\n',
        "o/Use.cs": "using O;\nnamespace Z;\nclass Use { void A() { Access.Id(1); } }\n",
        "o/Base.cs": "namespace O;\nabstract class Base { public abstract int Id(int x); }\n"}))
    assert {n["id"] for n in contribution["nodes"] if n["name"].endswith(".Id")} == {
        "a_access_cs_access_id", "b_access_cs_access_id", "o_access_cs_access_id"}
    assert {(e["source"], e["target"]) for e in contribution["links"] if e["relation"] == "calls"} == {
        ("a_access_cs_access_own", "a_access_cs_access_id"), ("b_access_cs_access_own", "b_access_cs_access_id"),
        ("a_use_cs_use_a", "a_access_cs_access_id"), ("b_use_cs_use_a", "b_access_cs_access_id"),
        ("o_use_cs_use_a", "o_access_cs_access_id")}
    assert [s["verdict"] for s in contribution["sites"] if s["file"] == "c/Use.cs"] == ["ambiguous"]


def _csharp_calls(tmp_path: Path, files: dict[str, str]) -> dict[str, set[str]]:
    """What each C# method calls, by its bare name: the whole name of its targets, `?` after one by name."""
    contribution = READERS["csharp"](Project(tmp_path, files))
    names = {n["id"]: n["name"] for n in contribution["nodes"]}
    calls = defaultdict(set)
    for e in contribution["links"]:
        if e["relation"] == "calls":
            calls[names[e["source"]].rsplit(".", 1)[-1]].add(
                names[e["target"]] + "?" * (e["confidence"] == "INFERRED"))
    return calls


def test_a_csharp_send_goes_to_the_method_of_its_receivers_type(tmp_path: Path):
    """T-0208: `x.M()` goes to the `M` of the type written where `x` is declared: a parameter, a local, a field, a
    property, `new C(..)`, `foreach`, `out`, a pattern, `using`, a lambda's; and so do `this.x.M()` and `x.y.M()`."""
    assert _csharp_calls(tmp_path, {"Two.cs": _CSHARP_TWO, "Use.cs": """\
        using System;
        using Short = N.C;
        namespace N;
        class Use(C primary)
        {
            private readonly C _field = new C();
            C Prop { get; set; }
            C C { get; }
            static Use One { get; }
            Gen<C> Box;
            void Parameter(C x) { x.M(); }
            void Nullable(C? x) { x?.M(); }
            void Forgiven(C? x) { x!.M(); }
            void Local() { C x = Get(); x.M(); }
            void Built() { var x = new C() { }; x.M(); }
            void Using() { using var x = new C(); x.M(); }
            void UsingBlock() { using (C x = Get()) { x.M(); } }
            void Each(C[] all) { foreach (C x in all) x.M(); }
            void Out() { Try(out C x); x.M(); }
            void Is(object o) { if (o is not C x) return; x.M(); }
            void Case(object o) { switch (o) { case C x when x.Next != null: x.M(); break; case D x: x.M(); break; } }
            void Arm(object o) { var y = o switch { C x => x.Do(x), D x => x.Do(x) }; }
            void Lambda() { Run((C x) => x.M()); }
            void Query(object[] all) { var y = from C x in all select x.M(); }
            void Path(N.C x) { x.M(); }
            void Global(global::N.C x) { x.M(); }
            void Alias(Short x) { x.M(); }
            void Generic(Gen<int> x) { x.M(); }
            void Params(int a, params Gen<int>[] x) { x.M(); }
            void Field() { _field.M(); }
            void This() { this._field.M(); }
            void Property() { Prop.M(); }
            void Same() { C.M(); }
            void Primary() { primary.M(); }
            void Chain(C x) { x.Next.M(); }
            void Longer(C x) { x.Next.Next.M(); }
            void Fields() { _field.far.M(); }
            void Maybe(C x) { x?.Next?.M(); }
            void Static() { Use.One._field.M(); }
            void Unknown() { Box.Item.M(); }
            void Library(Stream x) { x.M(); }
            void Array(C[] x) { x.M(); }
            void Dynamic(dynamic x) { x.M(); }
            void Element(C[] x) { x[0].M(); }
            void Returned(C x) { x.Get().M(); }
        }
        record Pair(C Left) { void Positional(Pair x) { x.Left.M(); } }
        """}) == {
        **{k: {"C.M"} for k in ("Parameter", "Nullable", "Forgiven", "Local", "Built", "Using", "UsingBlock", "Each",
                                "Out", "Is", "Lambda", "Query", "Path", "Global", "Alias", "Field", "This", "Property",
                                "Same", "Primary", "Longer", "Static", "Positional")},
        "Case": {"C.M", "D.M"}, "Generic": {"Gen.M"}, "Chain": {"D.M"}, "Fields": {"D.M"}, "Maybe": {"D.M"}}


def test_a_csharp_receiver_is_its_nearest_declaration(tmp_path: Path):
    """T-0208: a local, a parameter or a lambda's hides a field in its scope and no farther, and one with no type to read
    is unknown, not the field; a type parameter, two branches of an `#if`, a setter's `value` are unknown too."""
    assert _csharp_calls(tmp_path, {"Two.cs": _CSHARP_TWO, "Use.cs": """\
        namespace N;
        class Use
        {
            C x;
            C value;
            void Hidden(D x) { x.M(); }
            void Var() { var x = Get(); x.M(); }
            void Lambda() { Run(x => x.M()); }
            void Lambdas() { Run((x, y) => x.M()); }
            void After() { Run((D x) => 1); x.M(); }
            void Each() { foreach (var x in All) x.M(); }
            void Pair() { foreach (var (x, y) in All) x.M(); }
            void Pairs() { var (x, y) = Get(); x.M(); }
            void Typed() { (D x, var y) = Get(); x.M(); }
            void Nested() { (var a, var (x, y)) = Get(); x.M(); }
            void Designated(object o) { if (o is var (x, y)) x.M(); }
            void Case(object o) { switch (o) { case var (x, y): x.M(); break; } }
            void Arm(object o) { var y = o switch { var (x, z) => x.M(), _ => 1 }; }
            void Out() { Try(out var x); x.M(); }
            void Query() { var y = from x in All select x.M(); }
            void Join() { var y = from z in All join D w in x.M() on z equals w select z; }
            void Into() { var y = from z in All group z by z into x select x.M(); }
            void Pattern(object o) { if (o is { } x) { } x.M(); }
            void Leaked(object o) { if (o is D x) { } x.M(); }
            void Embedded(object o) { if (o == null) { } else if (o is D x) { } x.M(); }
            void While(object o) { while (o is D x) { } x.M(); }
            void For() { for (D x = null; ; ) { } x.M(); }
            void Catch() { try { } catch (D x) { } x.M(); }
            void Block() { { D x = null; x.M(); } { C x = null; x.M(); } }
            void Section(int i) { switch (i) { case 1: D x = null; break; default: x.M(); break; } }
            void Generic<C>(C x) { x.M(); }
            void Method<D>() { D y = default; y.M(); x.M(); }
            void Inner() { void L(D x) { x.M(); } }
            D Setter { get { return null; } set { value.M(); } }
            void Value() { value.M(); }
            void If()
            {
        #if A
                C y = null;
        #else
                D y = null;
        #endif
                y.M();
            }
        }
        """}) == {
        **{k: {"D.M"} for k in ("Hidden", "Typed", "Leaked", "Section", "Inner")},
        **{k: {"C.M"} for k in ("After", "Embedded", "While", "For", "Catch", "Method", "Value", "Join")},
        "Block": {"C.M", "D.M"}}


def test_a_csharp_receiver_s_method_is_its_type_s_or_its_nearest_base_s(tmp_path: Path):
    """T-0208: an override, a base's, by its count of arguments; sure when every base is the host's, by name past one
    that is not, an extension's (T-0214). Left to the name: a base outside the host first, an interface's method with no
    body, a type with a namesake, a private or a protected method, a delegate, a static method."""
    assert _csharp_calls(tmp_path, {"Two.cs": _CSHARP_TWO, "Types.cs": """\
        namespace N;
        public abstract class Top
        {
            public virtual void Run() { }
            public void Up(int a) { }
            public void Up(int a, int b) { }
            protected void Mine() { }
            private void Hid() { }
            protected D it;
            public Action Act;
            public D Prop { get; }
        }
        public class Low : Top { public override void Run() { } private C it; public new C Prop { get; } }
        public class Lower : Low { void Seen() { it.M(); } void Protected(Lower x) { x.Mine(); } }
        public class Out : Library { public void Run() { } }
        public interface IFace : IOver { void Run(); void Body() { } void IOver.Over() { } Low Prop { get; } }
        public interface IOver { void Over(); }
        public class Face : IFace { void IFace.Run() { } public void Run() { } C IFace.Prop => null; public D Prop { get; } }
        public class Other { void Up() { } void Mine() { } void Hid() { } void Act() { } void Far() { } void Body() { } }
        public class More { void Up() { } void Mine() { } void Hid() { } void Act() { } void Far() { } void Over() { } }
        public enum Kind { One }
        public static class Extensions { public static void Far(this Low x) { } public static void Act(this Kind x) { } }
        """, "Same1.cs": "namespace N1;\npublic class Same { public void Run() { } }\n",
        "Same2.cs": "namespace N2;\npublic class Same { public void Run() { } }\n",
        "Use.cs": """\
        using N1;
        using N2;
        namespace N;
        class Use
        {
            void Override(Low x) { x.Run(); }
            void Based(Low x) { x.Up(1); }
            void Counted(Low x) { x.Up(1, 2); }
            void New(Low x) { x.Prop.M(); }
            void Cast(Out x) { x.Run(); }
            void Library(Out x) { x.Up(1); }
            void Interface(IFace x) { x.Run(); }
            void Default(IFace x) { x.Body(); x.Over(); }
            void Through(IFace x) { x.Prop.Run(); }
            void Explicit(Face x) { x.Run(); x.Prop.M(); }
            void Namesake(Same x) { x.Run(); }
            void Accessible(Low x) { x.Mine(); }
            void Privately(Top x) { x.Hid(); }
            void Delegate(Low x) { x.Act(); }
            void Static(C x) { x.S(); }
            void Extension(Low x) { x.Far(); }
            void Enum(Kind x) { x.Act(); }
        }
        """}) == {
        "Override": {"Low.Run"}, "Based": {"Top.Up"}, "Counted": {"Top.Up"}, "New": {"C.M"}, "Cast": {"Out.Run?"},
        "Default": {"IFace.Body?"}, "Through": {"Low.Run"}, "Explicit": {"Face.Run", "D.M"}, "Seen": {"D.M"},
        "Protected": {"Top.Mine"}, "Extension": {"Extensions.Far?"}, "Enum": {"Extensions.Act?"}}


def test_a_csharp_receiver_s_type_is_the_one_its_file_sees(tmp_path: Path):
    """T-0208: a nested type before a namespace's, `Outer.C` and `N.C` by what is seen of them, a namespace's alias; a
    class nested nearer than a property hides it; an open parameter list takes its counts of arguments and no other."""
    assert _csharp_calls(tmp_path, {"Two.cs": _CSHARP_TWO, "Far.cs": """        namespace Far.Away;
        public class Outer { public class K { public void M() { } } void Bare(K x) { x.M(); } }
        """, "Own.cs": """        namespace Far.Own;
        class Own { void Relative(Away.Outer.K x) { x.M(); } void Unseen(Outer.K x) { x.M(); } }
        """, "Use.cs": """        using pb = global::Far.Away;
        namespace N;
        class Use
        {
            class C { public void M() { } }
            void Nested(C x) { x.M(); }
            void Whole(N.C x) { x.M(); }
            void Aliased(pb::Outer.K x) { x.M(); }
            void Dotted(pb.Outer.K x) { x.M(); }
            void Elsewhere(Away.Outer.K x) { x.M(); }
            D Hidden { get; }
            class In { class Hidden { public static void M() { } } void Nearer() { Hidden.M(); } }
            D Held { get; }
            class Base { private class D { public void M() { } } public class Held { public static void M() { } } }
            class Heir : Base { D x; void Private() { x.M(); } void Inherited() { Held.M(); } }
        }
        class Logger { public void Log(string a, int b = 0) { } public void All(int a, params int[] b) { } }
        class Other { void Log() { } void All() { } }
        class Open
        {
            void Fewer(Logger x) { x.Log("a"); }
            void Every(Logger x) { x.Log("a", 1); }
            void Many(Logger x) { x.All(1, 2, 3); }
            void Beyond(Logger x) { x.Log("a", 1, 2); }
            void Under(Logger x) { x.All(); }
        }
        """}) == {
        **{k: {"Outer.K.M"} for k in ("Bare", "Relative", "Aliased", "Dotted")}, "Nested": {"Use.C.M"}, "Whole": {"C.M"},
        "Private": {"D.M"}, "Fewer": {"Logger.Log"}, "Every": {"Logger.Log"}, "Many": {"Logger.All"}}


def test_a_csharp_extension_of_the_same_count_leaves_a_send_unsure(tmp_path: Path):
    """T-0208: `x.M(..)` is the extension's when no `M` of the class suits the arguments, whose types are not read: by
    name when one of the host takes that count, `this.M(..)` too; a bare or a `base.` call never reaches one. The
    extension's when the argument shows it (T-0214)."""
    assert _csharp_calls(tmp_path, {"Use.cs": """\
        class Message
        {
            public void Write(int a) { }
            void This(string a) { this.Write(a); }
            void Bare() { Write(1); }
        }
        class Heir : Message { void Base() { base.Write(1); } }
        class Other { void Write() { } void Clear() { } }
        class Cleared { public void Clear(int a) { } }
        static class Extensions
        {
            public static void Write(this Message m, string a, int b = 0) { }
            public static void Clear(this Cleared c, int a, int b) { }
        }
        class Use
        {
            void Same(Message x, string a) { x.Write(a); }
            void Path(Use x, string a) { x.Held.Write(a); }
            void Shown(Message x) { x.Write("a"); }
            Message Held { get; }
            void Another(Cleared x) { x.Clear(1); }
        }
        """}) == {
        **{k: {"Message.Write?"} for k in ("This", "Same", "Path")}, "Bare": {"Message.Write"},
        "Shown": {"Extensions.Write?"},
        "Base": {"Message.Write"}, "Another": {"Cleared.Clear"}}


_CSHARP_CHAIN = """\
namespace N;
public class Base { public Name Named(string a) => null; public virtual Base Self() => this; public void End() { } }
public class Builder : Base
{
    public Name Name { get; }
    public Name Property(string a) => null;
    public Name<T> Property<T>(Func<T> a) => null;
    public Name Agree(int a) => null;
    public Name Agree(Name a) => null;
    public Name Differ(int a) => null;
    public Builder Differ(Name a) => null;
    public Name Told(int a) => null;
    public Builder Told(string a) => null;
    public Name Entry(object a) => null;
    public Name<T> Entry<T>(T a) => null;
    public override Builder Self() => this;
    public T Any<T>() => default;
    public async Task<Name> Later() => null;
    public Library Out() => null;
    public Kind? Maybe() => null;
    public static Builder Make() => null;
    public Inner In() => null;
    public class Inner { public void Deep() { } }
}
public class Name { public Builder Back(int a) => null; public Name Key() => this; public void End() { } }
public class Name<T> { public Name<T> Key() => this; public void End() { } }
public struct Kind { public void End() { } }
public interface IFace { Name Fetch(); }
public class Heir : Library { public Name Get() => null; }
public static class Extensions
{
    public static Name Far(this Base b) => null;
    public static Name Near(this Base b) => null;
    public static Builder Near(this Builder b) => null;
}
public class Other { void End() { } void Key() { } void Deep() { } }
"""
CSHARP_CHAINS = {
    "three": ("Builder.Self Name.Back Name.Key", "void Go(Builder b) { b.Name.Key().Back(1).Self(); }"),
    "an override's own type": ("Builder.Self Builder.Property Name.End", 'void Go(Builder b) { b.Self().Property("a").End(); }'),
    "a base's": ("Base.Named Name.End", 'void Go(Builder b) { b.Named("a").End(); }'),
    "a generic one, by its lambda": ("Builder.Property Name.End", "void Go(Builder b) { b.Property(() => 1).End(); }"),
    "overloads that agree": ("Builder.Agree Name.End", "void Go(Builder b, int a) { b.Agree(a).End(); }"),
    "overloads that do not": ("Builder.Differ", "void Go(Builder b, Name a) { b.Differ(a).End(); }"),
    "told by a number": ("Builder.Told Name.End", "void Go(Builder b) { b.Told(1).End(); }"),
    "the generic one before object's": ("Builder.Entry Name.End?", "void Go(Builder b, Name a) { b.Entry(a).End(); }"),
    "a type parameter": ("Builder.Any", "void Go(Builder b) { b.Any<Name>().End(); }"),
    "a library's type": ("Builder.Out", "void Go(Builder b) { b.Out().End(); }"),
    "past a library's type": ("Builder.Out", "void Go(Builder b) { b.Out().Key().End(); }"),
    "awaited": ("Builder.Later Name.End", "async void Go(Builder b) { (await b.Later().ConfigureAwait(false)).End(); }"),
    "a task": ("Builder.Later", "void Go(Builder b) { b.Later().End(); }"),
    "a C? of a struct": ("Builder.Maybe", "void Go(Builder b) { b.Maybe().End(); }"),
    "a ? and a !": ("Name.Key Name.End", "void Go(Name a) { a?.Key()!.End(); }"),
    "a property's": ("Builder.Self Name.End", "void Go(Builder b) { b.Self().Name.End(); }"),
    "a nested class": ("Builder.In Builder.Inner.Deep", "void Go(Builder b) { b.In().Deep(); }"),
    "a static one's": ("Builder.Make? Builder.Self", "void Go() { Builder.Make().Self(); }"),
    "new and a cast": ("Builder.Self Name.End", "void Go(object a) { new Builder().Self(); ((Name)a).End(); }"),
    "a bare call's": ("Use.Mine Name.End", "Name Mine() => null; void Go() { Mine().End(); }"),
    "a local function's": ("Use.Mine?", "Name Mine() => null; void Go() { Builder Mine() => null; Mine().End(); }"),
    "this": ("Use.Mine Name.End", "Name Mine() => null; void Go() { this.Mine().End(); }"),
    "var": ("Builder.Self Name.End", "void Go(Builder b) { var a = b.Self().Name.Key(); a.End(); }"),
    "var of a var": ("Builder.Self Name.End", "void Go(Builder b) { var a = b.Self(); var c = a.Name; var d = c; a.Name.End(); }"),
    "a type written before a value": ("Builder.Self", "void Go(Builder b) { object a = b.Self(); a.End(); }"),
    "an untyped lambda's": ("", "void Go() { Do(b => b.Self().End()); }"),
    "an interface's": ("Name.End?", "void Go(IFace a) { a.Fetch().End(); }"),
    "past a library's base": ("Heir.Get? Name.End?", "void Go(Heir a) { a.Get().End(); }"),
    "an extension's": ("Extensions.Far? Name.End?", "void Go(Builder b) { b.Far().End(); }"),
    "the nearest extension's": ("Extensions.Near? Builder.Self?", "void Go(Builder b) { b.Near().Self(); }"),
    "a delegate's": ("", "Func<Name> Mine; void Go() { this.Mine().End(); }"),
}


@pytest.mark.parametrize("name", CSHARP_CHAINS)
def test_a_csharp_send_on_a_calls_value_goes_by_the_type_it_returns(tmp_path: Path, name: str):
    """T-0214 (efcore's `modelBuilder.Entity<A>().HasOne(..).WithMany(..)`): the value of a call has the type its method
    declares, one its overloads of the count, and of the arguments that show what they are, agree on; `var x` too."""
    expected, code = CSHARP_CHAINS[name]
    calls = _csharp_calls(tmp_path, {"Chain.cs": _CSHARP_CHAIN, "Use.cs": f"namespace N;\nclass Use {{ {code} }}\n"})["Go"]
    if name in ("three", "var"):  # each call of the chain, not all listed
        assert set(expected.split()) <= calls
    else:
        assert calls == set(expected.split())


_CSHARP_GIVEN = """\
namespace N;
public class Model
{
    public void Plain(Action<Entity> build) { }
    public void Nullable(string name, System.Action<Entity>? build = null) { }
    public void Func(Func<Entity, int> read) { }
    public void Tree(Expression<Func<Entity, int>> read) { }
    public void Pair(Action<Entity, Other> build) { }
    public void Named(Action<Other> first = null, Action<Entity> second = null) { }
    public void Generic(Action<Entity> build) { }
    public void Generic<T>(Action<Entity<T>> build) { }
    public void Agree(int a, Action<Entity> build) { }
    public void Agree(Name a, Action<Entity> build) { }
    public void Differ(int a, Action<Entity> build) { }
    public void Differ(Name a, Action<Other> build) { }
    public void Counted(Action<Other> build) { }
    public void Counted(Action<Entity, Other> build) { }
    public void Class(Action<Entity> build, Action<Other> then) { }
    public void Class(Action<Other> build, Other then) { }
    public void Class(Action<Other> build, IReadOnlyList<Other> then) { }
    public void Object(string name, object value) { }
    public void Object(string name, Other value) { }
    public void Own<T>(Action<T> build) { }
    public void Delegate(Build build) { }
    public void Delegate(Action<Entity> build) { }
    public Model Self() => this;
}
public class Model<T> { public void Held(Action<T> build) { } }
public class Entity { public Name Property(string a) => null; public void Owns(Action<Owned> build) { } public void End() { } }
public class Entity<T> { public void End() { } }
public class Owned { public void End() { } }
public class Name { public void End() { } }
public class Other { public void End() { } public void Property(string a) { } }
public static class Extensions { public static void Far(this Model m, string a, Action<Entity> build) { } }
"""
CSHARP_GIVEN = {
    "an Action's": ("Model.Plain Entity.End", "m.Plain(b => b.End());"),
    "chained": ("Model.Plain Entity.Property Name.End", 'm.Plain(b => { b.Property("a").End(); });'),
    "an optional one's": ("Model.Nullable Entity.End", 'm.Nullable("a", b => b.End());'),
    "a Func's": ("Model.Func Entity.End", "m.Func((b) => b.End());"),
    "an Expression's": ("Model.Tree Entity.End", "m.Tree(b => b.End());"),
    "the first of two": ("Model.Pair Entity.End", "m.Pair((b, c) => b.End());"),
    "the second of two": ("Model.Pair Other.End", "m.Pair((b, c) => c.End());"),
    "an async one's": ("Model.Plain Entity.End", "m.Plain(async b => b.End());"),
    "a named argument's": ("Model.Named Entity.End", "m.Named(second: b => b.End());"),
    "after a comment": ("Model.Nullable Entity.End", 'm.Nullable("a", /* c */ b => b.End());'),
    "through a var": ("Model.Plain Entity.Property Name.End", 'm.Plain(b => { var c = b.Property("a"); c.End(); });'),
    "after a call": ("Model.Self Model.Plain Entity.End", "m.Self().Plain(b => b.End());"),
    "a lambda in a lambda": ("Model.Plain Entity.Owns Owned.End", "m.Plain(b => b.Owns(c => c.End()));"),
    "one of the same name in it": ("Model.Plain Entity.Owns Owned.End", "m.Plain(b => b.Owns(b => b.End()));"),
    "an extension's": ("Extensions.Far? Entity.End?", 'm.Far("a", b => b.End());'),
    "a bare call's": ("Use.Mine Entity.End", "Mine(b => b.End());"),
    "the generic one": ("Model.Generic Entity.End", "m.Generic<int>(b => b.End());"),
    "the generic one or not": ("Model.Generic?", "m.Generic(b => b.End());"),
    "overloads that agree": ("Model.Agree? Entity.End", "m.Agree(a, b => b.End());"),
    "overloads that do not": ("Model.Differ?", "m.Differ(a, b => b.End());"),
    "told by the parameters' count": ("Model.Counted? Other.End", "m.Counted(b => b.End());"),
    "told by a class, never a lambda's": ("Model.Class Entity.End", "m.Class(b => b.End(), c => { });"),
    "a type parameter's": ("Model.Own", "m.Own(b => b.End());"),
    "a type parameter's of the class": ("Model.Held", "g.Held(b => b.End());"),
    "a delegate not read": ("Model.Delegate?", "m.Delegate(b => b.End());"),
    "a library's method's": ("", "l.Do(b => b.End());"),
    "an outer name hidden": ("Model.Own Model.Plain Entity.End", "Other b = null; m.Own(b => b.End()); m.Plain(b => b.End());"),
    "an outer name after it": ("Model.Plain Other.End", "Other b = null; m.Plain(b => { }); b.End();"),
    "a name the receiver has too": ("Model.Self Model.Plain", "var c = m.Self(); c.Plain(m => { }); m.Plain(c => { });"),
}


@pytest.mark.parametrize("name", CSHARP_GIVEN)
def test_a_csharp_untyped_lambda_s_parameter_has_the_type_its_call_gives(tmp_path: Path, name: str):
    """T-0219 (efcore's `modelBuilder.Entity<A>(b => b.Property(..).HasColumnName(..))`): `b` is the `C` of the `Action<C>`,
    `Func<C, R>` or `Expression` of one at the lambda's place, when the overloads the call may be of agree on it."""
    expected, code = CSHARP_GIVEN[name]
    assert _csharp_calls(tmp_path, {"Given.cs": _CSHARP_GIVEN, "Use.cs": (
        "using X = N.Other;\nnamespace N;\nclass Use { void Mine(Action<Entity> build) { }\n"
        f"void Go(Model m, Model<int> g, Library l, int a) {{ {code} }} }}\n")})["Go"] == set(expected.split())


def test_a_csharp_lambda_goes_to_no_class_and_to_an_object_when_its_parameters_are_typed(tmp_path: Path):
    """T-0219: `F(string, object)` takes `() => 1` since C# 10, `F(string, Other)` never does; and no `b => 1` is an
    `object`: neither overload then takes it, and the call goes by its name."""
    calls = READERS["csharp"](Project(tmp_path, {"Given.cs": _CSHARP_GIVEN, "Use.cs": """\
        namespace N;
        class Use
        {
            void None(Model m) { m.Object("a", () => 1); }
            void Typed(Model m) { m.Object("a", (int b) => 1); }
            void Untyped(Model m) { m.Object("a", b => 1); }
        }
        """}))
    assert {(e["source"].rsplit("_", 1)[-1], e["confidence"]) for e in calls["links"] if e["relation"] == "calls"} \
        == {("none", "EXTRACTED"), ("typed", "EXTRACTED"), ("untyped", "INFERRED")}


def test_a_csharp_deep_lambda_costs_no_depth(tmp_path: Path):
    """T-0219: lambdas in lambdas are read no deeper than `CS_VARS`."""
    code = "m.Plain(b0 => " + "".join(f"b{i}.Again(b{i + 1} => " for i in range(60)) + "b60.End()" + ")" * 61
    calls = _csharp_calls(tmp_path, {
        "Given.cs": _CSHARP_GIVEN.replace("public class Entity {", "public class Entity { public void Again(Action<Entity> a) { }"),
        "Use.cs": f"namespace N;\nclass Use {{ void Go(Model m) {{ {code}; }} }}\n"})
    assert calls["Go"] >= {"Model.Plain", "Entity.Again"}


def test_a_csharp_long_chain_costs_no_depth(tmp_path: Path):
    """T-0214: a generated file's chain of thousands of calls, or `var`s each of the one before, are read no deeper than
    `STEPS` and `CS_VARS`: the calls past them stay with the name."""
    chain = "b" + ".Self()" * 3000
    variables = "var a0 = b;" + "".join(f" var a{i + 1} = a{i}.Self();" for i in range(300))
    calls = _csharp_calls(tmp_path, {"Chain.cs": _CSHARP_CHAIN, "Use.cs": (
        f"namespace N;\nclass Use {{ void Go(Builder b) {{ {chain}; }} void Var(Builder b) {{ {variables} a300.End(); }} }}\n")})
    assert calls["Go"] >= {"Builder.Self"}


def test_a_csharp_class_in_no_project_is_not_the_one_a_project_s_file_sees(tmp_path: Path):
    """T-0214: efcore keeps copies of its `DbContext` in `eng/../fixtures`, in the folder of no project."""
    kept = "namespace T;\npublic class Kept { public void Run() { } }\n"
    contribution = READERS["csharp"](Project(tmp_path, {
        "src/a.csproj": "<Project />", "test/b.csproj": "<Project />", "src/Kept.cs": kept, "eng/fixtures/Kept.cs": kept,
        "test/Use.cs": "namespace T;\nclass Use { void Go(Kept x) { x.Run(); } }\n",
        "eng/Use.cs": "namespace T;\nclass Use { void Go(Kept x) { x.Run(); } }\n"}))
    where = {n["id"]: n["source_file"] for n in contribution["nodes"]}
    assert {(where[e["source"]], where[e["target"]], e["confidence"]) for e in contribution["links"]
            if e["relation"] == "calls"} == {("test/Use.cs", "src/Kept.cs", "EXTRACTED")}


def _swift_calls(tmp_path: Path, files: dict[str, str]) -> dict[str, set[str]]:
    """What each Swift function calls, by its name: `file::name` of its targets, an overload with its line."""
    contribution = generic.contribute(SWIFT, Project(tmp_path, files), resolve=swift.resolve)
    named = {n["id"]: n["name"] + (n["source_location"] if n["kind"] == "overload" else "") for n in contribution["nodes"]}
    where = {n["id"]: posixpath.basename(n["source_file"]) for n in contribution["nodes"]}
    calls = defaultdict(set)
    for e in contribution["links"]:
        if e["relation"] == "calls":
            assert e["confidence"] == "INFERRED"
            calls[named[e["source"]]].add(f"{where[e['target']]}::{named[e['target']]}")
    return calls


# Two types so that no `m` nor `s` is alone in the host: a send the reader leaves to the name links nothing
_SWIFT_TWO = """\
class Foo {
  func m() {}
  static func s() {}
}
class Bar {
  func m() {}
  static func s() {}
}
"""


def test_a_swift_send_goes_to_the_method_of_its_receivers_type(tmp_path: Path):
    """T-0206: `self.m()`, `super.m()`, `X.m()`, and `x.m()`, `self.x.m()`, `x` a property, a parameter or a local whose
    type is written, or built by `X(..)`."""
    calls = _swift_calls(tmp_path, {
        "Sources/M/two.swift": _SWIFT_TWO,
        "Sources/M/a.swift": """\
            class Sub: Foo, Sendable {
              let x: Bar
              var y: Bar?
              func onSelf() { self.m() }
              func onWeak() { later { [weak self] in self?.m() } }
              override func m() { super.m() }
              static func onType() { Bar.s() }
              func onSelfType() { Self.s() }
              func onProperty() { x.m() }
              func onSelfProperty() { self.x.m() }
              func onOptional() { y?.m() }
              func onPath(z: Sub) { z.x.m() }
            }
            func parameter(x: Bar) { x.m() }
            func existential(_ x: any Foo) { x.m() }
            func local() {
              let x = Bar()
              x.m()
            }
            func written() {
              let x: Foo = make()
              x.m()
            }
            """})
    assert calls == {
        "Sub.onSelf": {"a.swift::Sub.m"}, "Sub.onWeak": {"a.swift::Sub.m"}, "Sub.m": {"two.swift::Foo.m"},
        "Sub.onType": {"two.swift::Bar.s"}, "Sub.onSelfType": {"two.swift::Foo.s"},
        "Sub.onProperty": {"two.swift::Bar.m"}, "Sub.onSelfProperty": {"two.swift::Bar.m"},
        "Sub.onOptional": {"two.swift::Bar.m"}, "Sub.onPath": {"two.swift::Bar.m"},
        "parameter": {"two.swift::Bar.m"}, "existential": {"two.swift::Foo.m"}, "local": {"two.swift::Bar.m"},
        "written": {"two.swift::Foo.m"}}


def test_a_swift_receiver_another_name_hides_is_unknown(tmp_path: Path):
    """T-0206: a local, a closure's parameter, a pattern, a type parameter, a nested namesake or a base outside the host
    may be what a receiver names: its send is left to the name."""
    calls = _swift_calls(tmp_path, {
        "Sources/M/two.swift": _SWIFT_TWO,
        "Sources/M/a.swift": """\
            class C {
              let x: Foo
              func rebound(y: Bar?) { if let x = y { x.m() } }
              func looped(ys: [Bar]) { for x in ys { x.m() } }
              func closed(ys: [Bar]) { ys.forEach { x in x.m() } }
              func matched(y: E) { switch y { case .a(let x): x.m() } }
              func tried() { let x = try? Foo(); x.m() }
              func many(x: Foo...) { x.m() }
              func unwrapped(x: Foo?) { x.m() }
              func m() {}
              func captured(o: Bar) { later { [self = o] in self.m() } }
            }
            func outer<Bar>(y: Bar) { func inner(x: Bar) { x.m() } }
            func generic<Foo: P>(x: Foo) {
              x.m()
              Foo.s()
            }
            struct Box<Foo> {
              let x: Foo
              func held() { self.x.m() }
            }
            enum O {
              struct Foo {}
              static func nested(x: Foo) {
                x.m()
                Foo.s()
              }
            }
            protocol P {}
            extension P { func m() {} }
            class View: UIView, P {
              func outside() { self.m() }
              func above() { super.m() }
            }
            """})
    assert calls == {}


def test_a_swift_type_is_its_modules(tmp_path: Path):
    """T-0206: swift-nio's near-copies `_NIOFileSystem` and `NIOFS`: a type is that of the file's module, or of the one
    it imports, public or `@testable`; of two imported, neither."""
    copy = "public struct H { public func m() {} }\nstruct Own { func m() {} }\n"
    calls = _swift_calls(tmp_path, {
        "Sources/A/a.swift": copy + "func inA(h: H) { h.m() }\n",
        "Sources/B/b.swift": copy + "func inB(h: H) { h.m() }\n",
        "Sources/C/c.swift": "import B\nfunc inC(h: H) { h.m() }\nfunc hidden(h: Own) { h.m() }\n",
        "Tests/BTests/t.swift": "@testable import B\nfunc testable(h: Own) { h.m() }\n",
        "Tests/AllTests/u.swift": "import A\nimport B\nfunc both(h: H) { h.m() }\n",
        "Tests/NoTests/v.swift": "func neither(h: H) { h.m() }\n"})
    assert calls == {"inA": {"a.swift::H.m"}, "inB": {"b.swift::H.m"}, "inC": {"b.swift::H.m"},
                     "testable": {"b.swift::Own.m"}}


def test_a_swift_protocols_method_is_its_requirement_or_its_default(tmp_path: Path):
    """T-0206: a send on a protocol goes to its requirement, one on a type that conforms to its own method, else to the
    protocol's default; to none when the host extends a protocol that is not its own."""
    calls = _swift_calls(tmp_path, {
        "Sources/M/two.swift": _SWIFT_TWO + "struct Baz { func go() {}\n  func rd() {} }\n",
        "Sources/M/a.swift": """\
            protocol P { func m(); func go() }
            extension P { func m() {} }
            struct Own: P { func m() {}; func go() {} }
            struct Default: P { func go() {} }
            func onProtocol(p: any P) { p.go() }
            func onOwn(p: Own) { p.m() }
            func onDefault(p: Default) { p.m() }
            extension Library { func rd(_ p: Path) {} }
            class Mem: Library { func rd(_ p: Other.Path) {} }
            func onLibrary(p: Mem) { p.rd(q) }
            """})
    assert calls == {"onProtocol": {"a.swift::P.go"}, "onOwn": {"a.swift::Own.m"}, "onDefault": {"a.swift::P.m"}}


def test_a_swift_overload_is_told_by_its_arguments_labels(tmp_path: Path):
    """T-0206: by the labels, a default left out, a trailing closure any parameter's; a call that fits none, or several
    of one count, is no overload's for sure."""
    calls = _swift_calls(tmp_path, {
        "Sources/M/a.swift": """\
            class A {
              func go(a: Int, b: Int = 1) {}
              func go(c: Int) {}
              func then(x: Int, y: Int) {}
              func then(_ d: Int = 0, run: () -> Void) {}
              func on(_ x: Int) {}
              func on(_ x: String) {}
              func run(on q: Queue) {}
              func run(on q: Queue = .main, _ body: () -> Void) {}
              func queue() { self.run { 1 } }
              func default() { self.go(a: 1) }
              func label() { self.go(c: 1) }
              func trailing() { self.then { 1 } }
              func none() { self.go(z: 1) }
              func several() { self.on(1) }
            }
            struct Z { func go() {}; func on() {}; func then() {}; func run() {} }
            """})
    assert calls == {"A.default": {"a.swift::A.goL2"}, "A.label": {"a.swift::A.goL3"}, "A.trailing": {"a.swift::A.thenL5"},
                     "A.several": {"a.swift::A.on"}, "A.queue": {"a.swift::A.run"}}


def test_a_swift_local_of_a_types_block_is_no_property(tmp_path: Path):
    """T-0206: only what a type's body declares is its property, not a local of its `deinit` or of a stored closure."""
    calls = _swift_calls(tmp_path, {
        "Sources/M/two.swift": _SWIFT_TWO,
        "Sources/M/a.swift": """\
            class Base { var db: Foo }
            class Heir: Base {
              deinit { let db = Bar() }
              func inherited() { db.m() }
            }
            class Page: UIViewController {
              lazy var h = { let view = Foo(); return view }()
              func outside() { view.m() }
            }
            """})
    assert calls == {"Heir.inherited": {"two.swift::Foo.m"}}


def test_a_swift_extension_of_a_path_is_not_its_last_names(tmp_path: Path):
    """T-0206: `extension FileDescriptor.OpenOptions` (swift-nio's) is no extension of the host's `OpenOptions`, but
    `extension Outer.Kept` is one of its own nested type."""
    calls = _swift_calls(tmp_path, {
        "Sources/M/two.swift": _SWIFT_TWO + "struct OpenOptions { func own() {} }\nstruct Other { func own() {} }\nstruct Outer { struct Kept {} }\n",
        "Sources/M/a.swift": """\
            extension FileDescriptor.OpenOptions {
              func m() {}
              func onSelf() { self.m(); self.own() }
            }
            extension Outer.Kept {
              func m() {}
              func onKept() { self.m() }
            }
            func onTop(o: OpenOptions) { o.m() }
            """})
    assert calls == {"Kept.onKept": {"a.swift::Kept.m"}}


def test_a_swift_static_method_is_not_its_instances(tmp_path: Path):
    """T-0206: `X.m()` goes to a static method, `self.m()` to one of its own method's kind, `x.m()` to an instance's."""
    calls = _swift_calls(tmp_path, {
        "Sources/M/two.swift": _SWIFT_TWO,
        "Sources/M/a.swift": """\
            class Sub: Foo {
              static func m() {}
              func s() {}
              func onSelf() { self.m() }
              static func onStatic() { self.m() }
              func onType() { Sub.s() }
            }
            class Lone { class func setUp() {} }
            class Other { func setUp() {} }
            class Heir: Lone { func setUp() { super.setUp() } }
            func onValue(x: Sub) { x.m() }
            """})
    assert calls == {"Sub.onSelf": {"two.swift::Foo.m"}, "Sub.onStatic": {"a.swift::Sub.m"},
                     "Sub.onType": {"two.swift::Foo.s"}, "onValue": {"two.swift::Foo.m"}}


def test_a_swift_scoped_import_opens_no_module(tmp_path: Path):
    """T-0206: `import struct A.K` brings `K` and no other type of `A`; `import struct Foundation.Data`, no host's `Data`."""
    calls = _swift_calls(tmp_path, {
        "Sources/A/a.swift": "public struct K { public func m() {} }\npublic struct Data { public func m() {} }\n",
        "Sources/B/b.swift": "import struct A.K\nfunc scoped(k: K) { k.m() }\nfunc unopened(d: Data) { d.m() }\n",
        "Sources/C/c.swift": "import A\nimport struct Foundation.Data\nfunc outside(d: Data) { d.m() }\n"
                             "func opened(k: K) { k.m() }\n"})
    assert calls == {"scoped": {"a.swift::K.m"}, "opened": {"a.swift::K.m"}}

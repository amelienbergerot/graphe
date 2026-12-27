"""The Kotlin reader (T-0141): its scopes, its receivers' types and its extension functions, over the JVM family's
nodes."""
from __future__ import annotations

import sys
from pathlib import Path

from test_generic import Project

from graphe import generic
from graphe.kotlin import File, Source, _read_file
from graphe.readers import READERS


def _read(tmp_path: Path, files: dict[str, str]) -> dict:
    return READERS["java"](Project(tmp_path, files))


def _links(contribution: dict, relation: str = "calls") -> dict[tuple[str, str], str]:
    return {(e["source"], e["target"]): e["confidence"] for e in contribution["links"] if e["relation"] == relation}


def _named(contribution: dict, rel: str) -> dict[tuple[int, str], str]:
    """A file's sites' verdicts by their line and name: a line may hold several (a chain)."""
    return {(s["line"], s["name"]): s["verdict"] for s in contribution["sites"] if s["file"] == rel}


def test_a_kotlin_declaration_without_a_body_is_a_node(tmp_path: Path):
    """ktor's `ByteWriteChannel.flushAndClose()`, an interface's, is `abstract`, as Java's (T-0081), an implementation
    overriding it; a top-level `expect fun` is a function; an `external fun` (libsignal's JNI) is none, as Java's
    `native`."""
    kotlin = _read(tmp_path, {
        "a/Channel.kt": """\
            package a

            interface Channel {
                suspend fun flush()
                fun <T> Int.scaled(by: T): Int
            }

            class Pipe : Channel {
                override suspend fun flush() {
                }
            }

            internal expect fun clear(key: String)

            object Native {
                external fun hash(): Long
            }
            """,
    })
    kinds = {n["id"]: n["kind"] for n in kotlin["nodes"]}
    assert kinds["a_channel_kt_abstract_channel_flush"] == "abstract"
    assert kinds["a_channel_kt_abstract_int_scaled"] == "abstract"
    assert kinds["a_channel_kt_clear"] == "function"
    assert not [i for i in kinds if "hash" in i]
    assert ("a_channel_kt_pipe_flush", "a_channel_kt_abstract_channel_flush") in _links(kotlin, "overrides")


def test_a_bare_kotlin_call_is_settled_by_its_scopes(tmp_path: Path):
    """ktor's `testApplication`, `assertFailsWith` (T-0185): a bare call goes to its class's member, one up its chain or
    its companion's, then to the function the file imports (its alias too), its package's, a star import's; never to a
    namesake the file does not see, nor when it imports a library's."""
    kotlin = _read(tmp_path, {
        "lib/Tools.kt": """\
            package lib

            fun build() {
            }

            fun pack() {
            }

            fun starred() {
            }

            fun hidden() {
            }
            """,
        "other/Tools.kt": """\
            package other

            fun build() {
            }

            fun near() {
            }

            fun assertFailsWith() {
            }
            """,
        "app/Base.kt": """\
            package app

            open class Base {
                fun inherited() {
                }
            }

            fun near() {
            }
            """,
        "app/Main.kt": """\
            package app

            import lib.build
            import lib.pack as wrap
            import kotlin.test.hidden
            import lib.*

            class Main : Base() {
                fun own() {
                }
                fun run() {
                    own()
                    inherited()
                    make()
                    build()
                    wrap()
                    near()
                    starred()
                    hidden()
                    assertFailsWith()
                }
                companion object {
                    fun make() {
                    }
                }
            }
            """,
    })
    calls, named = _links(kotlin), _named(kotlin, "app/Main.kt")
    assert calls == {("app_main_kt_main_run", target): "EXTRACTED" for target in (
        "app_main_kt_main_own", "app_base_kt_base_inherited", "app_main_kt_main_make", "lib_tools_kt_build",
        "lib_tools_kt_pack", "app_base_kt_near", "lib_tools_kt_starred")}
    assert named[(19, "hidden")] == named[(20, "assertFailsWith")] == "external"


def test_a_kotlin_extension_is_linked_by_its_receiver_s_type(tmp_path: Path):
    """libsignal's `this.toFfiArgType()` (T-0038), one extension per type: the one whose receiver type is the value's,
    declared (a parameter, a property, a local by its initial value, a function's result) or tested (`is`), up its
    chain of classes; a member wins over an extension of its name; a type no extension is of (`String`) is `external`."""
    kotlin = _read(tmp_path, {
        "m/Types.kt": """\
            package m

            interface Shape {
                fun area(): Int
            }

            class Circle : Shape {
                override fun area(): Int = 1
                fun twin(): Circle = Circle()
            }

            class Square(val inner: Circle) : Shape {
                override fun area(): Int = 2
                fun wrap() {
                }
            }

            fun Circle.wrap() {
            }

            fun Shape.show() {
            }

            fun Circle.toArg(): Square = Square(this)

            fun Square.toArg(): Circle = this.inner
            """,
        "m/Use.kt": """\
            package m

            fun use(circle: Circle, square: Square?, text: String, any: Any) {
                circle.toArg()
                square?.toArg()
                square!!.wrap()
                circle.wrap()
                circle.show()
                square.inner.toArg()
                val made = circle.toArg()
                made.toArg()
                circle.twin().twin().toArg()
                text.toArg()
                if (any is Square) {
                    any.toArg()
                }
                if (any !is Circle) return
                any.toArg()
            }

            fun Square.self() {
                toArg()
                this.wrap()
                area()
            }
            """,
    })
    lines = {(int(e["source_location"][1:]), e["target"]): e["confidence"] for e in kotlin["links"]
             if e["relation"] == "calls" and e["source_file"] == "m/Use.kt"}
    circle, square = "m_types_kt_circle_toarg", "m_types_kt_square_toarg"
    assert lines == {key: "EXTRACTED" for key in (
        (4, circle), (5, square), (6, "m_types_kt_square_wrap"), (7, "m_types_kt_circle_wrap"),
        (8, "m_types_kt_shape_show"), (9, circle), (10, circle), (11, square), (12, "m_types_kt_circle_twin"),
        (12, circle), (15, square), (18, circle), (22, square), (23, "m_types_kt_square_wrap"),
        (24, "m_types_kt_square_area"))}
    assert _named(kotlin, "m/Use.kt")[(13, "toArg")] == "external"


def test_a_kotlin_lambda_s_receiver_is_its_parameter_s(tmp_path: Path):
    """ktor's `testApplication { routing { get("/") { .. } } }` (T-0185): in a lambda, a bare call is sent on the
    receiver its parameter's type declares, through a `typealias` too, the innermost first; the standard library's
    scope functions (`apply`, `let`) hand on their receiver."""
    kotlin = _read(tmp_path, {
        "r/Route.kt": """\
            package r

            class Context {
                fun respond(text: String) {
                }
            }

            typealias Handler = suspend Context.() -> Unit

            open class Route {
                fun handle(body: Handler) {
                }
            }

            class App {
                fun routing(configure: Route.() -> Unit) {
                }
                fun start() {
                }
            }

            fun Route.get(path: String, body: Handler) {
            }

            fun App.get(path: String) {
            }

            fun testApp(block: suspend App.() -> Unit) = Unit

            fun <T> on(value: T, block: (T) -> Unit) {
            }
            """,
        "t/Test.kt": """\
            package t

            import r.*

            class Test {
                fun routes() = testApp {
                    routing {
                        get("/") {
                            respond("x")
                            start()
                        }
                        handle { respond("y") }
                    }
                    get("/a")
                }

                fun scoped(app: App) {
                    app.apply { start() }
                    app.let { it.start() }
                    on(app) { given -> given.start() }
                    listOf(app).forEach { it.start() }
                }
            }
            """,
    })
    lines = {(int(e["source_location"][1:]), e["target"]): e["confidence"] for e in kotlin["links"]
             if e["relation"] == "calls"}
    route, start = "r_route_kt_", "r_route_kt_app_start"
    assert lines == {key: "EXTRACTED" for key in (
        (6, route + "testapp"), (7, route + "app_routing"), (8, route + "route_get"), (9, route + "context_respond"),
        (10, start), (12, route + "route_handle"), (12, route + "context_respond"), (14, route + "app_get"),
        (18, start), (19, start), (20, route + "on"), (20, start), (21, start))}


def test_a_capitalised_kotlin_call_is_a_class_s_or_a_function_s(tmp_path: Path):
    """ktor's `ConcurrentSet()`, a function, `MockEngine { }`, its companion's `invoke`, and `LastModifiedVersion(date)`,
    the function its argument's type picks over the class's constructor (T-0185): a `calls` link; a constructor's is
    the class's `references`, by the file's imports (`Outer.Inner` too), not a namesake's."""
    kotlin = _read(tmp_path, {
        "k/Kinds.kt": """\
            package k

            class Config

            class Engine(val config: Config) {
                companion object {
                    operator fun invoke(handler: () -> Unit): Engine = Engine(Config())
                }
            }

            class Version(val at: Int)

            fun Version(text: String): Version = Version(1)

            fun ConcurrentSet(): Config = Config()

            sealed class Outer {
                class Inner(val x: Int)
            }
            """,
        "z/Inner.kt": """\
            package z

            class Inner(val x: Int)
            """,
        "u/Use.kt": """\
            package u

            import k.*

            fun use() {
                Engine { }
                Engine(Config())
                Version("a")
                Version(2)
                ConcurrentSet()
                Outer.Inner(1)
                Inner(1)
            }
            """,
    })
    calls = {(int(e["source_location"][1:]), e["target"]): e["confidence"] for e in kotlin["links"]
             if e["relation"] == "calls" and e["source_file"] == "u/Use.kt"}
    kinds = "k_kinds_kt_"
    assert calls == {(6, kinds + "engine_invoke"): "EXTRACTED", (8, kinds + "version_2"): "EXTRACTED",
                     (10, kinds + "concurrentset"): "EXTRACTED"}
    references = {(int(e["source_location"][1:]), e["target"]) for e in kotlin["links"]
                  if e["relation"] == "references" and e["source_file"] == "u/Use.kt"}
    assert references == {(7, kinds + "engine"), (7, kinds + "config"), (9, kinds + "version"),
                          (11, kinds + "outer_inner")}


def _lines(contribution: dict, rel: str, relation: str = "calls") -> dict[tuple[int, str], str]:
    """A file's links by their line and target."""
    return {(int(e["source_location"][1:]), e["target"]): e["confidence"] for e in contribution["links"]
            if e["relation"] == relation and e["source_file"] == rel}


PLATFORMS = {
    "io/common/src/Clock.kt": """\
        package io

        expect class Clock() {
            fun now(): Long
        }

        expect fun start(clock: Clock, delay: Int = 0)
        """,
    "io/jvm/src/Clock.kt": """\
        package io

        actual class Clock {
            actual fun now(): Long = 1
            fun nanos() {
            }
        }

        actual fun start(clock: Clock, delay: Int) {
        }
        """,
    "io/js/src/Clock.kt": """\
        package io

        actual class Clock {
            actual fun now(): Long = 2
        }

        actual fun start(clock: Clock, delay: Int) {
        }
        """,
    "io/common/test/ClockTest.kt": """\
        package io

        fun common() {
            start(Clock())
            Clock().now()
        }
        """,
    "io/jvm/test/ClockTest.kt": """\
        package io

        fun jvm(clock: Clock) {
            start(clock)
            clock.now()
            clock.nanos()
        }
        """,
}


def test_a_kotlin_platform_s_actual_is_reached_from_its_own_files(tmp_path: Path):
    """ktor's `createAndStartServer` (T-0185): from a common file, the `expect` declaration; from a platform's, its own
    `actual`, whose defaults are written on the `expect`; never another platform's."""
    kotlin = _read(tmp_path, PLATFORMS)
    common, jvm = "io_common_src_clock_kt_", "io_jvm_src_clock_kt_"
    assert _lines(kotlin, "io/common/test/ClockTest.kt") == {
        (4, common + "start"): "EXTRACTED", (5, common + "abstract_clock_now"): "EXTRACTED"}
    assert _lines(kotlin, "io/jvm/test/ClockTest.kt") == {
        (4, jvm + "start"): "EXTRACTED", (5, jvm + "clock_now"): "EXTRACTED", (6, jvm + "clock_nanos"): "EXTRACTED"}


def test_kotlin_files_read_in_processes_are_the_same(tmp_path: Path, monkeypatch):
    """A host heavy enough is read by several processes (ktor's 2653 files): the same links and verdicts."""
    alone = _read(tmp_path / "alone", PLATFORMS)
    monkeypatch.setattr(generic, "SPLIT_BYTES", 0)
    split = _read(tmp_path / "split", PLATFORMS)
    assert split["links"] == alone["links"] and split["sites"] == alone["sites"]


def test_the_nearest_kotlin_scope_wins(tmp_path: Path):
    """ktor's `test { }` and `config { }` (T-0185): a local function wins over a lambda's receiver's member; a class's
    own extension is offered to a lambda's receiver; a property whose function type refuses the arguments leaves the
    call to the extension of its name."""
    kotlin = _read(tmp_path, {
        "s/Scope.kt": """\
            package s

            class Options {
                fun engine() {
                }
            }

            class Builder {
                var config: Options.() -> Unit = {}
                fun run() {
                }
            }

            fun Builder.config(block: Options.() -> Unit) {
            }

            fun build(block: Builder.() -> Unit) {
            }

            class Suite {
                private fun Builder.negotiate() {
                }
                fun all() {
                    fun run() {
                    }
                    build {
                        run()
                        negotiate()
                        config { engine() }
                    }
                }
            }
            """,
    })
    calls = {target for line, target in _lines(kotlin, "s/Scope.kt") if line > 24}
    scope = "s_scope_kt_"
    assert calls == {scope + "build", scope + "builder_negotiate", scope + "builder_config", scope + "options_engine"}


def test_a_kotlin_overload_is_picked_by_its_arguments(tmp_path: Path):
    """ktor's `form { }` and `ByteReadChannel(text)`, functions of one name in several files: among those that take a
    call's arguments, the most specific by their types, then the one with fewer defaults used; none (a number for a
    library's type) is `external`."""
    kotlin = _read(tmp_path, {
        "o/One.kt": """\
            package o

            import java.time.Duration

            fun form(name: String? = null, block: () -> Unit) {
            }

            fun take(value: Any) {
            }

            fun wait(value: Duration) {
            }

            fun unsigned(value: UInt) {
            }
            """,
        "o/Two.kt": """\
            package o

            fun form(name: String? = null, about: String? = null, block: () -> Unit) {
            }

            fun take(value: String) {
            }
            """,
        "o/Use.kt": """\
            package o

            fun use() {
                form { }
                form("a", "b") { }
                take("a")
                take(1)
                wait(5)
                unsigned(5u)
            }
            """,
    })
    assert _lines(kotlin, "o/Use.kt") == {key: "EXTRACTED" for key in (
        (4, "o_one_kt_form"), (5, "o_two_kt_form"), (6, "o_two_kt_take"), (7, "o_one_kt_take"),
        (9, "o_one_kt_unsigned"))}
    assert _named(kotlin, "o/Use.kt")[(8, "wait")] == "external"


def test_a_kotlin_send_on_an_unknown_value_is_left_to_the_name(tmp_path: Path):
    """What the reader cannot type (a library's result) goes to the one definition the file may see, by name, several
    are `ambiguous`; a library's class nothing imports (`Thread.sleep`) is no unknown value."""
    kotlin = _read(tmp_path, {
        "g/Guess.kt": """\
            package g

            import lib.fetch

            class One {
                fun only() {
                }
                fun both() {
                }
                fun sleep(millis: Long) {
                }
            }

            class Two {
                fun both() {
                }
            }

            fun use() {
                val value = fetch()
                value.only()
                value.both()
                Thread.sleep(5)
            }
            """,
    })
    assert _lines(kotlin, "g/Guess.kt") == {(21, "g_guess_kt_one_only"): "INFERRED"}
    named = _named(kotlin, "g/Guess.kt")
    assert (named[(21, "only")], named[(22, "both")], named[(23, "sleep")]) == ("ours?", "ambiguous", "external")


def test_kotlin_and_java_reach_each_other_s_classes(tmp_path: Path):
    """libsignal's `ServiceId.Aci.parse(..)`: a Kotlin call reaches a Java class's method, its result's type read from
    Java, the nearest class's static hiding its parent's; a Kotlin class inherits a Java one's methods."""
    kotlin = _read(tmp_path, {
        "j/Id.java": """\
            package j;

            public class Id {
                public static Id parse(String text) { return null; }
                public Id twin() { return this; }
                public static class Aci extends Id {
                    public static Aci parse(String text) { return null; }
                    public void only() {}
                }
            }
            """,
        "k/Use.kt": """\
            package k

            import j.Id

            class Mine : Id() {
                fun own() {
                    twin()
                }
            }

            fun use() {
                Id.parse("a").twin()
                Id.Aci.parse("a").only()
            }
            """,
    })
    java = "j_id_java_id_"
    assert _lines(kotlin, "k/Use.kt") == {
        (7, java + "twin"): "EXTRACTED", (12, java + "parse"): "EXTRACTED", (12, java + "twin"): "EXTRACTED",
        (13, java + "aci_parse"): "EXTRACTED", (13, java + "aci_only"): "EXTRACTED"}


def test_a_kotlin_file_that_does_not_parse_still_serves_the_others(tmp_path: Path):
    """ktor's `HttpServerCommonTestSuite` (`$$` strings, which the grammar does not read): the file has no node, but a
    class that extends its class reaches what that one inherits."""
    kotlin = _read(tmp_path, {
        "b/Base.kt": """\
            package b

            open class Base {
                fun runTest() {
                }
            }
            """,
        "b/Suite.kt": """\
            package b

            open class Suite : Base() {
                fun first() {
                    check($$"a $b") { }
                }
            }
            """,
        "b/Mine.kt": """\
            package b

            class Mine : Suite() {
                fun test() = runTest()
            }
            """,
    })
    assert not [n for n in kotlin["nodes"] if n["source_file"] == "b/Suite.kt"]
    assert _lines(kotlin, "b/Mine.kt") == {(4, "b_base_kt_base_runtest"): "EXTRACTED"}


def test_a_java_method_overrides_its_own_language_s_namesake(tmp_path: Path):
    """libsignal's `SessionStore`, a public Java interface and an internal Kotlin one (`Internal.kt`): Java's
    implementation overrides Java's, though the Kotlin declaration is a node too."""
    kotlin = _read(tmp_path, {
        "s/Store.java": """\
            package s;

            public interface Store {
                void save();
            }
            """,
        "s/Memory.java": """\
            package s;

            public class Memory implements Store {
                public void save() {}
            }
            """,
        "i/Internal.kt": """\
            package i

            internal interface Store {
                fun save()
            }
            """,
    })
    assert set(_links(kotlin, "overrides")) == {("s_memory_java_memory_save", "s_store_java_abstract_store_save")}


def test_a_negated_kotlin_call_is_the_call_s(tmp_path: Path):
    """`!x.f()`, which the grammar reads as `(!x).f()`: `f` is sent on `x`, and `!f(x)` is a call of `f`; ktor's
    `!call.resolvesToExplicitHeadRoute()` and okio's `!request(1)`."""
    kotlin = _read(tmp_path, {
        "n/Not.kt": """\
            package n

            class Call {
                val inner: Call = this
                fun open(): Boolean = true
            }

            fun Call.ready(): Boolean = true

            fun has(call: Call): Boolean = true

            fun use(call: Call) {
                if (!call.open()) return
                if (!call.inner.ready() && !has(call)) return
            }
            """,
    })
    not_ = "n_not_kt_"
    assert _lines(kotlin, "n/Not.kt") == {(13, not_ + "call_open"): "EXTRACTED", (14, not_ + "call_ready"): "EXTRACTED",
                                          (14, not_ + "has"): "EXTRACTED"}


def test_a_kotlin_lambda_s_type_may_be_a_type_parameter_s(tmp_path: Path):
    """ktor's `on(Send) { request -> applyRequestTimeout(request) }`: the hook's type gives the lambda's, its receiver
    too; a local extension function (`fun Call.retry()` in a body) has a node, so a link."""
    kotlin = _read(tmp_path, {
        "h/Hook.kt": """\
            package h

            class Request {
                fun url() {
                }
            }

            interface Hook<T>

            object Send : Hook<suspend Send.Sender.(Request) -> Unit> {
                class Sender {
                    fun proceed() {
                    }
                }
            }

            fun <H> on(hook: Hook<H>, handler: H) {
            }

            fun plugin() {
                fun Request.retry() {
                }
                on(Send) { request ->
                    request.url()
                    request.retry()
                    proceed()
                }
            }
            """,
    })
    hook = "h_hook_kt_"
    assert _lines(kotlin, "h/Hook.kt") == {key: "EXTRACTED" for key in (
        (23, hook + "on"), (24, hook + "request_url"), (25, hook + "request_retry"), (26, hook + "send_sender_proceed"))}


def test_a_kotlin_call_past_a_library_s_receiver_is_by_name(tmp_path: Path):
    """The members of a class outside the host are unread: a bare call it may take is no sure link to what lies farther
    (ktor's `call.respondHtml { head { } }`, kotlinx.html's, by `Route.head`); a scope the reader knows hides nothing."""
    kotlin = _read(tmp_path, {
        "p/Past.kt": """\
            package p

            import java.io.File
            import kotlinx.coroutines.test.runTest
            import org.junit.TestCase

            fun fail(message: String) {
            }

            class Holder {
                fun delete() {
                }

                fun use(file: File) {
                    file.apply { delete() }
                    delete()
                }
            }

            class My : TestCase() {
                fun test() {
                    fail("x")
                    Holder()
                }
            }

            fun later() = runTest { fail("y") }
            """,
    })
    past = "p_past_kt_"
    assert _lines(kotlin, "p/Past.kt") == {
        (15, past + "holder_delete"): "INFERRED", (16, past + "holder_delete"): "EXTRACTED",
        (22, past + "fail"): "INFERRED", (27, past + "fail"): "EXTRACTED"}


def test_a_kotlin_value_has_its_written_type(tmp_path: Path):
    """A declared result is the call's type, not its body's; overloads of one node each have their own; a cast ends where
    the variable is assigned; `val (a) = x` is `component1`'s; a `while` tests as an `if`; a data class's `copy` is one."""
    kotlin = _read(tmp_path, {
        "w/Kinds.kt": """\
            package w

            open class A {
                fun f() {
                }
            }

            class B {
                fun f() {
                }
            }

            class Circle : A()

            fun A.show() {
            }

            fun Circle.show(size: Int = 1) {
            }

            data class Point(val x: B)

            class Raw(val raw: A) {
                operator fun component1(): B = B()
            }
            """,
        "w/Use.kt": """\
            package w

            fun shape(): A = Circle()

            fun q(a: Any): A = A()
            fun q(b: B): B = B()

            fun use(x: Any, p: Point) {
                q(B()).f()
                q(1).f()
                val (r) = Raw(A())
                r.f()
                val (y) = p
                y.f()
                p.copy().x.f()
                while (x is A) {
                    x.f()
                }
                List(3) { B() }[0].f()
            }

            fun cast(x: Any) {
                var w: Any = x
                if (w is A) {
                    w.f()
                    w = B()
                    w.f()
                }
            }

            fun shown() {
                shape().show()
            }
            """,
    })
    kinds = "w_kinds_kt_"
    found = {line: target for (line, target) in _lines(kotlin, "w/Use.kt") if target.startswith(kinds)}
    assert found == {9: kinds + "b_f", 10: kinds + "a_f", 12: kinds + "b_f", 14: kinds + "b_f", 15: kinds + "b_f",
                     17: kinds + "a_f", 19: kinds + "b_f", 25: kinds + "a_f", 32: kinds + "a_show"}


def test_a_kotlin_expect_class_may_be_a_typealias(tmp_path: Path):
    """okio's `expect interface Closeable`, on the JVM an `actual typealias` of `java.io.Closeable`: what implements the
    one is the other's."""
    kotlin = _read(tmp_path, {
        "src/commonMain/kotlin/o/Common.kt": """\
            package o

            expect interface Closeable {
                fun close()
            }

            fun <T : Closeable> T.using(block: (T) -> Unit) {
            }
            """,
        "src/jvmMain/kotlin/o/Jvm.kt": """\
            package o

            actual typealias Closeable = java.io.Closeable

            class Cursor : java.io.Closeable {
                override fun close() {
                }
            }

            fun use() {
                Cursor().using { }
            }
            """,
    })
    assert _lines(kotlin, "src/jvmMain/kotlin/o/Jvm.kt")[
        11, "src_commonmain_kotlin_o_common_kt_t_using"] == "EXTRACTED"


def _reached(contribution: dict, rel: str, relation: str = "calls") -> dict[int, tuple[str, str]]:
    """A file's links by their line, one each: the target without its file's prefix, and the confidence."""
    return {int(e["source_location"][1:]): (e["target"].split("_kt_")[-1], e["confidence"])
            for e in contribution["links"] if e["relation"] == relation and e["source_file"] == rel}


def test_what_the_kotlin_reader_cannot_place_does_not_stop_it(tmp_path: Path):
    """`this` tested to be a type its class is not; an `expect class` beside a Java class of its path; `object : T` in the
    default package, whose path is its interface's: each stopped the family's reader, or lost what it inherits."""
    kotlin = _read(tmp_path, {
        "p/Tested.kt": """\
            package p

            interface Marker

            fun shown(x: String) {
            }

            class Foo {
                fun f() {
                    if (this is Marker) {
                        shown("x")
                    }
                }
            }
            """,
        "common/src/Lock.kt": """\
            package c

            expect class Lock {
                fun lock()
            }

            fun use(l: Lock) {
                l.lock()
            }
            """,
        "jvm/src/Lock.java": """\
            package c;

            public class Lock {
                public void lock() {
                }
            }
            """,
        "Default.kt": """\
            interface Listener {
                fun on()
                fun log() {
                }
            }

            fun use() {
                val l = object : Listener {
                    override fun on() {
                        log()
                    }
                }
                l.log()
            }
            """,
    })
    assert _reached(kotlin, "p/Tested.kt") == {11: ("shown", "EXTRACTED")}
    assert _reached(kotlin, "common/src/Lock.kt") == {8: ("abstract_lock_lock", "EXTRACTED")}
    assert _reached(kotlin, "Default.kt") == {10: ("listener_log", "EXTRACTED"), 13: ("listener_log", "EXTRACTED")}


def test_a_long_kotlin_chain_is_read_in_a_worker_process(tmp_path: Path):
    """A worker has Python's own recursion limit, 1000: a generated chain of 300 calls passed it, and no file was read."""
    (tmp_path / "Chain.kt").write_text("package p\n\nfun f(b: B) {\n    b" + ".add(1)" * 300 + "\n}\n", encoding="utf-8")
    limit = sys.getrecursionlimit()
    sys.setrecursionlimit(1000)
    try:
        assert [f.name for f in _read_file(tmp_path, "Chain.kt").functions] == ["f"]
    finally:
        sys.setrecursionlimit(limit)


def test_a_module_s_name_is_no_kotlin_platform(tmp_path: Path):
    """`json/src/main` and `web/src/main` are modules, not JS source sets: `js` was found in `json`. A platform's folder
    holds its sources itself (`js/src`), its name read by whole words."""
    platforms = {rel: Source(rel, File("", {}, [], {}, (), (), ())).declares for rel in (
        "json/src/main/kotlin/A.kt", "web/src/main/kotlin/A.kt", "scenarios/src/A.kt", "js/src/A.kt",
        "jvmAndPosix/src/A.kt", "src/wasmJsMain/kotlin/A.kt", "src/unixMain/kotlin/A.kt", "nonJvm/src/A.kt")}
    every = {"jvm", "js", "native"}
    assert list(platforms.values()) == [every, every, every, {"js"}, {"jvm", "native"}, {"js"}, {"native"}, {"js", "native"}]


def test_a_kotlin_value_s_type_from_where_it_is_declared(tmp_path: Path):
    """A primary constructor's plain parameter in a property's initialiser, not a secondary one's; a lambda's own
    parameters; a generic class tested without its arguments; the contracts of `require`, `check` and `assertIs`."""
    kotlin = _read(tmp_path, {
        "p/Kinds.kt": """\
            package p

            class Item {
                fun go() {
                }
            }

            class Other {
                fun load() {
                }

                fun go() {
                }
            }

            class Repo {
                fun load(): Item {
                    return Item()
                }
            }

            sealed class Result<T>

            class Success<T>(val value: T) : Result<T>()

            fun block() {
            }

            fun log(m: String) {
            }

            fun register(h: (Item) -> Unit) {
            }
            """,
        "p/Use.kt": """\
            package p

            import kotlin.test.assertIs

            class A(repo: Repo, block: () -> Unit) {
                val items = repo.load()
                val z = block()

                fun use() {
                    items.go()
                }
            }

            class Second {
                val z = block()

                constructor(block: () -> Unit)
            }

            fun lambdas() {
                val handler = { i: Item -> i.go() }
                register(handler)
                val log = { m: String -> m }
                log("x")
            }

            fun tested(r: Result<Item>, x: Any, y: Any, z: Any) {
                when (r) {
                    is Success -> r.value.go()
                }
                require(x is Item)
                x.go()
                check(y is Item) { "no" }
                y.go()
                assertIs<Item>(z)
                z.go()
            }
            """,
    })
    go = ("item_go", "EXTRACTED")
    assert _reached(kotlin, "p/Use.kt") == {
        6: ("repo_load", "EXTRACTED"), 10: go, 15: ("block", "EXTRACTED"), 21: go, 22: ("register", "EXTRACTED"),
        29: go, 32: go, 34: go, 36: go}


def test_kotlin_arithmetic_has_the_type_of_kotlin_s(tmp_path: Path):
    """`c - '0'` is an `Int`, `2 * duration` no `Int`; `5u` may be a `ULong`; a host's class is no `String`."""
    kotlin = _read(tmp_path, {
        "p/Sums.kt": """\
            package p

            import kotlin.time.Duration

            open class Loose : lib.Unknown()

            fun digit(n: Int) {
            }

            fun digit(s: String) {
            }

            fun wide(n: Long) {
            }

            fun wide(n: Int, m: Int = 0) {
            }

            fun pause(d: Duration) {
            }

            fun seek(at: ULong) {
            }

            fun named(l: Loose) {
            }

            fun named(s: String) {
            }

            fun use(c: Char, timeout: Duration, n: Int, l: Loose) {
                digit(c - '0')
                pause(2 * timeout)
                seek(5u)
                named(l)
                digit("a" + n)
            }
            """,
    })
    named = _named(kotlin, "p/Sums.kt")
    assert {n for (_, n), v in named.items() if v == "ours"} == {"digit", "pause", "seek", "named"}
    found = {int(e["source_location"][1:]): e["target"] for e in kotlin["links"] if e["relation"] == "calls"}
    assert set(found) == {32, 33, 34, 35, 36}


def test_a_kotlin_call_picks_among_the_inherited_overloads(tmp_path: Path):
    """The most specific of all a type's methods, its supertypes' too, and an override called with a default its base
    alone writes; an `actual` takes its `expect`'s defaults, not any missing argument (okio's `Sink.write`)."""
    kotlin = _read(tmp_path, {
        "p/Kinds.kt": """\
            package p

            open class Base {
                fun f(x: String) {
                }

                open fun g(x: Int = 0) {
                }

                open fun h() {
                }
            }

            class Derived : Base() {
                fun f(x: Any) {
                }

                override fun g(x: Int) {
                }

                fun h(x: Int) {
                }
            }

            fun use(d: Derived) {
                d.f("x")
                d.f(1)
                d.g()
                d.h()
            }
            """,
        "src/commonMain/kotlin/s/Sink.kt": """\
            package s

            expect class Sink {
                fun write(data: String, at: Int = 0)
                fun write(data: Sink, count: Long)
            }
            """,
        "src/jvmMain/kotlin/s/Sink.kt": """\
            package s

            actual class Sink {
                actual fun write(data: String, at: Int) {
                }

                actual fun write(data: Sink, count: Long) {
                }

                fun use() {
                    write("x")
                    write(lib.unknown())
                }
            }
            """,
    })
    assert _reached(kotlin, "p/Kinds.kt") == {
        26: ("base_f", "EXTRACTED"), 27: ("derived_f", "EXTRACTED"), 28: ("derived_g", "EXTRACTED"),
        29: ("base_h", "EXTRACTED")}
    write = _reached(kotlin, "src/jvmMain/kotlin/s/Sink.kt")
    assert write[11] == write[12] and write[12][1] == "EXTRACTED"


def test_a_kotlin_value_called_hides_a_function_of_its_name(tmp_path: Path):
    """`module: App.() -> Unit` called `app.module()` is the parameter, not the extension; a property of unknown type, or
    what lies past a library's lambda, leaves a guess (INFERRED), a labelled `this` does not."""
    kotlin = _read(tmp_path, {
        "p/Use.kt": """\
            package p

            import lib.builder
            import lib.loader

            class App

            fun App.module() {
            }

            fun start(module: App.() -> Unit) {
                App().module()
            }

            fun load() {
            }

            class Store {
                fun only() {
                }
            }

            class A(val store: Store) {
                private val load = loader()

                fun close() {
                }

                fun use() {
                    load()
                    builder {
                        this.close()
                        store.only()
                        this@A.close()
                    }
                    LATE.only()
                }

                companion object {
                    val LATE = lib.open()
                }
            }

            class Route {
                fun handle() {
                }
            }

            class Other {
                fun handle() {
                }
            }

            fun route(b: Route.() -> Unit) {
            }

            fun labelled() {
                route {
                    this@route.handle()
                }
            }
            """,
    })
    found = _reached(kotlin, "p/Use.kt")
    assert 12 not in found
    assert {line: found[line] for line in (30, 32, 33, 34, 36, 59)} == {
        30: ("load", "INFERRED"), 32: ("a_close", "INFERRED"), 33: ("store_only", "INFERRED"),
        34: ("a_close", "EXTRACTED"), 36: ("store_only", "INFERRED"), 59: ("route_handle", "EXTRACTED")}


def test_a_kotlin_typealias_imported_by_its_name_is_its_class(tmp_path: Path):
    kotlin = _read(tmp_path, {
        "k/Engine.kt": """\
            package k

            class Engine {
                companion object {
                    fun create() {
                    }
                }
            }

            typealias Motor = Engine
            """,
        "m/Use.kt": """\
            package m

            import k.Motor

            fun use() {
                Motor()
                Motor.create()
            }
            """,
    })
    assert _reached(kotlin, "m/Use.kt", "references") == {6: ("engine", "EXTRACTED")}
    assert _reached(kotlin, "m/Use.kt") == {7: ("engine_create", "EXTRACTED")}


def test_a_kotlin_declaration_s_node_and_what_overrides_it(tmp_path: Path):
    """A parameter named `external` is no modifier, an annotation's text neither; `(() -> Unit)` and `T & Any` end a
    declaration; of a Java and a Kotlin `Store`, a class overrides the one it imports."""
    kotlin = _read(tmp_path, {
        "p/Loader.kt": """\
            package p

            interface Loader {
                fun load(external: Boolean): Int
                @Deprecated("external use") fun old(): Int
                fun handler(): (() -> Unit)
                fun <T> strict(x: T): T & Any
            }

            object Native {
                @JvmStatic
                private external fun hash(): Long
            }
            """,
        "s/Store.java": """\
            package s;

            public interface Store {
                void save();
            }
            """,
        "i/Store.kt": """\
            package i

            internal interface Store {
                fun save()
            }
            """,
        "m/Memory.kt": """\
            package m

            import s.Store

            class Memory : Store {
                override fun save() {
                }
            }
            """,
    })
    names = {n["name"] for n in kotlin["nodes"] if n["kind"] == "abstract"}
    assert names == {"Loader.load", "Loader.old", "Loader.handler", "Loader.strict", "Store.save"}
    assert not [n for n in kotlin["nodes"] if "hash" in n["name"]]
    assert [t for _, t in _links(kotlin, "overrides")] == ["s_store_java_abstract_store_save"]


def test_a_declaration_under_two_annotations_is_read(tmp_path: Path):
    """T-0196: the grammar (1.1.0) reads some declarations under two annotations or more as an expression, without an
    error: ktor's `WebRtc.kt` (an `annotation class` first), `OidcConfig.kt`, moshi's `KotlinExtensionsTest.kt`. Their
    definitions and calls are there, at their lines, in both readers' parses."""
    kotlin = _read(tmp_path, {
        "a/Rtc.kt": """\
            package a

            @RequiresOptIn(message = "x")
            @MustBeDocumented
            public annotation class Marker

            /** The object. */
            public object Rtc {
                fun connect() {}
            }

            @Suppress("unused")
            @Marker
            public fun Rtc.start() {
                connect()
            }

            @Marker
            @Deprecated("x")
            public class Config {
                internal var size: Int = 1
                fun check() {
                    Rtc.start()
                }
            }
            """,
        "b/Two.kt": """\
            package b

            @Marker @Retention(RUNTIME)
            annotation class One

            @Marker @Retention(RUNTIME)
            annotation class Two

            @One
            @Two
            class Both {
                fun f() {}
            }
            """})
    lines = {n["name"]: n["source_location"] for n in kotlin["nodes"] if n["kind"] != "file"}
    assert {n: lines.get(n) for n in ("Marker", "Rtc", "Rtc.connect", "Rtc.start", "Config", "Config.check", "One", "Two",
                                      "Both", "Both.f")} \
        == {"Marker": "L5", "Rtc": "L8", "Rtc.connect": "L9", "Rtc.start": "L14", "Config": "L20", "Config.check": "L22",
            "One": "L4", "Two": "L7", "Both": "L11", "Both.f": "L12"}
    assert _named(kotlin, "a/Rtc.kt") == {(15, "connect"): "ours", (23, "start"): "ours"}

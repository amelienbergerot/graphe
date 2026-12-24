"""The Kotlin reader (T-0141): its scopes, its receivers' types and its extension functions, over the JVM family's
nodes."""
from __future__ import annotations

from pathlib import Path

from test_generic import Project

from graphe import generic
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

"""The Rust reader (T-0131): its crates, modules, `use`s and receivers' types, over the generic reader's nodes."""
from __future__ import annotations

import re
from pathlib import Path

import pytest
from test_generic import Project

from graphe.readers import READERS
from graphe.rust_macro import expand

CARGO = '[package]\nname = "{name}"\n\n[dependencies]\n{dependencies}'


def _calls(contribution: dict) -> dict[tuple[str, str], str]:
    return {(e["source"], e["target"]): e["confidence"] for e in contribution["links"] if e["relation"] == "calls"}


def _verdicts(contribution: dict) -> dict[str, str]:
    return {f"{s['file']}:{s['line']}": s["verdict"] for s in contribution["sites"]}


def test_a_rust_path_goes_through_its_modules_and_uses(tmp_path: Path):
    """libsignal (T-0080's price): `kem::KeyPair::generate` reaches the `KeyPair` of the module `kem` names, of six;
    std's `Duration::from_millis` beside the host's own `struct Duration` is `external`; a `pub use` and a glob are
    followed, a crate of the workspace too; `Box::pin` is the prelude's, `external`, a host `fn pin` notwithstanding."""
    project = Project(tmp_path, {
        "Cargo.toml": CARGO.format(name="core-x", dependencies='uuid = "1"\n'),
        "src/lib.rs": """\
            pub mod kem;
            pub mod ecc;
            mod time;
            mod user;
            pub use ecc::Key;
            """,
        "src/kem/mod.rs": """\
            mod inner;
            pub use inner::KeyPair;
            """,
        "src/kem/inner.rs": """\
            pub struct KeyPair;
            impl KeyPair {
                pub fn generate() -> Self { KeyPair }
            }
            """,
        "src/ecc.rs": """\
            pub struct KeyPair;
            impl KeyPair {
                pub fn generate() -> Self { KeyPair }
            }
            pub struct Key;
            impl Key {
                pub fn derive() {}
            }
            """,
        "src/time.rs": """\
            pub struct Duration;
            impl Duration {
                pub fn from_millis(n: u64) -> Self { Duration }
            }
            """,
        "src/user.rs": """\
            use std::time::Duration;
            use crate::kem;
            use super::*;

            fn pin() {}

            fn go() {
                kem::KeyPair::generate();
                crate::ecc::KeyPair::generate();
                Duration::from_millis(5);
                Key::derive();
                Box::pin(3);
                uuid::Uuid::new_v4();
            }
            """,
        "app/Cargo.toml": CARGO.format(name="app", dependencies='core-x = { path = ".." }\n'),
        "app/src/main.rs": """\
            use core_x::kem::KeyPair;
            fn main() { KeyPair::generate(); core_x::Key::derive(); }
            """,
    })
    rust = READERS["rust"](project)
    calls = _calls(rust)
    assert calls[("src_user_rs_go", "src_kem_inner_rs_keypair_generate")] == "EXTRACTED"
    assert calls[("src_user_rs_go", "src_ecc_rs_keypair_generate")] == "EXTRACTED"
    assert calls[("src_user_rs_go", "src_ecc_rs_key_derive")] == "EXTRACTED"
    assert calls[("app_src_main_rs_main", "src_kem_inner_rs_keypair_generate")] == "EXTRACTED"
    assert calls[("app_src_main_rs_main", "src_ecc_rs_key_derive")] == "EXTRACTED"
    assert not any(t in ("src_time_rs_duration_from_millis", "src_user_rs_pin") for _, t in calls)
    verdicts = _verdicts(rust)
    assert verdicts["src/user.rs:10"] == verdicts["src/user.rs:12"] == verdicts["src/user.rs:13"] == "external"


def test_a_rust_send_goes_by_its_receivers_type(tmp_path: Path):
    """tokio (T-0168's benchmark): `self.f()` is its `impl`'s, `Self::f()` too (an `impl Default` of a type); a
    parameter's, a local's, a field's type, a constructor's and a method's declared return type through `?`,
    `.unwrap()` and `.await`, a tuple's element; a trait's default for a type that implements it; a send no method of
    the host bears is `external` (mockall's `.once()` beside a `fn once`), and one on a primitive too."""
    project = Project(tmp_path, {
        "Cargo.toml": CARGO.format(name="rt", dependencies=""),
        "src/lib.rs": """\
            pub mod runtime;
            pub mod stream;
            pub fn once() {}
            """,
        "src/runtime.rs": """\
            use std::io;
            use std::sync::Arc;

            pub struct Registration;
            impl Registration {
                pub fn try_io(&self) {}
            }
            pub struct Evented { io: Registration }
            impl Evented {
                pub fn registration(&self) -> &Registration { &self.io }
                pub fn shutdown(&mut self) {}
            }
            impl Drop for Evented {
                fn drop(&mut self) { self.shutdown(); self.registration().try_io(); }
            }
            pub struct Cell;
            impl Cell { fn new() -> Cell { Cell } }
            impl Default for Cell { fn default() -> Self { Self::new() } }

            pub struct Runtime;
            impl Runtime {
                pub fn new() -> io::Result<Runtime> { Ok(Runtime) }
                pub fn block_on(&self) {}
                pub async fn handle(&self) -> Arc<Evented> { todo!() }
            }
            pub struct Sender;
            impl Sender { pub fn send(self) {} }
            pub struct Receiver;
            impl Receiver { pub fn blocking_recv(self) {} }
            pub fn channel() -> (Sender, Receiver) { (Sender, Receiver) }

            pub trait Ext { fn take(&self) {} }
            impl Ext for Runtime {}

            async fn t(e: &Evented, n: usize) -> io::Result<()> {
                let rt = Runtime::new()?;
                rt.block_on();
                let other = Runtime::new().unwrap();
                other.take();
                rt.handle().await.registration().try_io();
                e.registration().try_io();
                let (tx, rx) = channel();
                tx.send();
                rx.blocking_recv();
                n.checked_add(1);
                e.expect_read().once();
                Ok(())
            }
            """,
    })
    rust = READERS["rust"](project)
    calls = _calls(rust)
    f = "src_runtime_rs_"
    assert {t for s, t in calls if s == f + "evented_drop"} == {f + "evented_shutdown", f + "evented_registration",
                                                                f + "registration_try_io"}
    assert calls[(f + "cell_default", f + "cell_new")] == "EXTRACTED"
    assert {t for s, t in calls if s == f + "t"} == {
        f + "runtime_new", f + "runtime_block_on", f + "ext_take", f + "runtime_handle", f + "evented_registration",
        f + "registration_try_io", f + "channel", f + "sender_send", f + "receiver_blocking_recv"}
    assert all(c == "EXTRACTED" for (s, _), c in calls.items() if s == f + "t")
    verdicts = {s["text"]: s["verdict"] for s in rust["sites"] if s["file"] == "src/runtime.rs"}
    assert verdicts["n.checked_add"] == verdicts["e.expect_read().once"] == "external"


def test_a_rust_macros_items_are_read_at_their_place(tmp_path: Path):
    """tokio's `cfg_rt! { .. }`: a `pub use` and a method in a macro's braces at an item's place are its module's and
    its `impl`'s, and the calls in a function's macro (`assert_eq!`) see its locals."""
    project = Project(tmp_path, {
        "Cargo.toml": CARGO.format(name="rt", dependencies=""),
        "src/lib.rs": """\
            mod task;
            cfg_rt! {
                pub use task::spawn;
            }
            pub struct Handle;
            impl Handle {
                cfg_rt! {
                    pub fn enter(&self) -> Handle { Handle }
                }
                pub fn id(&self) -> u8 { 0 }
            }
            fn t(h: Handle) {
                crate::spawn();
                assert_eq!(h.id(), 0);
            }
            """,
        "src/task.rs": "pub fn spawn() {}\n",
    })
    rust = READERS["rust"](project)
    calls = _calls(rust)
    assert calls[("src_lib_rs_t", "src_task_rs_spawn")] == "EXTRACTED"
    assert calls[("src_lib_rs_t", "src_lib_rs_handle_id")] == "EXTRACTED"


def test_a_rust_trait_s_blanket_impl_and_a_test_crate_s_modules(tmp_path: Path):
    """tokio: `file.read()` reaches `AsyncReadExt::read` through `impl<R: AsyncRead + ?Sized> AsyncReadExt for R`,
    as `File` implements `AsyncRead` (a `where` bound and a std trait's too); `Arc::new(x)` and `Option::take()` keep
    their value's type; a turbofish call `channel::<u8>()` is one; a test file's sibling is no module of it unless it
    declares it (`mod support;`), and a glob `use tokio_test::*` brings that crate's `pub mod task`."""
    project = Project(tmp_path, {
        "Cargo.toml": CARGO.format(name="rt", dependencies='futures-core = "0.3"\n'),
        "src/lib.rs": """\
            pub mod io;
            pub mod stream;
            pub fn channel<T>() -> io::File { io::File }
            """,
        "src/io.rs": """\
            pub trait AsyncRead {}
            pub trait AsyncReadExt { fn read(&mut self) {} }
            impl<R: AsyncRead + ?Sized> AsyncReadExt for R {}
            pub struct File;
            impl AsyncRead for File {}
            pub struct Pipe;
            """,
        "src/stream.rs": """\
            pub use futures_core::Stream;
            pub trait StreamExt { fn skip(self) {} }
            impl<St> StreamExt for St where St: Stream {}
            pub struct Iter;
            impl Stream for Iter {}
            pub struct Other;
            fn t(i: Iter) { i.skip(); }
            fn u(o: Other) { o.skip(); }
            """,
        "tests/fs.rs": """\
            use std::sync::Arc;
            use rt::io::{File, Pipe};
            use tokio_test::*;
            mod support;

            fn t(mut f: File, p: Pipe, mut slot: Option<File>) {
                f.read();
                p.read();
                Arc::new(rt::channel::<u8>()).read();
                slot.take().unwrap().read();
                task::spawn();
                support::help();
                other::nothing();
            }
            """,
        "tests/support.rs": "pub fn help() {}\n",
        "tests/other.rs": "pub fn nothing() {}\n",
        "tokio-test/Cargo.toml": CARGO.format(name="tokio-test", dependencies=""),
        "tokio-test/src/lib.rs": "pub mod task;\n",
        "tokio-test/src/task.rs": "pub fn spawn() {}\n",
    })
    rust = READERS["rust"](project)
    calls = _calls(rust)
    read = "src_io_rs_asyncreadext_read"
    # `other::nothing()`: `other` is no module of `fs.rs`, so its name decides, as before
    assert {t for (s, t), c in calls.items() if s == "tests_fs_rs_t" and c == "EXTRACTED"} == {
        read, "src_lib_rs_channel", "tokio_test_src_task_rs_spawn", "tests_support_rs_help"}
    assert calls[("src_stream_rs_t", "src_stream_rs_streamext_skip")] == "EXTRACTED"
    assert calls.get(("src_stream_rs_u", "src_stream_rs_streamext_skip")) != "EXTRACTED"
    verdicts = {(s["file"], s["line"]): s["verdict"] for s in rust["sites"]}
    assert verdicts["tests/fs.rs", 8] != "ours" and verdicts["tests/fs.rs", 13] != "ours"


def test_a_rust_dependency_on_the_host_and_its_trait_for_a_std_type(tmp_path: Path):
    """libsignal: `libsignal_protocol_current`, a renamed path dependency (`{ path = "..", package = .. }`), is the
    host's crate, as one a workspace's `[workspace.dependencies]` names; a send on a `Result` of a method a host trait
    implements for `Result` (`.check_exceptions()`) is left to the name, never `external`."""
    project = Project(tmp_path, {
        "Cargo.toml": '[workspace]\nmembers = ["protocol", "testing"]\n\n'
                      '[workspace.dependencies]\nshared = { path = "shared", package = "shared-lib" }\n\n'
                      '[patch.crates-io]\npatched = { path = "patched" }\n',
        "patched/Cargo.toml": CARGO.format(name="patched", dependencies=""),
        "patched/src/lib.rs": "pub fn help() {}\n",
        "protocol/Cargo.toml": CARGO.format(name="libsignal-protocol", dependencies=""),
        "protocol/src/lib.rs": """\
            pub struct PreKeyBundle;
            impl PreKeyBundle { pub fn new() -> Self { PreKeyBundle } }
            pub trait Check { fn check_exceptions(self); }
            impl<T> Check for Result<T, ()> { fn check_exceptions(self) {} }
            fn t(r: Result<u8, ()>) { r.check_exceptions(); r.is_ok(); }
            fn local() { trait A { fn f(self); fn g(self); } impl A for () { fn f(self) { self.g() } fn g(self) {} } }
            """,
        "shared/Cargo.toml": CARGO.format(name="shared-lib", dependencies=""),
        "shared/src/lib.rs": "pub fn help() {}\n",
        "testing/Cargo.toml": CARGO.format(
            name="testing", dependencies='current = { path = "../protocol", package = "libsignal-protocol" }\n'
                                         'shared = { workspace = true }\nshared_lib = "1"\npatched = "1"\n'),
        "testing/src/lib.rs": """\
            pub use current::PreKeyBundle;
            fn t() { PreKeyBundle::new(); shared::help(); shared_lib::help(); patched::help(); one(); two(); }
            pub fn one() {} pub fn two() {}
            fn outer() { fn inner() {} inner(); }
            """,
    })
    rust = READERS["rust"](project)
    calls = _calls(rust)
    assert calls[("testing_src_lib_rs_t", "protocol_src_lib_rs_prekeybundle_new")] == "EXTRACTED"
    assert calls[("testing_src_lib_rs_t", "shared_src_lib_rs_help")] == "EXTRACTED"
    # two functions on one line each their own; `shared_lib = "1"` is the registry's, not the host's `shared-lib`
    assert calls[("testing_src_lib_rs_t", "testing_src_lib_rs_two")] == "EXTRACTED"
    assert calls[("testing_src_lib_rs_t", "patched_src_lib_rs_help")] == "EXTRACTED"  # `[patch]`ed to the host
    assert calls[("testing_src_lib_rs_t", "testing_src_lib_rs_one")] == "EXTRACTED"
    assert {s["verdict"] for s in rust["sites"] if s["text"] == "inner"} == {"ours"}  # a nested fn
    assert {s["verdict"] for s in rust["sites"] if s["text"] == "shared_lib::help"} == {"external"}
    verdicts = {s["text"]: s["verdict"] for s in rust["sites"] if s["file"] == "protocol/src/lib.rs"}
    assert verdicts["r.check_exceptions"] != "external" and verdicts["r.is_ok"] == "external"
    assert verdicts["self.g"] != "external"  # tokio's `impl A for ()`, its trait local to a function


def test_a_rust_function_s_body_scopes_its_items_and_bindings(tmp_path: Path):
    """What a function's body declares or rebinds is never the module's namesake: a struct pattern's shorthand
    (`State { conn }`), a struct or `impl` declared in it, a block's glob `use` for the values typed after it, an
    alias of `Arc<T>` (`Shared::new` is `Arc`'s), a nested `fn` that calls its block's item, a macro's `fn` called
    after the macro."""
    project = Project(tmp_path, {
        "Cargo.toml": CARGO.format(name="app", dependencies=""),
        "src/lib.rs": """\
            mod v2;
            use std::sync::Arc;
            use crate::v2::{helper, g};
            pub struct Conn;
            impl Conn { pub fn new() -> Conn { Conn } pub fn send(&self) {} }
            pub struct Other;
            impl Other { pub fn send(&self) {} }
            pub struct State { pub conn: Other }
            pub struct Client;
            impl Client { pub fn new() -> Client { Client } pub fn go(&self) {} }
            pub type Shared = Arc<Conn>;
            fn pattern(conn: Conn, s: State) { if let State { conn } = s { conn.send(); } }
            fn local() { struct Conn; impl Conn { fn new() -> Conn { Conn } fn send(&self) {} } let c = Conn::new(); c.send(); }
            fn glob() { use crate::v2::*; let c = Client::new(); c.go(); }
            fn shared() { Shared::new(Conn); }
            fn nested() { fn helper() {} fn inner() { helper(); } inner(); }
            fn macro_fn() { cfg_x! { fn g() {} } g(); }
            """,
        "src/v2.rs": "pub struct Client;\nimpl Client { pub fn new() -> Client { Client } pub fn go(&self) {} }\n"
                     "pub fn helper() {}\npub fn g() {}\n",
    })
    rust = READERS["rust"](project)
    sure = {pair for pair, confidence in _calls(rust).items() if confidence == "EXTRACTED"}
    wrong = {
        ("src_lib_rs_pattern", "src_lib_rs_conn_send"),
        ("src_lib_rs_local", "src_lib_rs_conn_new"),
        ("src_lib_rs_local", "src_lib_rs_conn_send"),
        ("src_lib_rs_glob", "src_lib_rs_client_go"),
        ("src_lib_rs_shared", "src_lib_rs_conn_new"),
        ("src_lib_rs_inner", "src_v2_rs_helper"),
        ("src_lib_rs_macro_fn", "src_v2_rs_g"),
    }
    assert not sure & wrong, sure & wrong
    methods = {n["id"] for n in rust["nodes"]}
    assert "src_lib_rs_conn_new" in methods  # the module's `Conn::new` is still a node, only not reached


def test_a_rust_impl_for_another_crates_type_joins_no_host_type(tmp_path: Path):
    """T-0184, libsignal's 12: `impl Tr for uuid::Uuid`, or `use uuid::Uuid;` then `impl Tr for Uuid`, extends the
    `uuid` crate's type, not the host's `struct Uuid`: its file's class, as std's. The host's own `Uuid` by its `use`,
    and one the reader cannot place (no `use`), still join it. A class is keyed by the name written, as the generic
    reader's: `impl Tr for Raw` after a block's `use crate::ffi::Uuid as Raw;` is no `Uuid`, and keeps `Raw` joined."""
    project = Project(tmp_path, {
        "Cargo.toml": CARGO.format(name="bridge", dependencies='uuid = "1"\n'),
        "src/lib.rs": "mod ffi;\nmod a;\nmod b;\nmod c;\nmod d;\nmod e;\n",
        "src/ffi.rs": "pub struct Uuid { bytes: [u8; 16] }\npub struct Raw;\n",
        "src/e.rs": "fn f() { use crate::ffi::Uuid as Raw; impl Tr for Raw { fn inner() {} } }\n"
                    "impl Tr for uuid::Raw {}\n",
        "src/a.rs": "impl Tr for uuid::Uuid { fn convert_from() {} }\n",
        "src/b.rs": "use uuid::Uuid;\nimpl From<u8> for Uuid { fn from() {} }\n",
        "src/c.rs": "use crate::ffi::Uuid;\nimpl Uuid { fn own() {} }\n",
        "src/d.rs": "impl Tr for Uuid { fn unplaced() {} }\n",
    })
    rust = READERS["rust"](project)
    classes = {n["id"] for n in rust["nodes"] if n["kind"] == "class"}
    assert classes == {"src_ffi_rs_uuid", "src_ffi_rs_raw", "src_a_rs_uuid", "src_b_rs_uuid"}
    contains = {(e["source"], e["target"]) for e in rust["links"] if e["relation"] == "contains"}
    assert {s for s, t in contains if t.endswith("_from")} == {"src_a_rs_uuid", "src_b_rs_uuid"}
    assert ("src_ffi_rs_uuid", "src_c_rs_uuid_own") in contains and ("src_ffi_rs_uuid", "src_d_rs_uuid_unplaced") in contains
    assert ("src_ffi_rs_raw", "src_e_rs_raw_inner") in contains


def test_a_rust_bare_call_goes_to_a_function_never_a_method_nor_a_closure_s_namesake(tmp_path: Path):
    """T-0199: tokio's `mio_add`, a `fn` in a method, is a function of its own, `mio_add`, reached from its file only;
    std's `catch_unwind(..)`, a glob's, is not the method `AtomicWaker.catch_unwind`; a parameter or a closure called is
    not the host's one function of its name; a `cfg!`'s `any(..)` is no call. A send still reaches an `impl dyn T`'s."""
    contribution = READERS["rust"](Project(tmp_path, {
        "Cargo.toml": CARGO.format(name="t", dependencies=""),
        "src/lib.rs": """\
            mod other;
            pub struct Interest;
            impl Interest {
                pub fn add(&self) -> u8 {
                    if true {
                        fn mio_add() -> u8 { helper() }
                        return mio_add();
                    }
                    0
                }
                pub fn catch_unwind(&self) {}
            }
            fn helper() -> u8 { 0 }
            pub trait Tr {}
            impl dyn Tr { pub fn downcast(&self) {} }
            """,
        "src/other.rs": """\
            use std::panic::*;
            fn a() { catch_unwind(1); }
            fn b<T>(x: T) { x.downcast(); }
            fn c() { mio_add(); }
            fn d(helper: fn()) { let x = helper(); x.downcast(); }
            fn e() { let helper = || 1; assert_eq!(helper(), 1); }
            fn f() -> bool { cfg!(any(unix, test)) }
            fn any() {}
            fn g() { match 1 { any => 0, n if any(n) => 1 } }
            fn h() { for any in any() { any(); } }
            fn i() { if let Some(any) = any() { any(); } }
            """}))
    nodes = {n["id"]: (n["kind"], n["name"]) for n in contribution["nodes"]}
    assert nodes["src_lib_rs_mio_add"] == ("function", "mio_add")
    assert "src_lib_rs_interest_mio_add" not in nodes
    assert set(_calls(contribution)) == {
        ("src_lib_rs_interest_add", "src_lib_rs_mio_add"), ("src_lib_rs_mio_add", "src_lib_rs_helper"),
        ("src_other_rs_b", "src_lib_rs_downcast"), ("src_other_rs_d", "src_lib_rs_downcast"),
        *((f"src_other_rs_{f}", "src_other_rs_any") for f in "ghi")}
    verdicts = _verdicts(contribution)
    assert {line for line, v in verdicts.items() if v == "external"} == {f"src/other.rs:{n}" for n in (2, 4, 6)}


@pytest.mark.parametrize("child", ["a_child", "z_child"])
def test_a_rust_name_behind_a_cycle_of_globs_is_found_from_either_module(tmp_path: Path, child: str):
    """T-0200: libsignal's `ffi/convert.rs`, `use super::*;`, its module `pub use convert::*;`: a name the parent, the
    child or a sibling declares, one of a crate, `uuid`, are found from both, the child read first (`a_child`) or its
    parent; the `impl` for `uuid::Uuid` is not the `struct Uuid`'s."""
    parent = "\n".join([f"mod {child};", f"pub use {child}::*;", "mod sibling;", "pub use sibling::*;",
                        "mod same;", "pub use same::same;", "mod far;", "pub use crate::ffi::far::far;",
                        "pub use neon::prelude::*;", "pub fn of_parent() {}", "pub struct Uuid;", "impl Uuid { fn own(&self) {} }",
                        "fn p() { of_parent(); of_child(); of_sibling(); same(); far(); uuid::now(); }"])
    contribution = READERS["rust"](Project(tmp_path, {
        "Cargo.toml": CARGO.format(name="t", dependencies='uuid = "1"\nneon = "1"\n'),
        "src/lib.rs": "mod ffi;\n",
        "src/other.rs": "fn of_parent() {}\nfn of_child() {}\nfn of_sibling() {}\n"
                        "fn same() {}\nfn far() {}\nfn now() {}\n",
        "src/ffi/mod.rs": parent + "\n",
        "src/ffi/sibling.rs": "pub fn of_sibling() {}\n",
        "src/ffi/same.rs": "pub fn same() {}\n",
        "src/ffi/far.rs": "pub fn far() {}\n",
        f"src/ffi/{child}.rs": """\
            use super::*;
            use super::of_sibling;
            use uuid::Uuid;
            pub fn of_child() {}
            impl From<u8> for Uuid { fn from(n: u8) -> Self { todo!() } }
            fn c() { of_parent(); of_child(); of_sibling(); same(); far(); uuid::now(); }
            """}))
    ours = {"src_ffi_mod_rs_of_parent", f"src_ffi_{child}_rs_of_child", "src_ffi_sibling_rs_of_sibling",
            "src_ffi_same_rs_same", "src_ffi_far_rs_far"}
    calls = _calls(contribution)
    for caller in ("src_ffi_mod_rs_p", f"src_ffi_{child}_rs_c"):
        assert {t: v for (s, t), v in calls.items() if s == caller} == dict.fromkeys(ours, "EXTRACTED")
    assert {s["verdict"] for s in contribution["sites"] if s["name"] == "now"} == {"external"}
    assert f"src_ffi_{child}_rs_uuid" in {n["id"] for n in contribution["nodes"]}


def test_a_rust_path_on_an_outside_type_goes_to_the_host_s_trait_for_that_very_type(tmp_path: Path):
    """T-0203: bevy's `Affine3::from_transpose()`, glam's type and `Affine3Ext`'s method. The host's own `Mutex`, another
    crate's, one of an unknown path, a trait out of scope, one outside the host (`From`), two `impl`s in two files, and a
    method the type has itself (a common name, or one the `impl` calls) give nothing, the host's namesake neither."""
    contribution = READERS["rust"](Project(tmp_path, {
        "Cargo.toml": '[workspace]\nmembers = ["math", "app"]\n',
        "math/Cargo.toml": CARGO.format(name="math", dependencies='glam = "1"\n'),
        "math/src/lib.rs": """\
            mod affine3;
            pub use affine3::*;
            pub use glam::prelude::*;
            """,
        "math/src/affine3.rs": """\
            use glam::Affine3;
            pub trait Affine3Ext { fn from_transpose() -> Self; fn defaulted() {} fn reserve(n: u8); fn new() -> Self;
                fn polled(); }
            impl Affine3Ext for Affine3 {
                fn from_transpose() -> Self { todo!() }
                fn polled() { Self::polled() } fn reserve(n: u8) { Affine3::reserve(n) }
                fn new() -> Self { todo!() }
            }
            pub trait Other { fn from_transpose() -> Self; }
            impl Other for Affine3 { fn from_transpose() -> Self { todo!() } }
            pub struct Local;
            impl From<Local> for Affine3 { fn from(l: Local) -> Self { todo!() } }
            impl TryFrom<Local> for Affine3 { fn converted(l: Local) -> Self { todo!() } }
            """,
        "app/Cargo.toml": CARGO.format(name="app", dependencies='math = { path = "../math" }\nparking_lot = "1"\ntokio = "1"\n'),
        "app/src/lib.rs": """\
            mod of_std;
            mod of_u16;
            mod own;
            mod unseen;
            use math::{Affine3, Affine3Ext as _};
            use own::Lock;
            fn right() { Affine3::from_transpose(); }
            fn default() { Affine3::defaulted(); }
            fn primitive() { u8::locked(); }
            fn prelude() { Vec::<u8>::locked(); }
            fn std_s() { std::sync::Mutex::new(1); }
            fn own_s() { own::Mutex::new(1); }
            fn of_std() { std::sync::Mutex::locked(); }
            fn of_core() { core::sync::Mutex::locked(); }
            fn of_another() { parking_lot::Mutex::locked(); }
            fn itself() { Affine3::reserve(1); Affine3::polled(); }
            fn several() { parking_lot::Holder::<u8>::kind(); }
            #[cfg(a)] fn raw() -> Option<i32> { None }
            #[cfg(b)] fn raw() -> Option<u64> { None }
            fn twins() { raw().replace(1); }
            #[cfg(a)] use tokio::sync;
            #[cfg(b)] use parking_lot::sync;
            fn unknown() { sync::Lazy::locked(); }
            fn common() { Affine3::new(); }
            fn argument() { Affine3::from(1); Affine3::converted(1); }
            """,
        "app/src/unseen.rs": "use math::Affine3;\nfn unseen() { Affine3::from_transpose(); }\n",
        "app/src/own.rs": """\
            pub struct Mutex;
            impl Mutex { pub fn new(n: u8) -> Self { Mutex } pub fn locked() {} }
            pub trait Lock { fn locked(); fn kind() {} }
            pub struct Holder;
            impl Holder { pub fn kind() {} pub fn replace(&self, n: u8) {} }
            impl Lock for u8 { fn locked() {} }
            impl Lock for Vec<u8> { fn locked() {} }
            """,
        "app/src/of_std.rs": "use std::sync::Mutex;\nimpl crate::own::Lock for Mutex<u8> { fn locked() {} }\n"
                             "impl crate::own::Lock for parking_lot::Holder<u8> { fn locked() {} fn kind() {} }\n",
        "app/src/of_u16.rs": "#[cfg(a)] use std::sync;\n#[cfg(b)] use tokio::sync;\n"
                             "impl crate::own::Lock for sync::Lazy { fn locked() {} }\n"
                             "impl crate::own::Lock for parking_lot::Holder<u16> { fn locked() {} fn kind() {} }\n",
    }))
    at = {n["id"]: f"{n['source_file'].rsplit('/', 1)[-1]}:{n['source_location']}" for n in contribution["nodes"]}
    calls = {(s.removeprefix("app_src_lib_rs_"), at[t]): v for (s, t), v in _calls(contribution).items()}
    assert calls == {(f, to): "EXTRACTED" for f, to in {
        "right": "affine3.rs:L5", "default": "affine3.rs:L2", "primitive": "own.rs:L6", "prelude": "own.rs:L7",
        "own_s": "own.rs:L2", "twins": "lib.rs:L18", "of_std": "of_std.rs:L2", "of_core": "of_std.rs:L2"}.items()}


def test_a_rust_send_goes_through_deref(tmp_path: Path):
    """T-0209 (bevy): a send of a name the type of `x` has not goes to what that type derefs to: by an `impl Deref`, a
    `#[derive(Deref)]` (its one field, or the one marked `#[deref]`), an `impl` a `macro_rules!` writes, the target a
    type parameter's value (`Res<'w, Assets<Mesh>>`), two in a chain. The type's own method wins, seen or not (a
    derive's, a macro's, a supertrait's, a library's trait's), one without `self` aside; a cycle and a `Deref` unread
    settle nothing, a target outside the host is `external`, unless a trait of the host may give it the method. A
    `dyn Tr`'s is `Tr`'s."""
    project = Project(tmp_path, {
        "Cargo.toml": CARGO.format(name="ecs", dependencies='extern_x = "1"\n'),
        "src/lib.rs": "mod change;\nmod params;\nmod assets;\nmod user;\nmod other;\n",
        "src/change.rs": """\
            pub trait Changes { fn is_changed(&self) -> bool; fn both(&self) {} }
            macro_rules! deref_impl {
                ($name:ident < $( $generics:tt ),+ >, $target:ty, $($traits:path)?) => {
                    impl<$($generics),* : ?Sized $(+ $traits)?> Changes for $name<$($generics),*> {
                        /// Whether it's changed.
                        fn is_changed(&self) -> bool { self.ticks.map(|x| x << 1 >= 2).is_some() }
                    }
                    impl<$($generics),*: ?Sized $(+ $traits)?> Deref for $name<$($generics),*> {
                        type Target = $target;
                        fn deref(&self) -> &Self::Target { self.value }
                    }
                }
            }
            pub(crate) use deref_impl;
            """,
        "src/params.rs": """\
            use core::ops::Deref;
            use crate::change::{deref_impl, Changes};
            pub struct Res<'w, T: ?Sized> { value: &'w T }
            impl<'w, T> Res<'w, T> { pub fn clone_of(this: &Self) -> Self { todo!() } pub fn add(this: &Self) {} }
            deref_impl!(Res<'w, T>, T, Resource<Mutability = Mutable>);
            pub struct Raw<T>(T);
            deref_impl!(Raw<T>, T,);
            unknown_macro!(Lost);
            pub struct Lost(u8);
            impl Deref for Lost { type Target = crate::assets::Mesh; }
            """,
        "src/assets.rs": """\
            use std::ops::Deref;
            use derive_more::Deref;
            pub struct Assets<A> { held: Vec<A> }
            impl<A> Assets<A> {
                pub fn add(&mut self, a: A) {}
                pub fn is_changed(&self) {}
                pub fn both(&self) {}
                pub fn mesh(&self) -> Mesh { Mesh }
            }
            pub struct Mesh;
            impl Mesh {
                pub fn size(&self) {} pub fn own(&self) {} pub fn clone(&self) {} pub fn count(&self) {}
                pub fn sup(&self) {} pub fn up(&self) {}
            }
            #[derive(Clone, Deref)]
            pub struct One(/** the mesh */ pub Mesh);
            impl One { pub fn own(&self) {} }
            #[derive(Deref, Debug)]
            pub struct Marked { n: One, #[deref] mesh: Mesh }
            #[derive(Deref)]
            pub struct Forward(#[deref(forward)] One);
            pub struct Chain;
            impl Deref for Chain { type Target = One; fn deref(&self) -> &One { todo!() } }
            pub struct A1; pub struct B1;
            impl Deref for A1 { type Target = B1; }
            impl Deref for B1 { type Target = A1; }
            pub struct Unread;
            impl Deref for Unread { type Target = <u8 as Tr>::Out; }
            pub struct Listed(Vec<u8>);
            impl Deref for Listed { type Target = Vec<u8>; }
            pub trait OfVec { fn sup(&self); }
            impl OfVec for Vec<u8> { fn sup(&self) {} }
            pub struct Iter(Mesh);
            impl Deref for Iter { type Target = Mesh; }
            impl Iterator for Iter { fn next(&mut self) {} }
            pub trait Super { fn up(&self) {} }
            pub trait Sub: Super {}
            pub struct Subbed(Mesh);
            impl Deref for Subbed { type Target = Mesh; }
            impl Sub for Subbed {}
            #[derive(Deref, Super)]
            pub struct Derived(Mesh);
            """,
        "src/user.rs": """\
            use crate::assets::*;
            use crate::params::{Lost, Raw, Res}; use crate::change::Changes;
            fn generic(mut x: Res<Assets<Mesh>>) { x.add(1); }
            fn macro_s(x: Res<Assets<Mesh>>) { x.is_changed(); }
            fn default_s(x: Res<Assets<Mesh>>) { x.both(); }
            fn returned(x: Raw<Assets<Mesh>>) { x.mesh().size(); }
            fn nested(x: Option<Res<'_, Raw<One>>>) { x.unwrap().size(); }
            fn one(x: &One) { x.size(); }
            fn own(x: &One) { x.own(); }
            fn cloned(x: &One) { x.clone(); }
            fn marked(x: Box<Marked>) { x.size(); }
            fn forward(x: Forward) { x.own(); }
            fn chain(x: Chain) { x.size(); }
            fn chain_own(x: Chain) { x.own(); }
            fn cycle(x: A1) { x.size(); }
            fn unread(x: Unread) { x.size(); }
            fn listed(x: Listed) { x.size(); }
            fn foreign(x: Listed) { x.sup(); }
            fn iterated(x: Iter) { x.count(); }
            fn supers(x: Subbed) { x.up(); }
            fn derived(x: Derived) { x.up(); }
            fn beside(x: Derived) { x.size(); }
            fn lost(x: Lost) { x.size(); }
            fn unknown<T>(x: Res<T>) { x.add(1); }
            fn index(x: One) { x.0.size(); }
            fn starred(x: One) { (*x).own(); }
            fn object(x: Box<dyn Changes>) { x.both(); }
            fn guarded(x: std::sync::MutexGuard<'_, One>) { x.size(); }
            mod unseen { fn trait_s(x: super::Res<super::Assets<super::Mesh>>) { x.both(); } }
            """,
        "src/other.rs": """\
            pub struct Z;
            impl Z {
                pub fn add(&self) {} pub fn size(&self) {} pub fn own(&self) {} pub fn count(&self) {}
                pub fn up(&self) {} pub fn sup(&self) {} pub fn both(&self) {} pub fn mesh(&self) {}
                pub fn is_changed(&self) {}
            }
            """,
    })
    rust = READERS["rust"](project)
    calls = {(s.removeprefix("src_user_rs_"), t.removeprefix("src_")): c for (s, t), c in _calls(rust).items()
             if s.startswith("src_user_rs_")}
    assert calls == {(f, to): "EXTRACTED" for f, to in [
        ("generic", "assets_rs_assets_add"), ("default_s", "change_rs_changes_both"),
        ("returned", "assets_rs_assets_mesh"), ("returned", "assets_rs_mesh_size"),
        ("nested", "assets_rs_mesh_size"), ("one", "assets_rs_mesh_size"), ("index", "assets_rs_mesh_size"),
        ("own", "assets_rs_one_own"), ("marked", "assets_rs_mesh_size"), ("chain", "assets_rs_mesh_size"),
        ("chain_own", "assets_rs_one_own"), ("beside", "assets_rs_mesh_size"), ("object", "change_rs_changes_both"),
        ("guarded", "assets_rs_mesh_size")]}
    verdicts = _verdicts(rust)
    assert verdicts["src/user.rs:17"] == "external"
    left = {f"src/user.rs:{n}" for n in (4, 12, 15, 16, 18, 19, 20, 21, 23, 24, 26, 29)}
    assert {at: v for at, v in verdicts.items() if at in left} == dict.fromkeys(left, "ambiguous")


def test_a_rust_macro_is_written_out_as_rust_does():
    """T-0209: each rule in turn, the fragments' ends, a repetition's separator, nested, `?` and `+`; unread, None."""
    def written(rules: list[tuple[str, str]], given: str) -> str | None:
        text = expand(rules, given)
        return text and re.sub(r"\s+", " ", text).strip()

    assert written([("($a:ident)", "{ one }"), ("($a:ident, $($b:ty),*)", "{ $a: $(<$b>)|* }")],
                   "(x, Vec<A<B>, C>, &'a mut a::B)") == "x: < Vec<A<B>, C>>| < &'a mut a::B>"
    assert written([("($($n:ident { $($f:ident)+ })*)", "{ $($n($($f,)+))* $crate::x }")],
                   "(A { b c } D { e })") == "A( b, c,) D( e,) crate::x"
    assert written([("($n:ident $(= $e:tt)? $p:path)", "{ $n $($e)? $p }")], "(X = 1.5 a::B<'a>)") == "X 1.5 a::B<'a>"
    assert written([("($i:item)", "{ $i }")], "(struct A;)") is None
    assert written([("($a:ident)", "{ $a }")], "(1)") is None
    assert written([("($($a:ident)*)", "{ $a }")], "(b)") is None
    # a rule that may fit by what is not read: not the next one
    for left, given in [("$a:literal", "-1"), ("$a:expr", "z::<u8, u8>()"), ("$a:expr", "a b"), ("$a:ty", "fn(u8)"),
                        ("$a:ty", "dyn A + B"), ("$a:vis", ""), ("$a:ty", "mut a"), ("$a:tt $b:tt", ">>"),
                        ("$(#[doc = $a:literal])*", "/// doc\n")]:
        assert written([(f"({left})", "{ 1 }"), ("($($a:tt)*)", "{ 2 }")], f"({given})") is None, (left, given)
    # malformed, or a lone `$`
    for left, right, given in [("$($t:ident)*", "$( n!{ ($) $t } )*", "V"), ("$", "", "V"), ("$t", "", "V"),
                               ("$($t)*", "$t", "V"), ("$t:", "", "V"), ("$(a)$", "", "a"), ("$t:ident", "$", "V"),
                               ("$(a $)*", "", "a a"), ("$($t:ident)", "", "V"), ("a", "", "a)")]:
        assert written([(f"({left})", f"{{ {right} }}")], f"({given})") is None, (left, right, given)


# a type `V` that derefs to `In`, and one of any argument, `W<T>`; `Z` makes the name `f` ambiguous
DEREFS = """\
use std::ops::Deref;
pub struct In; impl In { pub fn f(&self) {} pub fn g(&self) {} }
pub struct Z; impl Z { pub fn f(&self) {} pub fn g(&self) {} }
pub struct W<T>(T); impl<T> Deref for W<T> { type Target = T; }
"""
V = "pub struct V(In); impl Deref for V { type Target = In; }\n"
WRITES = "macro_rules! m { ($t:ident) => { impl $t { pub fn f(&self) {} } } }\n"
EMPTY = "macro_rules! m { ($t:ident) => { } }\n"


def _rule(left: str, *more: str) -> str:
    """A macro whose rule of this left side writes `V`'s own `f`, then rules that write nothing."""
    others = " ".join(f"({m}) => {{ }};" for m in more)
    return f"macro_rules! m {{ ({left}) => {{ impl V {{ pub fn f(&self) {{}} }} }}; {others} }}\n"


@pytest.mark.parametrize("files", [pytest.param(files, id=name) for name, files in {
    # a macro may write `V`'s own `f`
    "path": "mod w { use super::*; " + V + "}\nlib::make!(crate::w::V, f);\nfn go(x: w::V) { x.f(); }",
    "path-own-macro": "macro_rules! m { ($i:item, $t:ty) => { $i impl $t { pub fn f(&self) {} } } }\nmod w { use super::*; "
                      + V + "}\nm!(const A: u8 = 1;, w::V);\nfn go(x: w::V) { x.f(); }",
    "around-items": "macro_rules! m { ($(#[$a:meta])* pub struct $n:ident($t:ty);) => { $(#[$a])* pub struct $n($t); "
                    "impl $n { pub fn f(&self) {} } } }\nm! { #[derive(derive_more::Deref)] pub struct V(In); }\n"
                    "fn go(x: V) { x.f(); }",
    "around-items-lib": "lib::wrapper! { " + V + " }\nfn go(x: V) { x.f(); }",
    "namesake-path": EMPTY + V + "lib::m!(V);\nfn go(x: V) { x.f(); }",
    "namesake-glob": {"src/lib.rs": "mod o;\nuse lib::*;\n" + V + "m!(V);\nfn go(x: V) { x.f(); }", "src/o.rs": EMPTY},
    "namesake-crate": {"b/Cargo.toml": CARGO.format(name="b", dependencies=""), "b/src/lib.rs": "#[macro_export] " + WRITES,
                       "src/lib.rs": "mod o;\nuse b::m;\n" + V + "m!(V);\nfn go(x: V) { x.f(); }", "src/o.rs": EMPTY},
    "bodies": f"#[cfg(a)] {_rule('')}#[cfg(not(a))] {_rule('')}{V}m!();\nfn go(x: V) {{ x.f(); }}",
    "nested": "macro_rules! n { (V) => { }; ($t:ty) => { impl $t { pub fn f(&self) {} } } }\n"
              "macro_rules! m { ($t:ty) => { n!($t); } }\n" + V + "m!(V);\nfn go(x: V) { x.f(); }",
    "in-fn": WRITES + V + "fn a() { m!(V); }\nfn go(x: V) { x.f(); }",
    "crate-of-macro": {
        "src/lib.rs": "#[macro_export] macro_rules! m { ($t:ident) => { impl std::ops::Deref for $t { type Target = "
                      "$crate::In; } } }",
        "tests/t.rs": "#[macro_use] extern crate a;\npub struct In; impl In { pub fn f(&self) {} }\npub struct V(a::In);\n"
                      "m!(V);\nfn go(x: V) { x.f(); }"},
    # the rule that fits is not told
    "literal": _rule("$t:ident, $l:literal", "$t:ident, $e:expr") + V + "m!(V, -1);\nfn go(x: V) { x.f(); }",
    "expr": _rule("$t:ident, $e:expr", "$($x:tt)*") + V + "m!(V, z::<u8, u8>());\nfn go(x: V) { x.f(); }",
    "doc": _rule("$(#[doc = $d:literal])+ $t:ident", "$t:ident") + V + "m!(/// doc\n V);\nfn go(x: V) { x.f(); }",
    "doc-tt": "macro_rules! m { ($t:ident) => { }; ($($x:tt)*) => { impl V { pub fn f(&self) {} } } }\n" + V
              + "m!(/// doc\n V);\nfn go(x: V) { x.f(); }",
    "lone-dollar": "macro_rules! m { ($($t:ident)*) => { $( n!{ ($) $t } )* } }\n" + V + "m!(V);\nfn go(x: V) { x.f(); }",
    # two stars or more
    "stars": "pub struct V(In); impl V { pub fn f(&self) {} } impl Deref for V { type Target = In; }\n"
             "fn go(x: W<V>) { (**x).f(); }",
    "stars-self": "trait Tr { fn f(&self); }\n" + V + "impl Tr for V { fn f(&self) { (**self).f() } }",
    "stars-box": "pub struct V(In); impl V { pub fn f(&self) {} } impl Deref for V { type Target = In; }\n"
                 "fn go(x: Box<V>) { (**x).f(); }",
    # an outside type of a guard's name, or one the host gives an `f`
    "guard-name": "use dashmap::mapref::one::Ref;\nfn go(x: W<Ref<'_, Z, In>>) { x.f(); }",
    "impl-guard": "use std::sync::MutexGuard; trait Tr { fn f(&self); } impl Tr for MutexGuard<'_, In> { fn f(&self) {} }\n"
                  "fn go(x: MutexGuard<'_, In>) { x.f(); }",
    "impl-box": "trait Tr { fn f(&self); }\n" + V + "impl Tr for Box<V> { fn f(&self) {} }\nfn go(x: Box<V>) { x.f(); }",
    "impl-arc": "use std::sync::Arc; trait Tr { fn f(&self); } impl<T> Tr for Arc<T> { fn f(&self) {} }\n"
                "fn go(x: Arc<W<In>>) { x.f(); }",
    # an outside pointer as a target
    "cow": "use std::borrow::Cow; pub struct C(u8); impl Deref for C { type Target = Cow<'static, In>; }\n"
           "fn go(x: C) { x.f(); }",
    "manually-drop": "use std::mem::ManuallyDrop; pub struct C(u8); impl Deref for C { type Target = ManuallyDrop<In>; }\n"
                     "fn go(x: C) { x.f(); }",
    "outside-pointer": "fn go(x: W<lib::Ptr<In>>) { x.f(); }",
}.items()])
def test_a_rust_send_that_deref_may_not_settle_is_left_to_the_name(tmp_path: Path, files: str | dict[str, str]):
    """T-0209: `V`'s own `f` may be one the reader does not see, or `In` may not be what `x` derefs to: never sure."""
    files = {"src/lib.rs": files} if isinstance(files, str) else files
    prelude = {rel for rel in files if rel == "src/lib.rs"}
    rust = READERS["rust"](Project(tmp_path, {
        "Cargo.toml": CARGO.format(name="a", dependencies='lib = "1"\ndashmap = "1"\nderive_more = "1"\n'),
        **{rel: (DEREFS if rel in prelude else "") + text for rel, text in files.items()}}))
    sent = [s["verdict"] for s in rust["sites"] if s["name"] == "f"]
    assert sent and set(sent) == {"ambiguous"}, sent


def test_a_rust_send_still_goes_through_deref_beside_a_macro_that_writes_no_method(tmp_path: Path):
    """T-0209: a macro of the crate around items, `cfg_x! { .. }`, or an unread one without an `impl`, hides nothing."""
    rust = READERS["rust"](Project(tmp_path, {"Cargo.toml": CARGO.format(name="a", dependencies=""), "src/lib.rs": DEREFS + """\
macro_rules! cfg_x { ($($i:item)*) => { $( #[cfg(x)] $i )* } }
macro_rules! names { ($($t:ident)*) => { const NAMES: &[&str] = &[$( stringify!($t) ),*]; } }
cfg_x! { pub struct V(In); impl Deref for V { type Target = In; } }
names!(V W);
fn go(x: V, y: Box<W<V>>) { x.f(); (**y).g(); println!("{}", V); }
"""}))
    assert {t for s, t in _calls(rust) if s.endswith("_go")} == {"src_lib_rs_in_f", "src_lib_rs_in_g"}


VALUES = """\
use std::ops::Deref;
pub struct A; impl A { pub fn f(&self) {} pub fn b(&self) -> B { B } pub fn many(&self) -> Vec<A> { vec![] } }
pub struct B; impl B { pub fn f(&self) {} }
pub enum K { S(A), T(B), N { a: A, b: B }, U, V(A, u8, B), G(Box<A>) }
impl K { pub fn f(&self) {} pub const C: B = B; }
pub struct St { pub a: A, pub b: B }
pub struct Tu(/* first */ pub A, pub B);
pub enum Ge<T> { X(T), Y { t: T } }
pub struct W<T>(T); impl<T> Deref for W<T> { type Target = T; }
impl<T> W<T> {
    pub fn inner(self) -> T { todo!() }
    pub fn me(&self) -> Self { todo!() }
    pub fn map<U>(self) -> W<U> { todo!() }
}
pub struct World;
impl World {
    pub fn res<R>(&self) -> W<R> { todo!() }
    pub fn get<R>(&self) -> Option<&R> { None }
    pub fn val<R>(&self) -> R { todo!() }
    pub fn with<R>(&self, x: impl Fn()) -> R { todo!() }
    pub fn sized<const N: usize, R>(&self) -> R { todo!() }
}
pub trait Tr { type O; type P<A>; fn f(&self) {} fn o(&self) -> Self::O; fn p(&self) -> Self::P<B>; }
impl Tr for St { type O = B; type P<A> = A; fn o(&self) -> Self::O { B } fn p(&self) -> Self::P<B> { B } }
pub fn pair() -> (A, B) { (A, B) }
pub static ST: A = A;
"""


CASES = {  # the types whose `f` the calls go to, a line each, `-` for one left to its name
    "some": ("A", "fn go(o: Option<A>, x: B) { if let Some(x) = o { x.f(); } }"),
    "else": ("B", "fn go(o: Option<A>, x: B) { if let Some(x) = o { } else { x.f(); } }"),
    "after": ("B", "fn go(o: Option<A>, x: B) { if let Some(x) = o { }\nx.f(); }"),
    "else-if": ("B A", "fn go(o: Option<A>, x: A) { if let Some(x) = o { } else if let K::T(x) = K::U { x.f(); }\n"
                       "else { x.f(); } }"),
    "while": ("A B", "fn go(o: Option<A>, x: B) { while let Some(x) = o { x.f(); }\nx.f(); }"),
    "let-else": ("B A", "fn go(o: Option<A>, x: B) { let Some(x) = o else { x.f(); return };\nx.f(); }"),
    "ok": ("A", "fn go(o: Result<A, B>, x: B) { if let Ok(x) = o { x.f(); } }"),
    "err": ("-", "fn go(o: Result<A, B>, x: A) { if let Err(x) = o { x.f(); } }"),
    "chain": ("A B", "fn go(o: Option<A>, p: Option<B>, x: K) { if let Some(x) = o && x.f() &&\n"
                     "let Some(x) = p && x.f() { } }"),
    "arms": ("A B K", "fn go(k: K, x: K) { match k { K::S(x) => x.f(),\nK::T(x) => x.f(),\n_ => x.f() } }"),
    "arm-self": ("A", "impl K { fn go(&self) { match self { Self::S(x) => x.f(), _ => {} } } }"),
    "arm-struct": ("B A", "fn go(k: &K) { match k { K::N { ref a, b: ref mut x } => { x.f();\na.f(); } _ => {} } }"),
    "arm-places": ("A B B", "fn go(k: K) { match k { K::V(x, ..) => x.f(),\nK::V(_, _, x) => x.f(),\n"
                            "K::V(.., x) => x.f(), _ => {} } }"),
    "arm-box": ("A", "fn go(k: K) { match k { K::G(x) => x.f(), _ => {} } }"),
    "arm-guard": ("A B", "fn go(k: K, x: B) { match k { K::S(x) if x.f() => {}\n_ if x.f() => {} _ => {} } }"),
    "arm-guard-let": ("B", "fn go(k: K, o: Option<B>) { match k { K::S(x) if let Some(x) = o => x.f(), _ => {} } }"),
    "arm-at": ("K", "fn go(k: K, x: A) { match k { x @ K::S(_) => x.f(), _ => {} } }"),
    "arm-or": ("A", "fn go(e: Ge<A>, x: B) { match e { Ge::X(x) | Ge::Y { t: x } => x.f() } }"),
    "arm-nested": ("A", "fn go(o: Option<K>, x: B) { match o { Some(K::S(x)) => x.f(), _ => {} } }"),
    "arm-whole": ("K", "fn go(k: K, x: B) { match k { x => x.f() } }"),
    # no names of the pattern, though they look so: an outer `x` is still seen
    "arm-unit": ("B K", "fn go(k: K, x: B) { use K::U; match k { U => x.f(),\nK::C => {} U => U.f() } }"),
    "arm-constant": ("B", "const M: B = B;\nfn go(k: B, x: B) { match k { M => x.f(), _ => {} } }"),
    "match-tuple": ("A B", "fn go(o: Option<A>, b: B, x: K) { match (o, b) { (Some(x), y) => {\n"
                         "x.f();\ny.f(); } _ => {} } }"),
    "match-tuple-rest": ("B", "fn go(a: A, b: B) { match (a, 1, b) { (.., x) => x.f() } }"),
    "tuple-hole": ("B", "fn go() { let (/* a */ _, x) = pair(); x.f(); }"),
    "tuple-swap": ("B A", "fn go(a: A, b: B) { let (a, b) = (b, a); a.f();\nb.f(); }"),
    "tuple-short": ("-", "fn go(x: A) { let (_, _, x) = pair(); x.f(); }"),
    # a path, a literal, a range or a macro binds nothing and holds a place
    "tuple-path": ("A A B A", "fn go(k: K, a: A, b: B, x: K) { match (k, a, b) { (K::U, x, _) => x.f(),\n"
                              "(self::K::U, x, ..) => x.f(),\n(.., x) => x.f(), _ => {} }\n"
                              "if let (.., x, K::U) = (b, a, k) { x.f(); } }"),
    "tuple-literal": ("B B B B B", "fn go(n: i8, b: B, x: A) { match (n, b) { (-1, x) => x.f(),\n(1..=5, x) => x.f(),\n"
                                   "(i8::MAX, x) => x.f(),\n(m!(), x) => x.f(),\n(LO..=HI, x) => x.f() } }"),
    "variant-path": ("B B A", "pub enum Q { V(K, B) }\npub struct T(K, B);\nfn go(q: Q, t: T, o: Option<(K, A)>, x: K) {\n"
                              "if let Q::V(K::U, x) = q { x.f(); }\nif let T(K::U, x) = t { x.f(); }\n"
                              "if let Some((K::U, x)) = o { x.f(); } }"),
    "parenthesized": ("- A", "fn go(t: Tu, k: Ge<A>, x: B) { let (x) = t; x.f();\n"
                             "if let (Ge::X(x) | Ge::Y { t: x }) = k { x.f(); } }"),
    "struct": ("B A", "fn go(s: St, a: K) { let St { a, b } = s; b.f();\na.f(); }"),
    "tuple-struct": ("B", "fn go(s: Tu) { let Tu(_, x) = s; x.f(); }"),
    "parameter": ("A", "fn go(Tu(x, _): Tu) { x.f(); }"),
    "generic": ("B", "fn go(e: Ge<B>, x: A) { if let Ge::X(x) = e { x.f(); } }"),
    "generic-unknown": ("-", "fn go<T>(e: Ge<T>, x: A) { if let Ge::X(x) = e { x.f(); } }"),
    "slice": ("-", "fn go(s: &[A], x: B) { if let [_, x @ ..] = s { x.f(); } }"),
    "reference": ("A", "fn go(o: Option<&A>, x: B) { if let Some(&x) = o { x.f(); } }"),
    "closure": ("-", "fn go(o: Option<A>, x: B) { o.map(|Some(x)| x.f()); }"),
    "closure-typed": ("A", "fn go(x: B) { let c = |St { a: x, .. }: St| x.f(); }"),
    "for": ("-", "fn go(s: Vec<A>, x: B) { for (_, x) in s { x.f(); } }"),
    "shadow": ("B", "fn go(x: A) { let x = x.b(); x.f(); }"),
    "own-enum": ("-", "fn go(x: B) { enum K { S(B) } if let K::S(x) = y() { x.f(); } }"),
    "variants-glob": ("-", "fn go(k: K, x: B) { use K::*; if let S(x) = k { x.f(); } }"),
    "variant-used": ("A", "use K::S;\nfn go(k: K, x: B) { if let S(x) = k { x.f(); } }"),
    "own-ok": ("B", "pub enum Mine { Ok(B) }\nfn go(k: Mine, x: A) { if let Mine::Ok(x) = k { x.f(); } }"),
    "matches": ("B", "fn go(o: Option<A>, x: B) { matches!(o, Some(x) if x.f());\nx.f(); }"),
    "macro": ("A", "fn go(o: Option<A>, x: B) { if let Some(x) = o { assert!(x.f()); } }"),
    # a type parameter's value
    "turbofish": ("A A B", "fn go(w: World) { w.val::<A>().f();\nlet r = w.res::<A>(); r.f();\n"
                           "if let Some(r) = w.get::<B>() { r.f(); } }"),
    "turbofish-counts": ("- - A B A", "fn go<'a>(w: World) { w.val::<_>().f();\nw.val::<A, B>().f();\n"
                                      "w.val::<'a, A>().f();\nw.sized::<3, B>().f();\nw.with::<A>(|| {}).f(); }"),
    "turbofish-generic": ("- -", "fn go<A, Q: Tr>(w: World) { w.val::<A>().f();\nw.val::<Q>().f(); }"),
    "turbofish-free": ("B", "fn free<T>() -> T { todo!() }\nfn go() { free::<B>().f(); }"),
    "no-turbofish": ("-", "fn go(w: World) { w.val().f(); }"),
    "of-the-impl": ("A A B -", "fn go(w: W<A>) { w.inner().f();\nw.me().inner().f();\nw.map::<B>().inner().f();\n"
                               "w.map().inner().f(); }"),
    "associated": ("B -", "fn go(s: St) { s.o().f();\ns.p().f(); }"),
    "associated-no-alias": ("-", "fn go(x: O) { x.f(); }"),
    "alias": ("A", "type Al<U, T> = W<T>;\nfn go(x: Al<B, A>) { x.f(); }"),
    "alias-impl": ("B A", "pub struct D<X, Y>(X, Y); type Al<T> = D<A, T>; type Sw<P, Q> = D<Q, P>;\n"
                          "impl<T> Al<T> { fn one(self) -> T { todo!() } } impl<P, Q> Sw<P, Q> { fn q(self) -> Q { todo!() } }\n"
                          "fn go(d: D<A, B>, e: D<A, B>) { d.one().f();\ne.q().f(); }"),
    "alias-cycle": ("-", "type Al<T> = Al<Al<T>>;\nfn go(x: Al<A>) { x.f(); }"),
    # a value
    "derived": ("D", "#[derive(Default)] pub struct D; impl D { pub fn f(&self) {} }\nfn go() { D::default().f(); }"),
    "variant": ("K K", "fn go(a: A) { K::S(a).f();\nK::U.f(); }"),
    "constant": ("B A B", "fn go() { K::C.f();\nST.f();\nstatic ST: B = B; ST.f(); }"),
    "constant-shadowed": ("B -", "fn go(ST: B) { ST.f();\n(|ST| ST.f())(); }"),
    "unsafe": ("B -", "fn go(x: A) { unsafe { x.b() }.f();\nlet y = { let x = B; x }; y.f(); }"),
    "option": ("A A -", "fn go(o: Option<Box<A>>, p: Option<A>) { o.as_deref().unwrap().f();\np.ok_or(1)?.f();\n"
                        "p.map(|a| a.b()).unwrap().f(); }"),
    "field-deref": ("B -", "fn go<T>(x: W<St>, y: W<T>) { x.b.f();\ny.b.f(); }"),
    "field-twice": ("- A", "mod m { pub struct H { v: super::A } impl std::ops::Deref for H { type Target = super::I; }\n"
                           "impl H { fn a() {} } }\npub struct I { pub v: B }\nfn go(x: m::H) { x.v.f(); }\n"
                           "mod n { pub struct H { v: super::A } impl std::ops::Deref for H { type Target = super::I; }\n"
                           "impl H { fn go(&self) { self.v.f(); } } }"),
    "declared-twice": ("-", "#[cfg(x)] pub struct D(A);\n#[cfg(y)] pub struct D(B);\nfn go(d: D) { d.0.f(); }"),
    "variant-twice": ("- B", "pub enum D { #[cfg(x)] V(A, B), #[cfg(y)] V(K, B) }\nfn go(d: D) { let D::V(x, y) = d; x.f();\n"
                             "y.f(); }"),
    "thread-local": ("- A", "thread_local! { static X: A = A; }\ncfg_x! { static Y: A = A; }\nfn go() { X.f();\nY.f(); }"),
    "option-trait": ("- A", "trait Ext { fn ok(self) -> Option<B>; }\n"
                            "impl Ext for Option<A> { fn ok(self) -> Option<B> { None } }\n"
                            "fn go(p: Option<A>) { p.ok().unwrap().f();\np.take().unwrap().f(); }"),
}


def sent_to(rust: dict, after: int) -> list[str]:
    """By line past `after`, the type whose `f` a send surely reaches, "-" if none."""
    to = {int(e["source_location"][1:]): e["target"] for e in rust["links"]
          if e["relation"] == "calls" and e["confidence"] == "EXTRACTED" and e["target"].endswith("_f")}
    held = {line: target.removeprefix("src_lib_rs_").removesuffix("_f").upper() for line, target in to.items()}
    return [held.get(line, "-") for line in sorted({s["line"] for s in rust["sites"] if s["name"] == "f" and s["line"] > after})]


@pytest.mark.parametrize("name", CASES)
def test_a_rust_send_goes_by_a_patterns_names_and_a_type_parameter_s_value(tmp_path: Path, name: str):
    """T-0212 (bevy): the names of a pattern are typed by what it is matched to, seen in their arm or block only, and
    hide an outer one, typed or not; a type parameter is the turbofish's or the receiver's; a constant is as declared."""
    expected, code = CASES[name]
    rust = READERS["rust"](Project(tmp_path, {
        "Cargo.toml": CARGO.format(name="a", dependencies=""), "src/lib.rs": VALUES + code}))
    assert sent_to(rust, VALUES.count("\n")) == expected.split()



OUTPUTS = VALUES + """\
pub trait Tr { type Out; fn make() -> B { B } }
impl Tr for A { type Out = B; fn make() -> B { B } }
impl Tr for B { type Out = A; }
impl<T> Tr for W<T> { type Out = T; }
impl Tr for &K { type Out = A; }
impl Tr for Ge<u8> { type Out = A; }
pub type Out<X> = <X as Tr>::Out;
pub trait Lent { type Mut<'m, T>; type Plain = B; }
impl Lent for A { type Mut<'m, T> = Ge<T>; }
pub type Mut<'m, X, T> = <X as Lent>::Mut<'m, T>;
pub trait Of<X> { type Out; fn of() -> Self; }
impl Of<u8> for A { type Out = A; fn of() -> A { A } }
impl Of<u16> for A { type Out = B; fn of() -> A { A } }
impl<T> Of<T> for B { type Out = T; fn of() -> B { B } }
pub trait Every { type Out; }
impl<T> Every for T { type Out = A; }
impl PartialEq<&B> for B { fn eq(&self, o: &&B) -> bool { true } }
pub trait Grow { type Out; }
impl<T> Grow for W<T> { type Out = <W<W<T>> as Grow>::Out; }
"""
OUT_CASES = {
    "direct": ("B A", "fn go(x: <A as Tr>::Out, y: &<B as Tr>::Out) { x.f();\ny.f(); }"),
    "alias": ("B A", "fn go(x: Out<A>, y: Out<Out<A>>) { x.f();\ny.f(); }"),
    "self": ("B", "impl A { fn go(x: <Self as Tr>::Out) { x.f(); } }"),
    "the type's parameter": ("A", "fn go(x: Out<W<A>>) { x.f(); }"),
    "its own parameters": ("A B", "fn go(x: Mut<'_, A, A>, y: <A as Lent>::Mut<'_, B>) {\n"
                                  "if let Ge::X(a) = x { a.f(); }\nif let Ge::X(b) = y { b.f(); } }"),
    "a trait's default": ("B", "fn go(x: <A as Lent>::Plain) { x.f(); }"),
    "the trait's arguments": ("A B -", "fn go(x: <A as Of<u8>>::Out, y: <A as Of<u16>>::Out, z: <B as Of<A>>::Out) {\n"
                                       "x.f();\ny.f();\nz.f(); }"),
    "a path called": ("B B A", "fn go() { <A as Tr>::make().f();\n<B as Tr>::make().f();\n<A as Of<u8>>::of().f(); }"),
    "a parameter not bound": ("- -", "fn go<T: Tr>(x: <T as Tr>::Out, y: Out<T>) { x.f();\ny.f(); }"),
    "other arguments": ("- -", "fn go(x: <A as Of<u32>>::Out) { x.f();\n<A as Of<u32>>::of().f(); }"),
    "an impl for every type": ("-", "fn go(x: <A as Every>::Out) { x.f(); }"),
    "a reference's impl": ("A -", "fn go(x: <&K as Tr>::Out, y: <K as Tr>::Out) { x.f();\ny.f(); }"),
    "an impl for some arguments": ("-", "fn go(x: <Ge<u16> as Tr>::Out) { x.f(); }"),
    "two impls": ("-", "impl Tr for Ge<u16> { type Out = B; }\nfn go(x: <Ge<u16> as Tr>::Out) { x.f(); }"),
    "a cycle": ("-", "fn go(x: <W<A> as Grow>::Out) { x.f(); }"),
}


@pytest.mark.parametrize("name", OUT_CASES)
def test_a_rust_associated_type_is_what_the_one_impl_gives(tmp_path: Path, name: str):
    """T-0216 (protobuf's `<T as MutProtoObject>::Mut<'msg>`): `<A as Tr>::Out` and `<A as Tr>::f()` are read in the one
    `impl` for these arguments; unknown when the type or the `impl` is not sure."""
    expected, code = OUT_CASES[name]
    rust = READERS["rust"](Project(tmp_path, {
        "Cargo.toml": CARGO.format(name="a", dependencies=""), "src/lib.rs": OUTPUTS + code}))
    assert sent_to(rust, OUTPUTS.count("\n")) == expected.split()


def test_a_rust_path_through_a_trait_is_not_an_impl_for_other_arguments(tmp_path: Path):
    """T-0216 (bevy's `Visibility`): `<B as PartialEq<B>>::eq` is a derive's, not that of `impl PartialEq<&B> for B`."""
    rust = READERS["rust"](Project(tmp_path, {
        "Cargo.toml": CARGO.format(name="a", dependencies=""),
        "src/lib.rs": OUTPUTS + "fn go(b: B) { <B as PartialEq<B>>::eq(&b, &b); }\nfn by(b: B) { <B as PartialEq<&B>>::eq(&b, &&b); }"}))
    assert {e["source"] for e in rust["links"] if e["relation"] == "calls" and e["target"] == "src_lib_rs_b_eq"
            and e["confidence"] == "EXTRACTED"} == {"src_lib_rs_by"}


def test_a_rust_crate_without_a_cargo_toml_has_its_root_where_its_modules_are_beside_it(tmp_path: Path):
    """T-0216 (protobuf's `rust/shared.rs`, built by Bazel): `crate::A` is what the file that declares `mod x;` brings."""
    rust = READERS["rust"](Project(tmp_path, {
        "rust/shared.rs": "pub use crate::a::A;\nmod a;\nmod b;\n", "rust/a.rs": "pub struct A; impl A { pub fn f(&self) {} }\n",
        "rust/b.rs": "use crate::A;\nfn go(x: A) { x.f(); }\n"}))
    assert ("rust_b_rs_go", "rust_a_rs_a_f", "EXTRACTED") in {(e["source"], e["target"], e["confidence"]) for e in rust["links"]}

GIVEN = VALUES + """\
pub struct G<T>(T);
impl<T> G<T> {
    pub fn imp(&self, f: impl FnOnce(&mut A)) {}
    pub fn own<F: FnMut(&T, B) -> u8>(&self, n: u8, f: F) {}
    pub fn wher<F>(&self, f: F) where F: for<'a> Fn(&'a B) + Send {}
    pub fn dynamic(&self, f: &dyn Fn(A), g: fn(B)) {}
    pub fn pair(&self, f: impl Fn((A, Option<B>))) {}
    pub fn me(&self, f: impl Fn(&Self)) {}
    pub fn turbo<R>(&self, f: impl Fn(R)) {}
    pub fn any<F>(&self, f: F) {}
    pub fn f(&self) {}
}
impl<F: Fn(A)> H<F> { pub fn new(f: F) {} }
pub struct H<F>(F);
fn free(f: impl Fn(B)) {}
pub trait Data { type Item<'w>; type Ro: Data; }
impl<T> Data for &T { type Item<'w> = &'w T; type Ro = Self; }
impl<T> Data for &mut T { type Item<'w> = W<T>; type Ro = &'static T; }
impl<T: Data> Data for Option<T> { type Item<'w> = Option<T::Item<'w>>; type Ro = Option<T::Ro>; }
macro_rules! tuple { ($($name: ident),*) => {
    unsafe impl<$($name: Data),*> Data for ($($name,)*) { type Item<'w> = ($($name::Item<'w>,)*); type Ro = ($($name::Ro,)*); }
} }
all_tuples!(tuple, 0, 15, F);
pub struct Q<D>(D);
pub trait Sub: Data {}
impl<D: Sub> IntoIterator for Q<D> { type Item = D::Item<'static>; type IntoIter = It<D>; }
impl<'w, D: Data> IntoIterator for &'w Q<D> { type Item = <D::Ro as Data>::Item<'w>; type IntoIter = It<D::Ro>; }
impl<'w, D: Sub> IntoIterator for &'w mut Q<D> { type Item = D::Item<'w>; type IntoIter = It<D>; }
impl<D: Data> Q<D> { pub fn iter(&self) -> It<D::Ro> { todo!() } }
pub struct It<D>(D);
impl<D: Data> Iterator for It<D> { type Item = D::Item<'static>; }
pub struct Bag; impl IntoIterator for &Bag { type Item = A; } impl IntoIterator for &mut Bag { type Item = B; }
"""
GIVEN_CASES = {
    "impl": ("A", "fn go(g: G<A>) { g.imp(|x| { x.f(); }); }"),
    "a bound, another argument, the type's parameter": ("A B", "fn go(g: G<A>) { g.own(1, |x, y| { x.f();\ny.f(); }); }"),
    "where": ("B", "fn go(g: G<A>) { g.wher(move |x| x.f()); }"),
    "dyn and fn": ("A B", "fn go(g: G<A>) { g.dynamic(|x| x.f(),\n|y| y.f()); }"),
    "the type's own bound": ("A", "fn go() { H::new(|x| x.f()); }"),
    "a function, a path to a method": ("B A", "fn go(g: G<A>) { free(|x| x.f());\nG::imp(&g, |x| x.f()); }"),
    "a pattern": ("A B", "fn go(g: G<A>) { g.pair(|(x, y)| { x.f();\nif let Some(y) = y { y.f(); } }); }"),
    "a name not wanted": ("B", "fn go(g: G<A>) { g.own(1, |_, y| y.f()); }"),
    "nested": ("B A", "fn go(g: G<A>) { g.imp(|x| g.wher(|y| { y.f();\nx.f(); })); }"),
    "an outer name hidden": ("- A", "fn go(g: G<A>, x: A) { g.any(|x| x.f());\nx.f(); }"),
    "Self": ("G", "fn go(g: G<A>) { g.me(|x| x.f()); }"),
    "a turbofish": ("B -", "fn go(g: G<A>) { g.turbo::<B>(|x| x.f());\ng.turbo(|x| x.f()); }"),
    "a type written": ("B", "fn go(g: G<A>) { g.any(|x: B| x.f()); }"),
    "an option": ("A A A", "fn go(o: Option<A>, d: u8) { o.map(|x| x.f());\no.as_ref().is_some_and(|x| x.f());\no.map_or(d, |x| x.f()); }"),
    "an option's other": ("- -", "fn go(o: Result<A, B>) { o.map_err(|x| x.f());\no.map_or_else(|x| x.f(), |y| 1); }"),
    "for, by reference": ("A B", "fn go(q: Q<(&A, &mut B)>) { for (x, y) in &q { x.f();\ny.f(); } }"),
    "for, by a mutable one": ("A B", "fn go(mut q: Q<(&A, &mut B)>) { for (x, mut y) in &mut q { x.f();\ny.f(); } }"),
    "for, by value": ("B A", "fn go(q: Q<&B>, i: It<&A>) { for x in q { x.f(); }\nfor x in i { x.f(); } }"),
    "for, by the reference it is": ("A B -", "fn go(b: Bag, c: &Bag) { for x in &b { x.f(); }\nfor x in &mut b { x.f(); }\n"
                                          "for x in c { x.f(); } }"),
    "for, an option in a tuple": ("A", "fn go(q: Q<(Option<&A>, &B)>) { for (x, _) in &q { if let Some(x) = x { x.f(); } } }"),
    "for hides an outer name": ("- A", "fn go(x: A, u: Unknown) { for x in u { x.f(); }\nx.f(); }"),
    "an iterator's": ("A B A", "fn go(q: Q<(&A, &B)>, r: Q<&A>) { for (i, (x, y)) in q.iter().skip(1).enumerate() { x.f();\n"
                               "y.f(); }\nq.iter().filter(|(x, _)| x.f()); }"),
    "an iterator's one": ("A B", "fn go(q: Q<&A>, r: Q<&B>) { q.iter().next().unwrap().f();\n"
                                 "for (x, y) in q.iter().zip(&r) { y.f(); } }"),
}


@pytest.mark.parametrize("name", GIVEN_CASES)
def test_a_rust_closure_s_parameter_and_a_for_s_name_are_typed_by_what_gives_them(tmp_path: Path, name: str):
    """T-0215 (bevy's `.with_children(|parent| ..)`, `for (a, mut b) in &query`): a closure's parameter is what the bound
    of the function it is given to says, a `for`'s name the `Item` of what it goes over; unknown, it hides an outer one."""
    expected, code = GIVEN_CASES[name]
    rust = READERS["rust"](Project(tmp_path, {
        "Cargo.toml": CARGO.format(name="a", dependencies=""), "src/lib.rs": GIVEN + code}))
    assert sent_to(rust, GIVEN.count("\n")) == expected.split()


def test_a_rust_static_of_an_outside_type_that_holds_a_hosts_is_left_to_the_name(tmp_path: Path):
    """T-0212 (tokio's `static EXECUTOR: Lazy<ThreadPool>`): once_cell's `Lazy<A>` may deref to `A`, no `Vec<A>`."""
    rust = READERS["rust"](Project(tmp_path, {
        "Cargo.toml": CARGO.format(name="a", dependencies='once_cell = "1"'),
        "src/lib.rs": VALUES + "use once_cell::sync::Lazy;\nstatic X: Lazy<A> = Lazy::new(|| A);\nstatic Y: Vec<A> = vec![];\n"
                               "static Z: Lazy<World> = todo!();\nfn go() { X.f(); Y.f(); Z.f(); }\n"}))
    verdicts = {s["text"]: s["verdict"] for s in rust["sites"] if s["name"] == "f"}
    assert verdicts["X.f"] != "external" and verdicts["Y.f"] == verdicts["Z.f"] == "external"


@pytest.mark.parametrize("body", [
    "x" + ".b()" * 1200 + ".f();", "x" + ".b()" * 205 + ".f();", "let y = " + "(" * 1200 + "x" + ")" * 1200 + "; y.f();",
    "match x { " + " | ".join(["K::S(y)"] * 1200) + " => y.f(), _ => {} }",
    "let " + "(" * 1200 + "y" + ", _)" * 1200 + " = x; y.f();",
    "let y: " + "W<" * 1200 + "A" + ">" * 1200 + " = x; y.f();",
    "use " + "a::{" * 1200 + "b" + "}" * 1200 + ";"],
    ids=["sends", "sends-205", "parentheses", "alternatives", "tuples", "types", "uses"])
def test_a_rust_file_nested_deep_does_not_stop_the_reader(tmp_path: Path, body: str):
    """T-0212: Python has 1000 frames, and a lookup past 200 deep is unknown."""
    rust = READERS["rust"](Project(tmp_path, {
        "Cargo.toml": CARGO.format(name="a", dependencies=""),
        "src/lib.rs": VALUES + "fn go(x: K) { " + body + " }\nfn after(a: A) { a.f(); }\n"}))
    assert ("src_lib_rs_after", "src_lib_rs_a_f") in {(e["source"], e["target"]) for e in rust["links"]}

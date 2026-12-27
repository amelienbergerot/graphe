"""The Rust reader (T-0131): its crates, modules, `use`s and receivers' types, over the generic reader's nodes."""
from __future__ import annotations

from pathlib import Path

import pytest
from test_generic import Project

from graphe.readers import READERS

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

"""The Rust reader (T-0131): its crates, modules, `use`s and receivers' types, over the generic reader's nodes."""
from __future__ import annotations

from pathlib import Path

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

"""The Rust reader (T-0131, ADR 0003's dedicated reader on tokio's proof, T-0179): Rust's nodes and links as the generic
reader makes them (`generic.RUST`), and, before the name decides, a Rust call settled for sure by Rust's own scopes
(`resolve`):

- a module is a file or an inline `mod`, its place in its crate read from the folders (`a/b.rs` and `a/b/mod.rs` are
  `a::b`, under the crate's root: `src/lib.rs`, `src/main.rs`, `src/bin/*.rs`, `tests/*.rs`, `benches/*.rs`,
  `examples/*.rs`, the paths `Cargo.toml` gives, once a `mod b;` declares it), the workspace's crates by their
  `Cargo.toml` names, a dependency on a path of the host by the name it is given (`current = { path = "..",
  package = .. }`, `{ workspace = true }`);
- a name in a module is its items (`fn`, `struct`, `enum`, `union`, `trait`, `type`, an inline `mod`, those a
  macro's `{ .. }` holds at an item's place: `cfg_rt! { .. }`), its `use`s and `pub use`s (a group, an alias, `self`),
  then its glob `use`s, then, first in a path, a crate of the workspace, a crate outside it (std, core, alloc, a
  dependency `Cargo.toml` names) or the prelude (`Box`, `Some`, `drop`, `u32`), which are `external`;
- a path `a::b::f()` from its first name (`crate`, `self`, `super`, `Self`), a turbofish `f::<T>()` as `f()`, a type's
  associated function `T::f()` by its `impl`s, `f` of an `impl` of `T` (an inherent one first), else the default of a
  trait `T` implements, else of a trait a blanket `impl<T: Bound> Tr for T` gives it (`AsyncReadExt` for an
  `AsyncRead`); on a type outside the host, `f` of a host's trait in scope there and implemented for that very type, by
  its whole path (T-0203: `Affine3::from_transpose()`, glam's type), else `external`;
- a send `x.f()` by the type of `x`: `self` (its `impl`'s type), a parameter's or a local's declared type, a local's
  value (`T::new()`, `T { .. }`, a function's or a method's declared return type, `?`, `.unwrap()`, `.expect()`,
  `.await` of an `async fn`, `Arc::new(x)`, an `Option`'s `.take()`, a variant `K::V(x)`, a constant), what a pattern
  takes of a value (below), a struct's field (`self.io`), through `&`, `Box`, `Arc`, `Rc` and `Pin`, std's guards
  (`MutexGuard`), a `dyn Tr` as `Tr`; then by what that type derefs to, and so on, each once (T-0209); a type outside
  the host (std's, a primitive's, an `Option`'s or a `Result`'s own method) is `external`, unless a trait's `impl` in the host for a type outside it has
  the method (`impl Ext for Result<..>`), and so is a send of a name no method of the host bears (mockall's `.once()`
  beside a `fn once`), as a send never reaches a free function.

The names of a pattern (T-0212: a `let`'s, `let .. else`'s, `if let`'s, `while let`'s, a `match` arm's, a typed
parameter's) are typed by the value it is matched to: `Some(x)`, `Ok(x)`, a host's `K::V(x)`, `K::V { a }`, `T(x, ..)`,
`S { a: x }`, a tuple, `x @ ..`, `A(x) | B(x)`, a reference seen through. Each is seen in its arm, its `if` without
the `else`, or its block, and hides an outer one, typed or not. A type parameter is the turbofish's
(`w.resource::<T>()`), if it gives each, else its `impl`'s, by the arguments of the type the send is on, `Self` that
type; `Self::Output` is what the `impl` says.

What a type of the host derefs to is the `Target` of its `impl Deref`, of a `#[derive(Deref)]` (its one field, or the one
marked `#[deref]`), or of an `impl` a `macro_rules!` of its crate writes at an item's place (`rust_macro.py` writes it
out: bevy's `change_detection_impl!(Res<'w, T>, T, Resource);`); a type parameter is the argument the written type gives,
`Assets<Mesh>` for `Res<Assets<Mesh>>`. The type's own `f` wins, and the send is left to the name when it may have one
unseen (`hidden`): std's names (`clone`, `into`), a trait's by a derive, by another trait's bound, by an `impl` of a type
parameter or of a type unknown, any name for a trait outside the host (`Iterator`) or for a macro not written out that may
write an `impl` and names the type, or a type so named, in its arguments or its rules; so too when the `Deref` is unread,
when a trait's `f` is not in scope, for `(*x).f()` on its own `f`, and when the target is an outside type that holds a
host's and may deref to it (`Cow<In>`). A send on such a type itself, once_cell's `static X: Lazy<A>`, is left to the
name when `A` has an `f`, else `external` (T-0212). So is one on a static of `thread_local!`, a `LocalKey`, and on what
`o.ok()` gives, when a trait of the host gives an `Option` or a `Result` an `ok`.
shortcut: an attribute macro's methods on a type or its `impl`, those of another crate's macro called in a function's
body, and those a library gives any type (`tracing`'s `instrument`), are not seen: the target's of the name is taken; to
list them if a host's `callers` are wrong.

A parameter or a local called, `f()`, a closure, is `external` (T-0199): no function of the host.

Anything else (a value of a type parameter in scope, a name left untyped, a method a type gets from a derive or a
macro) is left to the generic reader's name, as before.
shortcut: a type's whole path is resolved, but `Option`, `Result`, `Box`, `Arc`, `Rc` and `Pin` are known by their last
name, a host's alias of them too (`io::Result<T>`); to resolve them if a host's own `Result` or `Arc` is no wrapper.
shortcut: a type parameter is not told by the arguments of a call (`fn f<T>(x: T) -> T`, bevy's `F::Mut` of
`world.entity_mut(e)`), nor by the type its value is given to; to read them if a host's sends miss it.
shortcut: a glob whose own path goes through another glob of its cycle is unknown; to read it if a host's `callers`
miss it.
shortcut: a path `T::f()` on a type outside the host is `external` when the host's `impl` is of a trait outside too
(`Uuid::from(aci)`: the type's crate has its own `From`s, only the argument tells), a blanket one, or names the type by
another path (`Vec`, `std::vec::Vec`, a host's alias), or is one of several in several files; when the trait is a
block's `use`; and when `f` is a common name, or the `impl`'s own `f` calls the `f` of a type of that path, taken for
the type's own though its generic arguments, unread, may make it another `impl`'s (libsignal's
`Option::<String>::convert_from`). A type's own `f` neither tells is taken for the trait's, and two packages two
`Cargo.toml`s rename alike are one; to read the arguments' types if a host's `callers` miss them.
A closure's parameter without a type is what the function it is given to says, by the bound `FnOnce(&mut X)` of its
parameter, or an `Option`'s value (`o.map(|x| ..)`), or an iterator's item; a `for`'s name is the `Item` that the `impl
IntoIterator`, or `Iterator`, of the host gives for what it goes over (T-0215: bevy's `for (a, mut b) in &query`).
shortcut: a `Vec`, a slice, an array and a map give no item, nor does `.map(|x| ..)`, the value of a closure being
unread; a slice's names and `Err(x)`'s have no type, nor has the value of an `if`, a `match` or a block of several
statements; to read them if a host's sends miss it.
shortcut: `#[path = ".."]` and `#[cfg]` are not read: a module so placed is unknown, two items of a name under exclusive
`#[cfg]`s are both candidates (a tie settles nothing). A `macro_rules!` is read at an item's place alone, when its crate
declares one of the name and no `use` may bring another, not one that a macro writes in turn; what it writes is a name,
no node, so a call to it is left to the name; to read them if a host's calls suffer.
"""
from __future__ import annotations

import functools
import os
import posixpath
import re
import tomllib
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from typing import NamedTuple

import tree_sitter

from graphe import generic, rust_macro

# what is outside the host is a str: its path (`glam::Affine3`, `u32`, `std` for `core` and `alloc`), OUTSIDE if
# unknown; a type evaluated (`type_of`) is OUTSIDE whatever its path
OUTSIDE = "outside"
GRAMMAR = generic.RUST.grammars[".rs"][0]
PARSER = tree_sitter.Parser(GRAMMAR)
# the nodes `_read` looks at, the others never reached from Python
EVENTS = tree_sitter.Query(GRAMMAR, """
[(mod_item) (impl_item) (trait_item) (function_item) (function_signature_item) (closure_expression) (block)
 (let_declaration) (use_declaration) (struct_item) (enum_item) (union_item) (type_item) (call_expression)
 (macro_invocation) (macro_definition) (const_item) (static_item) (match_expression) (match_arm) (let_condition)
 (if_expression condition: [(let_condition) (let_chain)]) (while_expression condition: [(let_condition) (let_chain)])]
 @node
""")
COMMENTS = ("line_comment", "block_comment")
# the patterns whose inner ones are given the whole value, a reference seen through
WHOLE = frozenset({
    "mut_pattern", "ref_pattern", "reference_pattern", "captured_pattern", "or_pattern", "match_pattern"})
# those that bind no name, though a name is in them: a constant, a unit variant
UNBOUND = frozenset({
    "scoped_identifier", "type_identifier", "generic_pattern", "range_pattern", "macro_invocation", "const_block"})
STD = frozenset({"std", "core", "alloc", "proc_macro", "test"})
# the prelude's names, and the primitive types a path may start with (`u32::MAX`, `str::from_utf8`)
PRELUDE = frozenset({
    "Box", "Vec", "Option", "Result", "String", "Some", "None", "Ok", "Err", "drop", "Default", "Clone", "Copy",
    "Send", "Sync", "Sized", "Iterator", "IntoIterator", "ToString", "ToOwned", "From", "Into", "TryFrom", "TryInto",
    "AsRef", "AsMut", "Drop", "Fn", "FnMut", "FnOnce", "Extend", "DoubleEndedIterator", "ExactSizeIterator", "Eq",
    "PartialEq", "Ord", "PartialOrd", "FromIterator", "Unpin", "bool", "char", "str", "f32", "f64", "i8", "i16", "i32",
    "i64", "i128", "isize", "u8", "u16", "u32", "u64", "u128", "usize"})
OPTIONAL = frozenset({"Option", "Result"})
MARKERS = frozenset({"Send", "Sync", "Sized", "Unpin"})  # a bound taken as met: an auto trait's
UNWRAP = frozenset({  # with `?`, give an `Option`'s or `Result`'s first argument
    "unwrap", "expect", "unwrap_unchecked", "unwrap_or", "unwrap_or_else", "unwrap_or_default", "insert",
    "get_or_insert", "get_or_insert_with"})
OPTIONAL_SAME = frozenset({  # those that give an `Option` or a `Result` of its type
    "take", "replace", "as_ref", "as_mut", "clone", "cloned", "copied", "filter", "or", "or_else", "xor", "ok", "ok_or",
    "ok_or_else", "map_err", "inspect", "inspect_err"})
# an `Option`'s or a `Result`'s that give its value to a closure -> the closure's place among the arguments (T-0215)
OPTIONAL_GIVEN = {"map": 0, "and_then": 0, "is_some_and": 0, "is_ok_and": 0, "is_none_or": 0, "inspect": 0, "filter": 0,
                  "take_if": 0, "map_or": 1, "map_or_else": 1}
# std's of an `Iterator` (T-0215): those that give one of the same items, one item or none, an item to a closure
ITERATOR_SAME = frozenset({"iter", "into_iter", "by_ref", "filter", "skip", "skip_while", "take", "take_while", "step_by",
                           "chain", "rev", "peekable", "fuse", "cycle", "inspect", "copied", "cloned"})
ITERATOR_ONE = frozenset({"next", "next_back", "last", "nth", "nth_back", "find", "min", "max", "min_by", "max_by",
                          "min_by_key", "max_by_key", "reduce", "peek"})
ITERATOR_GIVEN = frozenset({"map", "for_each", "try_for_each", "filter", "filter_map", "flat_map", "any", "all", "find",
                            "find_map", "position", "rposition", "inspect", "skip_while", "take_while", "map_while",
                            "partition", "min_by_key", "max_by_key", "min_by", "max_by", "reduce"})
REFERENCES = ("&", "&mut")
# what a `macro_rules!` writes for each tuple: `impl<$($name: Tr),*> Tr for ($($name,)*)`, `type Out = ($($name::Out,)*);`
TUPLE_IMPL = re.compile(r"\bimpl\s*<\s*\$\(\s*\$(\w+)\s*:[^()]*\)\s*,?\s*\*\s*,?\s*>\s*([\w:]+)\s+for\s*"
                        r"\(\s*\$\(\s*\$\1\s*,?\s*\)\s*,?\s*\*\s*,?\s*\)([^{]*\{.*?)(?=\bimpl\b|\Z)", re.S)
TUPLE_TYPE = re.compile(r"\btype\s+(\w+)\s*(?:<[^=]*>)?\s*=\s*\(\s*\$\(\s*\$(\w+)::(\w+)\s*(?:(?:::)?\s*<[^()]*>)?\s*,?\s*\)"
                        r"\s*,?\s*\*\s*,?\s*\)\s*;")
# a pointer's own methods, which its pointee's of the same name do not hide (`arc.clone()` is `Arc`'s)
POINTER = {"Box": {"clone", "as_ref", "as_mut", "borrow", "borrow_mut", "into", "leak", "into_raw", "pin", "downcast"},
           "Arc": {"clone", "as_ref", "borrow", "into", "downgrade", "as_ptr", "into_raw", "get_mut", "make_mut",
                   "try_unwrap", "into_inner", "ptr_eq", "strong_count", "weak_count"},
           "Pin": {"as_ref", "as_mut", "get_ref", "get_mut", "get_unchecked_mut", "set", "into_ref", "into_inner",
                   "map_unchecked", "map_unchecked_mut", "project", "project_ref", "clone"}}
POINTER["Rc"] = POINTER["Arc"]
# std's others that deref to their argument, without a method of their own, by their whole path
GUARDS = frozenset({"std::sync::MutexGuard", "std::sync::RwLockReadGuard", "std::sync::RwLockWriteGuard",
                    "std::sync::LazyLock", "std::cell::LazyCell", "std::cell::Ref", "std::cell::RefMut"})
GUARD_NAMES = frozenset(path.rpartition("::")[2] for path in GUARDS)
# the outside types that hold a host's and do not deref to it, by their last name; any other may (`Cow`, a guard)
CONTAINERS = frozenset({
    "Vec", "VecDeque", "HashMap", "HashSet", "BTreeMap", "BTreeSet", "IndexMap", "IndexSet", "BinaryHeap", "LinkedList",
    "SmallVec", "ArrayVec", "Mutex", "RwLock", "RefCell", "Cell", "OnceCell", "OnceLock", "PhantomData", "Weak",
    "Sender", "Receiver", "Iter", "IterMut", "IntoIter", "Range", "Ordering", "Poll"})
# T-0209: what a type that derefs may have of its own unseen. The names std gives any type, by a derive or by itself,
# and `pin_project`'s: never taken for the target's
GIVEN = frozenset({
    "clone", "clone_from", "eq", "ne", "lt", "le", "gt", "ge", "cmp", "partial_cmp", "max", "min", "clamp", "hash",
    "fmt", "to_string", "to_owned", "into", "try_into", "borrow", "borrow_mut", "type_id", "serialize", "project",
    "project_ref", "project_replace"})
# the traits outside the host that give no other method than those and the ones their `impl` writes; any other
# (`Iterator`, `Read`) may give any name
PLAIN = MARKERS | frozenset({
    "Deref", "DerefMut", "Drop", "Debug", "Display", "Default", "Clone", "Copy", "PartialEq", "Eq", "Hash",
    "PartialOrd", "Ord", "From", "Into", "TryFrom", "TryInto", "AsRef", "AsMut", "Borrow", "BorrowMut", "FromStr",
    "FromIterator", "IntoIterator", "Extend", "Index", "IndexMut", "Any", "UnwindSafe", "RefUnwindSafe", "Serialize", "Deserialize",
    "Add", "Sub", "Mul", "Div", "Rem", "Neg", "Not", "BitAnd", "BitOr", "BitXor", "AddAssign", "SubAssign", "MulAssign",
    "DivAssign", "RemAssign", "BitAndAssign", "BitOrAssign", "BitXorAssign"})
# the derives of no other method; another's trait is looked for in the host
DERIVED = frozenset({"Clone", "Copy", "Debug", "Default", "PartialEq", "Eq", "Hash", "PartialOrd", "Ord", "Deref",
                     "DerefMut", "Display", "From", "Into", "Serialize", "Deserialize"})
# a macro's `{ .. }` at an item's place is items of that place, else an expression (T-0112's)
WRAPPED = generic.RUST.wrapped
IMPL = re.compile(r"\b(?:impl|derive|macro_rules)\b")  # by what a macro may give a type a method
TEXTUAL = frozenset({"stringify", "concat", "panic", "todo", "unreachable", "unimplemented", "assert", "assert_eq",
                     "assert_ne", "debug_assert", "debug_assert_eq", "debug_assert_ne", "compile_error", "vec", "matches",
                     "format", "format_args", "write", "writeln", "print", "println", "eprint", "eprintln", "env", "cfg",
                     "thread_local"})  # std's, which write no `impl`


def _bounded(limit: int):
    """For a function of `_read` that calls itself: None `limit` calls deep, a file nesting as it likes and Python having
    1000 frames."""
    def wrap(f):
        deep = 0

        def run(*given):
            nonlocal deep
            if deep >= limit:
                return None
            deep += 1
            try:
                return f(*given)
            finally:
                deep -= 1
        return run
    return wrap


def _text(node) -> str:
    return node.text.decode("utf-8", "replace")


@functools.lru_cache(maxsize=65536)  # a file's paths are the same few names
def _segments(text: str) -> tuple[str, ...] | None:
    """A path's names, its generic arguments dropped (`Vec::<u8>::new` -> `Vec`, `new`); `::a` starts with ""; None
    for a qualified path (`<T as Tr>::f`)."""
    text = re.sub(r"\s+|r#", "", text)
    if text.startswith("<"):
        return None
    while "<" in text:
        shorter = re.sub(r"(?:::)?<[^<>]*>", "", text)
        if shorter == text:
            return None
        text = shorter
    found = tuple(text.split("::"))
    return found if all(re.fullmatch(r"\w+", s) for s in found[1:]) and re.fullmatch(r"\w*", found[0]) else None


class Read(NamedTuple):
    """What a Rust file tells: its items, `use`s, `impl`s, methods, return types, fields, and each call's site (keyed
    as a generic `Use`: line, name, text). A scope is the inline modules' names from the file; a context `ctx` is
    (rel, scope, impl), `impl` an index in `impls` or None. A type (`Ty`) is ("path", names, arguments), ("self",),
    ("generic", name) a type parameter, ("other",) one that is no item of a module (a body's own, a `fn(..)`),
    ("tuple", types), ("ref", "&" or "&mut", Ty) in another's arguments, ("assoc", (Ty, its `&`s, the trait's arguments),
    trait names, name, arguments) `<A as Tr>::Out`, ("bound", a parameter's, its bounds' names, name, arguments)
    `T::Out`, a str (outside) or None (unknown); an expression (`Expr`) is ("type", ctx, Ty),
    ("self", rel, impl), ("outside",), ("call", ctx, names), ("path", ctx, names) a constant, ("fn", rel, line),
    ("method", e, name, ctx), ("star", e), `*e`, ("field", e, name, ctx), ("index", e, i, ctx), ("unwrap", e),
    ("await", e), ("part", e, ctx, names, i) what the pattern `names(..)` or `names { .. }` takes of `e` at `i` (a
    field, or a place, from the end below 0), ("given", e, n, i) what the function called by `e` gives, `i`th, to the
    closure that is its `n`th argument, ("each", e, "&"s) what a `for` takes of `e`, ("zip", a "method", e), or None. A "call" or a "method" ends with its turbofish's types, if any;
    an alias's "type" with its parameters."""
    items: list  # (scope, kind, name, line, an alias's or a constant's Expr, or a type's parameters): kind fn, type,
    # trait, alias, const, mod
    uses: list  # (scope, names, the name it binds or "*")
    impls: list  # (scope, self Expr, trait names or None, its type's last name as written)
    methods: list  # (impl index, or ("trait", scope, name), name, line)
    returns: dict  # (line, name) -> (return Expr, async, its type parameters)
    fields: dict  # (scope, struct name) or (scope, enum name, variant) -> {field: Expr}, a tuple's by "0", "1"
    sites: dict  # (line, name, text) -> ("local",), ("fn", rel, line), ("path", ctx, names), ("send", Expr, name, ctx)
    consts: list  # (impl index, name, Expr) of an `impl`'s constants
    blankets: dict  # `impl<R: AsyncRead> Ext for R`'s index in `impls` -> [each bound's names, None if unread]
    derefs: list  # (self Expr, target Expr, its trait's names): an `impl Deref`'s, a `#[derive(Deref)]`'s
    derives: list  # (scope, type name, [each derive's path as written])
    supers: dict  # (scope, trait name) -> [each supertrait's names, None if unread]
    selfless: set  # the keys of the methods without a `self`, `T::f(x)` and never `x.f()`
    pinned: set  # those of a `self: Pin<..>`, or another type
    macros: dict  # a `macro_rules!`'s name -> [its rules, for each declaration]
    # (scope, impl index or None, the macro's path, its arguments, the types its items declare or extend if it is read as
    # items, whether at an item's place) of each one a type's method may come from
    invoked: list
    # an `impl`'s index, or a trait's (scope, name) -> {name: (Ty, its own type parameters)} of its `type Out = ..;`
    outputs: dict
    # a trait's `impl`'s index -> (the `&`s before its type, the text of each argument of the trait, None for one of the
    # `impl`'s own parameters): `impl Tr<u8> for &A` is neither `impl Tr<u8> for A` nor `impl Tr<u16> for &A`
    heads: dict
    declares: dict  # (scope, trait name) -> the names of its associated types
    tuples: list  # (scope, trait names, {name: the parts' own}) of an `impl` that a macro writes for each tuple
    # a callable's key -> (whether it takes `self`, {an argument's place: (ctx, the types of a `Fn(A, B)` it is bound by)})
    takes: dict


BARRIER = "\0"  # a function's frame: no enclosing local is seen through it


def _read(rel: str, source: bytes, into: Read | None = None, inside: tuple = (), above: int = 0) -> Read:
    """What a file tells; `into`, what a macro wrote in it, in its module `inside`, `above` lines from its start."""
    read = into or Read([], [], [], [], {}, {}, {}, [], {}, [], [], {}, set(), set(), {}, [], {}, {}, {}, [], {})
    items, uses, impls, methods, returns, fields, sites, consts, blankets = read[:9]
    scope: list[str] = list(inside)
    containers: list[tuple] = [("module",)]  # the innermost item's place: module, impl, trait or fn
    impl_now: list[int | None] = []
    generics: list[tuple[str, ...]] = []
    assigned: list[dict] = []  # the innermost `impl`'s `type Output = ..;`: name -> Ty
    asked: list = []  # the innermost `match`'s value
    within: list[str] = [""]  # the macro read
    # locals: name -> ("local", Expr), ("const", Expr), ("use", names), ("item", (line, name)), ("type",) a body's own
    frames: list[dict] = []
    places: dict[tuple, tuple] = {}  # each ctx once: thousands of sites hold it, sent from a process to another

    def ctx() -> tuple:
        place = rel, tuple(scope), impl_now[-1] if impl_now else None
        return places.setdefault(place, place)

    def own_generics(node) -> tuple[str, ...]:
        """A declaration's type and const parameters, in their order."""
        found = node.child_by_field_name("type_parameters")
        return tuple(_text(n) for p in (found.named_children if found is not None else [])
                     for n in ([p] if p.type == "type_identifier" else [p.child_by_field_name("name")])
                     if n is not None and n.type in ("type_identifier", "identifier"))

    @_bounded(100)
    def typed(node, within: bool = False):
        """A type's Ty, its `&`s dropped but `within` another."""
        if node is None:
            return None
        t = node.type
        if t == "reference_type":
            of = typed(node.child_by_field_name("type"), within)
            return ("ref", mark(node), of) if within and isinstance(of, tuple) else of
        if t == "primitive_type":
            return _text(node)
        if t in ("array_type", "pointer_type", "unit_type"):
            return OUTSIDE
        if t == "dynamic_type":  # its trait's: a send goes to the trait's own `f`
            return typed(node.child_by_field_name("trait"))
        if t == "function_type":
            return ("other",)
        if t == "tuple_type":
            return "tuple", tuple(typed(c, True) for c in node.named_children if c.type not in COMMENTS)
        arguments = ()
        if t == "generic_type":
            arguments = given(node)
            node, t = node.child_by_field_name("type"), node.child_by_field_name("type").type
        if t not in ("type_identifier", "scoped_type_identifier", "identifier", "scoped_identifier"):
            return None
        if of := qualified(node):
            return "assoc", *of, arguments
        names = _segments(_text(node))
        if names is None or names == ("_",):
            return None
        if names[0] == "Self" and len(names) == 2 and assigned and names[1] in assigned[-1]:  # `-> Self::Output`
            return assigned[-1][names[1]]
        if any(names[0] in g for g in generics):
            return ("generic", names[0]) if len(names) == 1 else \
                ("bound", ("generic", names[0]), bounds_of(node, names[0]), names[1], arguments) if len(names) == 2 else None
        if names == ("Self",):
            return ("self",)
        bound = lookup(names[0]) if frames else None
        if bound and bound[0] == "type":
            return ("other",)
        if globbed() and not (bound and bound[0] == "use"):
            return None
        return "path", expand(names), arguments

    def qualified(node) -> tuple | None:
        """Of a path `<A as Tr>::x` (T-0216): `A`'s Ty, its `&`s and `Tr`'s arguments, `Tr`'s names, `x`."""
        of = node.child_by_field_name("path")
        of = of.named_children[0] if of is not None and of.type == "bracketed_type" else None
        trait = _segments(_text(of.child_by_field_name("alias"))) if of is not None and of.type == "qualified_type" else ()
        if not trait or globbed():
            return None
        on = of.child_by_field_name("type")
        return (typed(on), references(on), written_arguments(of.child_by_field_name("alias"))), expand(trait), \
            _text(node.child_by_field_name("name"))

    def written_arguments(trait, own: tuple = ()) -> tuple:
        """The text of a trait's arguments, lifetimes aside, None for one of `own`."""
        found = trait.child_by_field_name("type_arguments")
        texts = [re.sub(r"'\w+\s*,?|\s", "", _text(n)) for n in (found.named_children if found is not None else [])
                 if n.type != "lifetime"]
        return tuple(None if text in own else text for text in texts)

    def mark(node) -> str:
        return REFERENCES[any(c.type == "mutable_specifier" for c in node.children)]

    def references(node) -> str:
        """The `&`s and `&mut`s before a type or a value, those of `Self` in an `impl` for `&T` too."""
        marks = ""
        while node.type in ("reference_type", "reference_expression"):
            marks += mark(node)
            node = node.child_by_field_name("type") or node.child_by_field_name("value")
        return marks + (read.heads.get(impl_now[-1], ("",))[0] if impl_now and _text(node) == "Self" else "")

    def bounds_of(node, parameter: str) -> tuple:
        """The bounds of a type parameter in scope at a node, of the innermost item that declares it."""
        while node is not None and parameter not in own_generics(node):
            node = node.parent
        return tuple(b for b in bounds(node, parameter) if b) if node is not None else ()

    def given(node) -> tuple:
        """The types between a node's `<..>`, lifetimes aside."""
        found = node.child_by_field_name("type_arguments")
        return tuple(typed(c, True) for c in (found.named_children if found is not None else [])
                     if c.type not in ("lifetime", *COMMENTS))

    def lookup(name: str):
        """A name's binding: past a function's own frame, a nested `fn` sees its blocks' items and uses, no local."""
        crossed = False
        for frame in reversed(frames):
            if name in frame and not (crossed and frame[name][0] == "local"):
                return frame[name]
            crossed = crossed or BARRIER in frame
        return None

    def globbed() -> bool:
        """A block's glob `use` in sight: any path's first name may be its.
        shortcut: the glob's module is not read, so the paths and types after it are unknown (libsignal's 55 sends
        on a closure's `chat: Auth<_>` after `use test_cases::*;`); to read it as a module's glob is if a host's
        tests suffer."""
        return any(BARRIER + "*" in f for f in frames)

    def expand(names: tuple[str, ...]) -> tuple[str, ...]:
        """A path whose first name a block's `use` binds, from that `use`'s path."""
        bound = lookup(names[0]) if frames else None
        return bound[1] + names[1:] if bound and bound[0] == "use" else names

    @_bounded(200)
    def value(node):
        t = node.type
        if t == "identifier":
            bound = lookup(_text(node))
            if bound and bound[0] != "use":
                return bound[1] if bound[0] in ("local", "const") else None
        if t in ("identifier", "scoped_identifier"):  # a constant, a unit struct, a unit variant
            at = path(node)
            return at if at and at[0] == "path" else None
        if t == "self":
            bound = lookup("self")
            return bound[1] if bound else None
        if t == "unary_expression" and node.children[0].type != "*":
            return None
        if t in ("reference_expression", "parenthesized_expression", "unary_expression", "type_cast_expression"):
            if t == "type_cast_expression":
                return "type", ctx(), typed(node.child_by_field_name("type"))
            inner = node.child_by_field_name("value") or (node.named_children[-1] if node.named_children else None)
            e = value(inner) if inner is not None else None
            # `*self` is the type itself, by its reference, and `**self` what it derefs to
            return ("star", e) if t == "unary_expression" and e is not None and (
                e[0] != "self" or inner.type == t) else e
        if t == "field_expression":
            field = node.child_by_field_name("field")
            on = value(node.child_by_field_name("value"))
            if field.type == "integer_literal":
                return "index", on, int(_text(field)), ctx()
            return "field", on, _text(field), ctx()
        if t == "try_expression":
            return "unwrap", value(node.named_children[0])
        if t == "await_expression":
            return "await", value(node.named_children[0])
        if t == "struct_expression":
            return "type", ctx(), typed(node.child_by_field_name("name"))
        if t in ("string_literal", "raw_string_literal", "integer_literal", "float_literal", "boolean_literal",
                 "char_literal", "array_expression", "tuple_expression", "unit_expression", "range_expression"):
            return ("outside",)
        if t in ("unsafe_block", "block"):  # of one expression: a name it binds would be unseen here
            held = [c for c in node.named_children if c.type not in COMMENTS]
            return value(held[0]) if len(held) == 1 else None
        if t == "call_expression":
            function, turbofish = node.child_by_field_name("function"), ()
            if function.type == "generic_function":
                turbofish = (given(function),)
                function = function.child_by_field_name("function")
            if function.type == "field_expression":
                sent = "method", value(function.child_by_field_name("value")), _text(function.child_by_field_name(
                    "field")), ctx(), *turbofish
                with_ = node.child_by_field_name("arguments").named_children if sent[2] == "zip" else ()
                return ("zip", sent, value(with_[0]), references(with_[0])) if len(with_) == 1 else sent
            names = _segments(_text(function)) if function.type == "scoped_identifier" else None
            arguments = node.child_by_field_name("arguments").named_children
            if names and len(names) >= 2 and names[-2] in POINTER and names[-1] == "new" and len(arguments) == 1:
                return "wrap", names[-2], value(arguments[0])  # `Arc::new(x)`
            site = bare(_text(function)) if function.type == "identifier" else path(function) \
                if function.type == "scoped_identifier" else None
            return None if site is None or site[0] in ("local", "value") else site if site[0] == "fn" else \
                ("of" if site[0] == "of" else "call", *site[1:], *turbofish)
        return None

    def matched(node):
        """`value`, of what a pattern is matched to: the values of a `(a, b)` written there apart."""
        if node is not None and node.type == "tuple_expression":
            return "tuple", tuple(value(c) for c in node.named_children if c.type not in COMMENTS)
        return node and value(node)

    def bare(name: str) -> tuple:
        bound = lookup(name) if frames else None
        if bound is None:
            return ("local",) if globbed() else ("path", ctx(), (name,))
        if bound[0] == "item":
            return "fn", rel, bound[1]
        return ("path", ctx(), bound[1]) if bound[0] == "use" else ("value",)

    def path(node) -> tuple | None:
        if of := qualified(node):
            return "of", ctx(), *of
        names = _segments(_text(node))
        if not names:
            return None
        bound = lookup(names[0]) if frames else None
        if bound and bound[0] == "type" or globbed() and not (bound and bound[0] == "use") or any(
                names[0] in g for g in generics):
            return ("local",)  # a body's own type, a glob's name or a type parameter
        return "path", ctx(), expand(names)

    @_bounded(200)
    def bind(pattern, e) -> None:
        """A pattern's names in the innermost frame, each its Expr, None where unread: it hides an outer one all the
        same. A constant or a unit variant (`None`, `MAX`), which binds nothing, is taken for a name: it is of the type
        of the value it is compared to."""
        if not frames or pattern is None:
            return
        t = pattern.type
        if t in UNBOUND:
            return
        if e and e[0] == "tuple" and t != "tuple_pattern" and t not in WHOLE:
            e = ("outside",)
        if t in ("identifier", "shorthand_field_identifier"):
            frames[-1][_text(pattern)] = ("local", e)
            return
        of = pattern.child_by_field_name("type")
        # not a `match` arm's guard: `Some(e) if g(e)` binds no `g`
        guard = pattern.child_by_field_name("condition") if t == "match_pattern" else None
        held = [c for c in pattern.children if (c.is_named or c.type == "_") and c not in (of, guard) and
                c.type not in ("mutable_specifier", *COMMENTS)]
        whole = t in WHOLE or t == "tuple_pattern" and not any(c.type == "," for c in pattern.children)  # `(x)`
        if t == "struct_pattern":
            at = path(of)
            for p in held:
                name = p.child_by_field_name("name")
                bind(p.child_by_field_name("pattern") or name,
                     ("part", e, at[1], at[2], _text(name)) if name is not None and at and at[0] == "path" else None)
            return
        at = path(of) if t == "tuple_struct_pattern" else None
        rest = next((i for i, p in enumerate(held) if p.type == "remaining_field_pattern"), len(held))
        for i, p in enumerate(held):
            n = i if i < rest else i - len(held)  # after a `..`, from the end
            if whole:
                bind(p, e)
            elif t == "tuple_pattern":
                bind(p, e and (("index", e, n, ctx()) if e[0] != "tuple" else
                               e[1][n] if -len(e[1]) <= n < len(e[1]) else None))
            elif at and at[0] == "path":
                std = at[2][-1] in ("Some", "Ok", "Err") and at[2][-2:-1] in ((), ("Option",), ("Result",))
                bind(p, ("part", e, at[1], at[2], n) if not std else
                     ("unwrap", e) if e and at[2][-1] != "Err" else None)
            else:
                bind(p, None)

    @_bounded(200)
    def use_tree(node, prefix: tuple, out: list) -> None:
        t = node.type
        if t == "use_as_clause":
            names = _segments(_text(node.child_by_field_name("path")))
            alias = _text(node.child_by_field_name("alias"))
            if names:
                out.append((prefix + names, alias))
        elif t == "use_wildcard":
            inner = next((c for c in node.named_children), None)
            names = _segments(_text(inner)) if inner is not None else ()
            if names is not None:
                out.append((prefix + names, "*"))
        elif t in ("scoped_use_list", "use_list"):
            p = node.child_by_field_name("path") if t == "scoped_use_list" else None
            names = _segments(_text(p)) if p is not None else ()
            listed = node.child_by_field_name("list") if t == "scoped_use_list" else node
            for c in listed.named_children if names is not None and listed is not None else []:
                use_tree(c, prefix + names, out)
        else:
            names = _segments(_text(node))
            if names and names[-1] == "self":
                names = names[:-1]
            names = prefix + (names or ())
            if names and names[-1] not in ("crate", "super", "self", ""):
                out.append((names, names[-1]))

    def bounds(node, parameter: str) -> list:
        """A type parameter's trait bounds, `?Sized` and lifetimes aside: in its list and its `where` clause."""
        return [_segments(_text(b)) for b in bound_by(node, parameter) if b.type not in ("removed_trait_bound", "lifetime")]

    def bound_by(node, parameter: str) -> list:
        found = []
        listed = node.child_by_field_name("type_parameters")
        for p in listed.named_children if listed is not None else []:
            if p.type == "type_parameter" and _text(p.child_by_field_name("name")) == parameter:
                found.append(p.child_by_field_name("bounds"))
        clause = next((c for c in node.named_children if c.type == "where_clause"), None)
        for p in clause.named_children if clause is not None else []:
            left = p.child_by_field_name("left")
            if left is not None and _text(left) == parameter:
                found.append(p.child_by_field_name("bounds"))
        return [b for f in found if f is not None for b in f.named_children]

    def called_with(node, ty, deep: int = 0) -> tuple | None:
        """The types a parameter of the type `ty`, of the function `node`, is called with (T-0215): `impl FnOnce(&mut X)`,
        `&dyn Fn(X)`, `fn(X)`, or a type parameter so bound, the function's or its `impl`'s."""
        if ty is None or deep > 5:
            return None
        if ty.type == "function_type":
            return tuple(typed(p.child_by_field_name("type") if p.type == "parameter" else p)
                         for p in ty.child_by_field_name("parameters").named_children if p.type not in COMMENTS)
        within = ty.named_children if ty.type in (
            "abstract_type", "dynamic_type", "bounded_type", "higher_ranked_trait_bound", "reference_type") else []
        if ty.type == "type_identifier" and deep < 2 and any(_text(ty) in g for g in generics):
            holder = node.parent.parent if node.parent is not None else None
            within = bound_by(node, _text(ty)) or (bound_by(holder, _text(ty)) if holder is not None else [])
        return next((found for c in within if (found := called_with(node, c, deep + 1)) is not None), None)

    def derive(node, name: str) -> None:
        """A type's derives, and what `#[derive(Deref)]` derefs to: its one field, or the one marked `#[deref]`."""
        attributes, before = [], node.prev_named_sibling
        while before is not None and before.type in ("attribute_item", "line_comment", "block_comment"):
            attributes += [re.sub(r"\s+", "", _text(before))] if before.type == "attribute_item" else []
            before = before.prev_named_sibling
        names = [n for a in attributes for d in re.findall(r"\bderive\(([^()]*)\)", a) for n in d.split(",") if n]
        if names:
            read.derives.append((tuple(scope), name, names))
        if not any(n.rsplit("::", 1)[-1] == "Deref" for n in names):
            return
        held, marks = [], []  # (a field's type, its `#[deref..]`)
        body = node.child_by_field_name("body")
        for f in body.named_children if body is not None and node.type == "struct_item" else []:
            if f.type == "attribute_item":
                marks += re.findall(r"^#\[(deref\b.*)\]$", re.sub(r"\s+", "", _text(f)))
            elif f.type not in ("visibility_modifier", "line_comment", "block_comment"):
                held.append((f.child_by_field_name("type") if f.type == "field_declaration" else f, marks))
                marks = []
        marked = [h for h in held if h[1]] or held
        # `#[deref(forward)]`, derive_more's, derefs to what the field derefs to: unread
        plain = len(marked) == 1 and marked[0][1] in ([], ["deref"]) and not any(
            a.startswith("#[deref") for a in attributes)
        own = tuple(("generic", name) for name in own_generics(node))
        read.derefs.append((("type", ctx(), ("path", (name,), own)),
                            ("type", ctx(), typed(marked[0][0]) if plain else None), None))

    def declare(frame: dict, children, rows: int) -> None:
        """A block's items, seen in all of it: a `fn` by its key, as an item's, a type as the body's own."""
        for c in children:
            n = c.child_by_field_name("name")
            if c.type == "function_item":
                frame[_text(n)] = ("item", (n.start_point[0] + 1 + rows, _text(n)))
            elif c.type in ("struct_item", "enum_item", "union_item", "type_item") and n is not None:
                frame[_text(n)] = ("type",)

    def item_place() -> bool:
        return containers[-1][0] in ("module", "impl", "trait")

    def walk(starts: list, src: bytes, rows: int, depth: int) -> None:
        found = [n for s in starts for n in tree_sitter.QueryCursor(EVENTS).captures(s).get("node", [])]
        pending = []  # (end, exit), the innermost last
        for node in sorted(found, key=lambda n: (n.start_byte, -n.end_byte)):
            while pending and pending[-1][0] <= node.start_byte:
                pending.pop()[1]()
            exits = []
            event(node, src, rows, depth, exits)
            # the names of an `if let` are not its `else`'s
            end = (node.type == "if_expression" and node.child_by_field_name("consequence") or node).end_byte
            pending += [(end, e) for e in exits]
        while pending:
            pending.pop()[1]()

    def event(node, src: bytes, rows: int, depth: int, exits: list) -> None:
        t = node.type
        def line(n) -> int:
            return n.start_point[0] + 1 + rows

        if t == "mod_item":
            name = _text(node.child_by_field_name("name"))
            if node.child_by_field_name("body") is None:  # `mod x;`: its file's
                items.append((tuple(scope), "file", name, line(node), None))
                return
            items.append((tuple(scope), "mod", name, line(node), None))
            scope.append(name)
            containers.append(("module",))
            exits.extend([scope.pop, containers.pop])
        elif t == "impl_item":
            generics.append(own_generics(node))
            trait = node.child_by_field_name("trait")
            on = node.child_by_field_name("type")
            if trait is not None and on is not None and on.type == "type_identifier" and _text(on) in generics[-1]:
                blankets[len(impls)] = bounds(node, _text(on))
            written = on  # its last name as the generic reader names its class: a block's `use X as Y` unexpanded
            while written is not None and written.type in ("reference_type", "generic_type"):
                written = written.child_by_field_name("type")
            impls.append((tuple(scope), ("type", ctx(), typed(on)), _segments(_text(trait)) if trait is not None else None,
                          _text(written).rsplit("::", 1)[-1] if written is not None and into is None else None))
            if trait is not None and on is not None:
                read.heads[len(impls) - 1] = references(on), written_arguments(trait, generics[-1])
            impl_now.append(len(impls) - 1)
            containers.append(("impl", len(impls) - 1))
            assigned.append({})
            body = node.child_by_field_name("body")
            for c in body.named_children if trait is not None and body is not None else []:
                if c.type == "type_item":
                    generics.append(own_generics(c))
                    out = _text(c.child_by_field_name("name"))
                    assigned[-1][out] = typed(c.child_by_field_name("type"), True)
                    read.outputs.setdefault(len(impls) - 1, {})[out] = assigned[-1][out], generics[-1]
                    generics.pop()
            if trait is not None and _text(trait).rsplit("::", 1)[-1] == "Deref":
                read.derefs.append((impls[-1][1], ("type", ctx(), assigned[-1].get("Target")), impls[-1][2]))
            exits.extend([generics.pop, impl_now.pop, containers.pop, assigned.pop])
        elif t == "trait_item":
            name = _text(node.child_by_field_name("name"))
            if item_place():
                items.append((tuple(scope), "trait", name, line(node.child_by_field_name("name")), None))
                listed = node.child_by_field_name("bounds")
                read.supers[tuple(scope), name] = [_segments(_text(b)) for b in (
                    listed.named_children if listed is not None else []) if b.type != "lifetime"]
                read.declares[tuple(scope), name] = {_text(c.child_by_field_name("name")) for c in node.child_by_field_name(
                    "body").named_children if c.type in ("associated_type", "type_item")}
            generics.append(own_generics(node))
            impl_now.append(None)
            containers.append(("trait", name))
            assigned.append({})
            exits.extend([generics.pop, impl_now.pop, containers.pop, assigned.pop])
        elif t in ("function_item", "function_signature_item"):
            name_node = node.child_by_field_name("name")
            name = _text(name_node)
            at = (line(name_node), name)  # a callable's key: two may start on one line (`fn a() {} fn b() {}`)
            place = containers[-1]
            if place[0] == "module":
                items.append((tuple(scope), "fn", name, at, None))
            elif place[0] == "impl":
                methods.append((place[1], name, at))
            elif place[0] == "trait":
                methods.append((("trait", tuple(scope), place[1]), name, at))
            listed = node.child_by_field_name("parameters")
            if place[0] in ("impl", "trait") and not any(p.type == "self_parameter" or p.type == "parameter" and _text(
                    p.child_by_field_name("pattern")) == "self" for p in listed.named_children):
                read.selfless.add(at)
            if any(p.type == "parameter" and _text(p.child_by_field_name("pattern")) == "self" for p in
                   listed.named_children):
                read.pinned.add(at)
            generics.append(own_generics(node))
            modifiers = next((c for c in node.children if c.type == "function_modifiers"), None)
            returns[at] = (("type", ctx(), typed(node.child_by_field_name("return_type"))),
                           modifiers is not None and b"async" in modifiers.text, generics[-1])
            given = [p for p in listed.named_children if p.type not in ("self_parameter", *COMMENTS)]
            taken = {n: (ctx(), types) for n, p in enumerate(given)
                     if (types := called_with(node, p.child_by_field_name("type"))) is not None}
            if taken:
                read.takes[at] = any(p.type == "self_parameter" for p in listed.named_children), taken
            if t == "function_signature_item":
                generics.pop()
                return
            frame = {BARRIER: True}
            frames.append(frame)
            containers.append(("fn",))
            parameters = node.child_by_field_name("parameters")
            for p in parameters.named_children if parameters is not None else []:
                if p.type == "self_parameter":
                    frame["self"] = ("local", ("self", rel, impl_now[-1]) if impl_now else None)
                elif p.type == "parameter":
                    pattern = p.child_by_field_name("pattern")
                    bind(pattern, ("type", ctx(), typed(p.child_by_field_name("type"))))
            exits.extend([generics.pop, frames.pop, containers.pop])
        elif t == "closure_expression":
            frames.append({})
            parameters = node.child_by_field_name("parameters")
            by, place = value(node.parent.parent) if node.parent.type == "arguments" else None, 0
            if by and by[0] in ("method", "fn", "call", "of"):
                place = [c.id for c in node.parent.named_children if c.type not in COMMENTS].index(node.id)
            else:
                by = None
            for i, p in enumerate(c for c in parameters.children if c.type == "_" or c.is_named and c.type not in COMMENTS):
                if p.type == "parameter" and p.child_by_field_name("type") is not None:
                    bind(p.child_by_field_name("pattern"), ("type", ctx(), typed(p.child_by_field_name("type"))))
                else:
                    bind(p, by and ("given", by, place, i))
            exits.append(frames.pop)
        elif t == "block":
            frame = {}
            declare(frame, node.named_children, rows)
            frames.append(frame)
            if node.parent is not None and node.parent.type == "for_expression":
                over = node.parent.child_by_field_name("value")
                bind(node.parent.child_by_field_name("pattern"), ("each", value(over), references(over)))
            exits.append(frames.pop)
        elif t == "let_declaration" and frames:
            declared = node.child_by_field_name("type")
            e = ("type", ctx(), typed(declared)) if declared is not None else matched(node.child_by_field_name("value"))
            pattern = node.child_by_field_name("pattern")
            exits.append(lambda: bind(pattern, e))  # once its value is read: `let x = x.f();`
        elif t == "match_expression" and frames:
            asked.append(matched(node.child_by_field_name("value")))
            exits.append(asked.pop)
        elif t == "match_arm" and asked:
            frames.append({})
            bind(node.child_by_field_name("pattern"), asked[-1])
            exits.append(frames.pop)
        elif t in ("if_expression", "while_expression") and frames:  # an `if let`'s
            frames.append({})
            exits.append(frames.pop)
        elif t == "let_condition" and frames:  # once its value is read: `if let Some(f) = f(x)`
            on = matched(node.child_by_field_name("value"))
            exits.append(lambda: bind(node.child_by_field_name("pattern"), on))
        elif t in ("const_item", "static_item"):
            # `thread_local! { static X: A = ..; }`: `X` is a `LocalKey<A>`
            e = None if within[-1].endswith("_local") else ("type", ctx(), typed(node.child_by_field_name("type")))
            name = _text(node.child_by_field_name("name"))
            if containers[-1][0] == "module":
                items.append((tuple(scope), "const", name, line(node), e))
            elif containers[-1][0] == "impl":
                consts.append((impl_now[-1], name, e))
            elif containers[-1][0] == "fn":
                frames[-1][name] = ("const", e)
        elif t == "use_declaration":
            out = []
            use_tree(node.child_by_field_name("argument"), (), out)
            if item_place():
                uses.extend((tuple(scope), names, binding) for names, binding in out)
            elif frames:
                for names, binding in out:
                    frames[-1][binding if binding != "*" else BARRIER + "*"] = ("use", names)
        elif t in ("struct_item", "enum_item", "union_item", "type_item"):
            if t == "type_item" and containers[-1][0] == "trait":  # a trait's default
                generics.append(own_generics(node))
                read.outputs.setdefault((tuple(scope), containers[-1][1]), {})[
                    _text(node.child_by_field_name("name"))] = typed(node.child_by_field_name("type"), True), generics.pop()
            if containers[-1][0] != "module":  # a body's own, or an `impl`'s `type Output = ..;`
                return
            name_node = node.child_by_field_name("name")
            name = _text(name_node)
            generics.append(own_generics(node))
            if t == "type_item":
                items.append((tuple(scope), "alias", name, line(name_node),
                              ("type", ctx(), typed(node.child_by_field_name("type")), generics[-1])))
            else:
                items.append((tuple(scope), "type", name, line(name_node), generics[-1]))
                derive(node, name)
                body = node.child_by_field_name("body")
                held = [((tuple(scope), name), body)] if t != "enum_item" else [
                    ((tuple(scope), name, _text(c.child_by_field_name("name"))), c.child_by_field_name("body"))
                    for c in (body.named_children if body is not None else []) if c.type == "enum_variant"]
                for key, body in held:
                    own = {}
                    for f in body.named_children if body is not None else []:
                        if f.type == "field_declaration":
                            own[_text(f.child_by_field_name("name"))] = ("type", ctx(),
                                                                           typed(f.child_by_field_name("type")))
                        elif body.type == "ordered_field_declaration_list" and f.type not in (
                                "attribute_item", "visibility_modifier", *COMMENTS):
                            own[str(len(own))] = ("type", ctx(), typed(f))
                    twin = fields.get(key, {})  # declared twice, under `#[cfg]`s
                    fields[key] = twin | {n: f if twin.get(n, f) == f else None for n, f in own.items()}
            generics.pop()
        elif t == "call_expression":
            function = node.child_by_field_name("function")
            if function.type == "generic_function":  # `f::<T>()`
                function = function.child_by_field_name("function")
            if function.type == "identifier":
                name, site = function, bare(_text(function))
            elif function.type == "scoped_identifier":
                name, site = function.child_by_field_name("name"), path(function)
            elif function.type == "field_expression" and function.child_by_field_name("field").type == \
                    "field_identifier":
                name = function.child_by_field_name("field")
                site = "send", value(function.child_by_field_name("value")), _text(name), ctx()
            else:
                return
            text = re.sub(r"\s+", "", src[node.start_byte:name.end_byte].decode("utf-8", "replace"))[:generic.TEXT]
            key = (line(name), _text(name), text)
            sites[key] = site if sites.get(key, site) == site else None  # two of one key: unknown
        elif t == "macro_definition":
            read.macros.setdefault(_text(node.child_by_field_name("name")), []).append(
                [(_text(r.child_by_field_name("left")), _text(r.child_by_field_name("right")))
                 for r in node.named_children if r.type == "macro_rule"])
            read.tuples.extend((tuple(scope), _segments(trait), {
                out: of for out, part, of in TUPLE_TYPE.findall(body) if part == name})
                for name, trait, body in TUPLE_IMPL.findall(_text(node)))
        # shortcut: a macro inside a macro read 3 deep, as the generic reader (T-0112); deeper if a host's suffer
        elif t == "macro_invocation" and depth < 3:
            macro = node.child_by_field_name("macro")
            tokens = next((c for c in node.named_children if c.type == "token_tree"), None)
            name = _text(macro).rsplit("::", 1)[-1]
            if tokens is None or name in generic.RUST.templates:
                return
            place = containers[-1][0]
            holder = node.parent.parent if node.parent.type == "expression_statement" else node.parent
            placed = place != "trait" and (place == "impl" or name not in TEXTUAL) and holder is not None and \
                holder.type in ("source_file", "declaration_list", "block")  # not `#[doc = concat!(..)]`
            unread = placed and (tuple(scope), impl_now[-1] if place == "impl" else None,
                                 tuple(re.sub(r"\s+", "", _text(macro)).split("::")), _text(tokens))
            before, after = WRAPPED
            sub = before + tokens.text + after
            tree = PARSER.parse(sub).root_node
            if tree.has_error:
                if placed:
                    read.invoked.append((*unread, None, place != "fn"))
                return
            # the wrapper: fn > block > let > its value, the macro's arguments
            let = tree.named_children[0].child_by_field_name("body").named_children[0]
            argument = let.child_by_field_name("value")
            of_items = argument.type == "block" and any(
                c.type.endswith(("_item", "_declaration")) for c in argument.named_children)
            before = len(items), len(impls)
            starts = argument.named_children if item_place() and argument.type == "block" else [argument]
            if frames and argument.type == "block" and not item_place():  # `cfg_x! { fn g() {} } g();`
                declare(frames[-1], argument.named_children, rows + tokens.start_point[0])
            within.append(name)
            walk(starts, sub, rows + tokens.start_point[0], depth + 1)
            within.pop()
            if placed and not (of_items and place == "impl"):
                held = frozenset([i[2] for i in items[before[0]:] if i[1] == "type"] + [
                    ty[1][-1] for _, (*_, ty), *_ in impls[before[1]:] if isinstance(ty, tuple) and ty[0] == "path"])
                read.invoked.append((*unread, held if of_items else None, place != "fn"))

    walk([PARSER.parse(source).root_node], source, above, 0)
    return read


def _read_file(root, rel: str) -> Read:
    return _read(rel, (root / rel).read_bytes())


class Crate(NamedTuple):
    folder: str  # its `Cargo.toml`'s, "" at the host's root
    name: str | None  # its library's, `-` read `_`
    library: str | None  # its library's root file
    roots: frozenset[str]  # its crates' root files: the library, the binaries, tests, benches, examples
    outside: frozenset[str]  # the crates outside the host it may name: std's and its dependencies'
    paths: dict[str, str]  # a dependency on a crate of the host (`path = ".."`), renamed or not -> its folder


def _crates(project, rels: set[str]) -> list[Crate]:
    """The packages of the host's `Cargo.toml`s; a workspace's own without `[package]` is none."""
    read = []
    for path in project.files("Cargo.toml"):
        if path.name != "Cargo.toml":
            continue
        try:
            data = tomllib.loads(path.read_text(encoding="utf-8"))
        except (tomllib.TOMLDecodeError, UnicodeDecodeError):  # shortcut: its crate unknown, its paths left to
            continue  # the name, unnamed on stderr; to name it if a host's `Cargo.toml` fails
        folder = path.parent.relative_to(project.root).as_posix()
        read.append(("" if folder == "." else folder, data))

    def at(folder: str, p: str) -> str:
        """A path a `Cargo.toml` of `folder` gives, from the host's root ("" for the root itself)."""
        found = posixpath.normpath(posixpath.join(folder, p))
        return "" if found == "." else found

    # a workspace's `[workspace.dependencies]` of a path, which a member's `{ workspace = true }` names
    shared = {name: at(folder, d["path"]) for folder, data in read
              for name, d in ((data.get("workspace") or {}).get("dependencies") or {}).items()
              if isinstance(d, dict) and isinstance(d.get("path"), str)}
    # a `[patch.crates-io]` of a path: a registry dependency of that name is the host's (tokio's own crates)
    patched = {name: at(folder, d["path"]) for folder, data in read
               for table in (data.get("patch") or {}).values() if isinstance(table, dict)
               for name, d in table.items() if isinstance(d, dict) and isinstance(d.get("path"), str)}
    found = []
    for folder, data in read:
        package = data.get("package")
        if not isinstance(package, dict) or not isinstance(package.get("name"), str):
            continue
        here = functools.partial(at, folder)

        lib = data.get("lib") if isinstance(data.get("lib"), dict) else {}
        library = here(lib.get("path", "src/lib.rs"))
        roots = {library, here("src/main.rs"), here("build.rs")}
        for rel in rels:
            inner = rel[len(folder) + 1:] if folder else rel
            if rel.startswith(f"{folder}/" if folder else "") and re.fullmatch(
                    r"(?:src/bin|tests|benches|examples)/[^/]+\.rs|(?:src/bin|examples)/[^/]+/main\.rs", inner):
                roots.add(rel)
        for kind in ("bin", "test", "bench", "example"):
            for target in data.get(kind, []) if isinstance(data.get(kind), list) else []:
                if isinstance(target, dict) and isinstance(target.get("path"), str):
                    roots.add(here(target["path"]))
        tables = [data] + [t for t in (data.get("target") or {}).values() if isinstance(t, dict)]
        outside, paths = set(STD), {}
        for table in tables:
            for kind in ("dependencies", "dev-dependencies", "build-dependencies"):
                for n, d in (table.get(kind) or {}).items():
                    d = d if isinstance(d, dict) else {}
                    where = here(d["path"]) if isinstance(d.get("path"), str) else \
                        shared.get(n) if d.get("workspace") else patched.get(n)
                    if where is not None:
                        paths[n.replace("-", "_")] = where
                    else:
                        outside.add(n.replace("-", "_"))
        name = (lib.get("name") or package["name"]).replace("-", "_")
        found.append(Crate(folder, name if library in rels else None, library if library in rels else None,
                           frozenset(r for r in roots if r in rels), frozenset(outside), paths))
    return found


def _reader(project, rels: list[str]) -> tuple[set, callable]:
    """The tables of the Rust files that parse, read once before the generic reader's nodes: the classes `(rel, name)`
    a file only extends that are none of the host's (`generic.contribute`'s `reader`, T-0184), and `bind`, which,
    given the files read, returns the function that settles a call or a send for sure, or leaves it (None)."""
    if sum((project.root / rel).stat().st_size for rel in rels) >= generic.SPLIT_BYTES:
        with ProcessPoolExecutor(min(generic.SPLIT_WORKERS, os.cpu_count() or 1)) as pool:
            reads = dict(zip(rels, pool.map(_read_file, [project.root] * len(rels), rels, chunksize=32), strict=True))
    else:
        reads = {rel: _read_file(project.root, rel) for rel in rels}
    # filled by `bind`, once the nodes are made: before it, nothing cached may go through `method` (an `impl`'s type
    # and a type alias, all `_reader` evaluates, hold no send)
    ids: dict[tuple[str, tuple[int, str]], str] = {}
    on_disk = {p.relative_to(project.root).as_posix() for p in project.files(".rs")}
    crates = _crates(project, on_disk)
    roots = {r for c in crates for r in c.roots}
    libraries = {c.name: c.library for c in crates if c.name}
    library_at = {c.folder: c.library for c in crates if c.library}

    @functools.cache
    def crate_of(rel: str) -> Crate | None:
        held = [c for c in crates if not c.folder or rel.startswith(c.folder + "/")]
        return max(held, key=lambda c: len(c.folder)) if held else None

    # T-0209: what a `macro_rules!` of the crate writes at an item's place, read as if written there, on lines before
    # the file's first: its methods have no node, a send to one is the name's. A macro not so read, one another writes
    # too, may give a method to any type it, its rules, or those they call name: `opaque`, by their names
    def part(rel: str) -> tuple:
        """A file's crate, near enough: its package's folder and the first name under it (`src`, `tests`)."""
        crate = crate_of(rel)
        folder = crate.folder if crate else ""
        return folder, rel[len(folder):].lstrip("/").split("/")[0]

    defined: dict[tuple, list] = defaultdict(list)  # (a file, or its `part`, a macro's name) -> its declarations
    bodies: dict[str, str] = defaultdict(str)  # a macro's name -> what those of the host write
    for rel, r in reads.items():
        for name, rules in r.macros.items():
            for at in (rel, part(rel)):
                defined[at, name] += rules
            bodies[name] += "".join(right for declared in rules for _, right in declared)

    @functools.cache
    def written(name: str, placed: bool, away: bool) -> frozenset | None:
        """The words of the rules a macro may write by, None if no `impl` comes of them: `away`, it is not one of its
        crate, so any may, as of one the host has not, except in a function's body (not `placed`): `info!(..)`."""
        seen, todo, able = set(), [name], placed and away
        while todo:
            if (one := todo.pop()) not in seen:
                seen.add(one)
                able |= bool(IMPL.search(bodies[one])) if one in bodies else placed and one not in TEXTUAL
                todo += re.findall(r"(\w+)\s*!\s*[(\[{]", bodies.get(one, ""))
        return frozenset(w for one in seen for w in re.findall(r"\w+", bodies.get(one, ""))) if able else None

    opaque: set[str] = set()
    holding: list[tuple] = []  # (rel, impl) that holds such a macro
    for rel, r in reads.items():
        own, lines = len(r.invoked), 0
        for n, (scope, impl, path, given, held, placed) in enumerate(r.invoked):  # which `_read` lengthens
            if impl is not None:
                holding.append((rel, impl))
                continue
            rules = defined.get((rel, path[-1])) or defined.get((part(rel), path[-1])) or []
            away = path[:-1] not in ((), ("crate",)) or any(
                names[0] not in ("crate", "self", "super") and (
                    binding == path[-1] and len(names) > 1 or binding == "*" and (rel, path[-1]) not in defined)
                for _, names, binding in r.uses)
            if n < own and placed and held is None and not away and len(rules) == 1 and (
                    text := rust_macro.expand(rules[0], given)) is not None and not PARSER.parse(
                    text.encode()).root_node.has_error:
                lines += text.count("\n") + 2
                _read(rel, text.encode(), r, scope, -lines)
                continue
            words = written(path[-1], placed, away)
            if words is not None or held is None and IMPL.search(given):
                opaque.update(words or (), re.findall(r"\w+", given) if held is None else held)

    def base(rel: str) -> str:
        """The folder of a module file's children: `a` for `a.rs`, its own folder for `mod.rs` or a crate's root."""
        return posixpath.dirname(rel) if rel in roots or posixpath.basename(rel) == "mod.rs" else rel[:-3]

    # T-0216: in a crate no `Cargo.toml` tells (protobuf's, built by Bazel), a file that declares a module beside it,
    # `mod x;` where `x.rs` is, and not in its own folder, is the root
    for rel, r in reads.items():
        if posixpath.basename(rel) != "mod.rs" and crate_of(rel) is None:
            beside = [posixpath.join(posixpath.dirname(rel), i[2]) for i in r.items if i[1] == "file" and not i[0]]
            within = [f"{rel[:-3]}/{posixpath.basename(b)}" for b in beside]
            if any(f"{b}.rs" in on_disk and not {f"{w}.rs", f"{w}/mod.rs"} & on_disk
                   for b, w in zip(beside, within, strict=True)):
                roots.add(rel)

    by_base = defaultdict(list)
    for rel in on_disk:
        by_base[base(rel)].append(rel)

    @functools.cache
    def file_parent(rel: str) -> str | None:
        """The file whose `mod x;` this file is, by the folders."""
        if rel in roots:
            return None
        folder = posixpath.dirname(rel)
        name = posixpath.basename(folder) if rel.endswith("/mod.rs") else posixpath.basename(rel)[:-3]
        candidates = [c for c in by_base.get(posixpath.dirname(folder) if rel.endswith("/mod.rs") else folder, [])
                      if c != rel and name in declared[c]]
        # shortcut: a file two crate roots declare (`src/lib.rs` beside `src/main.rs`) is the library's, though
        # `main.rs` may declare it too; to keep both if a host's binary modules suffer
        if len(candidates) > 1:
            candidates = [c for c in candidates if c in libraries.values()]
        return candidates[0] if len(candidates) == 1 else None

    def child(rel: str, name: str) -> str | None:
        if name not in declared[rel]:
            return None
        b = base(rel)
        for c in (f"{b}/{name}.rs" if b else f"{name}.rs", f"{b}/{name}/mod.rs" if b else f"{name}/mod.rs"):
            if c in on_disk:
                return c
        return None

    def parent(module: tuple) -> tuple | None:
        rel, scope = module
        if scope:
            return rel, scope[:-1]
        above = file_parent(rel)
        return (above, ()) if above else None

    @functools.cache
    def crate_root(module: tuple) -> tuple | None:
        while (above := parent(module)) is not None:
            module = above
        return module if module[0] in roots else None

    items: dict[tuple, dict[str, list]] = defaultdict(lambda: defaultdict(list))
    globs: dict[tuple, list] = defaultdict(list)
    named: dict[tuple, dict[str, list]] = defaultdict(lambda: defaultdict(list))  # a module's `use`s by their name
    declared: dict[str, set] = defaultdict(set)  # a file's `mod x;`
    parameters: dict[tuple, tuple] = {}  # a type's, by their names
    for rel, r in reads.items():
        for scope, kind, name, line, alias in r.items:
            if kind == "type":
                parameters[rel, scope, name] = alias
            if kind == "file":
                if not scope:
                    declared[rel].add(name)
                continue
            items[rel, scope][name].append(
                ("fn", rel, line) if kind == "fn" else ("module", (rel, scope + (name,))) if kind == "mod" else
                (kind, alias) if kind in ("alias", "const") else (kind, (rel, scope, name)))
        for scope, names, binding in r.uses:
            (globs[rel, scope].append(names) if binding == "*" else named[rel, scope][binding].append(names))
    giving: dict[str, set] = defaultdict(set)  # a name -> the modules `explicit` may find it in, for `through`'s speed
    for module, given in [*items.items(), *named.items(), *(((rel, ()), names) for rel, names in declared.items())]:
        for name in given:
            giving[name].add(module)

    resolving, opening = set(), set()
    cut, unsure = [], []  # the cycles met under the outermost call, the results left unknown under one

    def holed(found) -> bool:
        return found is None or isinstance(found, tuple) and any(map(holed, found))

    def cached(f):
        """`f` cached, a cycle (or 200 calls deep) unknown: None. A result left unknown under such a cut is kept until
        the outermost call returns, then forgotten (T-0200): asked first, it may be known. Recomputing it at once went
        exponential on libsignal's aliases and bevy's glob re-exports."""
        known = {}

        def run(*key):
            if key in known:
                return known[key]
            # shortcut: 200 lookups deep is unknown, a guard against a recursion no host met; raise it if one does
            if (f, key) in resolving or len(resolving) > 200:
                cut.append(None)
                return None
            before = len(cut)
            resolving.add((f, key))
            try:
                found = known[key] = f(*key)
            finally:
                resolving.discard((f, key))
            if resolving:
                if len(cut) > before and holed(found):
                    unsure.append((known, key))
            else:
                for table, asked in unsure:
                    table.pop(asked, None)
                unsure.clear()
                cut.clear()
            return found
        return run

    def merge(results: list) -> tuple | str | None:
        """Several lookups' results: their items, else the outside one's path, else None if one is unknown, else ()."""
        found = tuple(dict.fromkeys(i for r in results if isinstance(r, tuple) for i in r))
        if found:
            return found
        away = {r for r in results if isinstance(r, str)}
        return away.pop() if len(away) == 1 else OUTSIDE if away else None if None in results else ()

    @cached
    def explicit(module: tuple, name: str):
        """A name a module gives itself: its items, its `use`s, its child module. As `lookup`'s."""
        rel, scope = module
        given = tuple(items[module].get(name, ()))
        if not scope and (c := child(rel, name)) and not any(i[0] == "module" for i in given):
            given += (("module", (c, ())),)
        return merge([given] + [walk(module, names, None, (module, name, given)) for names in named[module].get(
            name, ())])

    @cached
    def globbed(module: tuple) -> list:
        """What each glob of a module names, `(its path's first name, what walk gives)`. A path's first name is the
        module's own, else one a glob so found brings, else a crate's: two globs never wait for each other."""
        found, left = [], []
        for names in globs[module]:
            if names[0] in ("crate", "self", "super", "Self", ""):
                found.append((names[0], walk(module, names, None)))
            elif (own := explicit(module, names[0])) != ():
                found.append((names[0], follow(own, names[1:])))
            else:
                left.append(names)
        for names in left:
            brought = through(module, names[0], found[:len(globs[module]) - len(left)])
            found.append((names[0], follow(or_crate(module, names[0], brought), names[1:])))
        return found

    def through(module: tuple, name: str, targets: list | None):
        """A name a module's globs bring, `targets`, from the modules they name and those these glob in turn, each read
        once: a cycle of globs (T-0200) brings nothing more. As `lookup`'s."""
        found, seen, todo = [], {module}, [targets]
        while todo:
            targets = todo.pop()
            for first, r in [("", None)] if targets is None else targets:
                if first == name or r == ():  # `use tokio_test::*` brings no `tokio_test`
                    continue
                if not (isinstance(r, tuple) and len(r) == 1 and r[0][0] == "module"):
                    found.append(None)  # a glob of an enum's variants, or of a crate outside, may bring it: unknown
                elif r[0][1] not in seen:
                    seen.add(r[0][1])
                    if r[0][1] in giving[name] and (own := explicit(r[0][1], name)) != ():
                        found.append(own)
                    elif globs[r[0][1]]:
                        todo.append(globbed(r[0][1]))
        return merge(found)

    @cached
    def lookup(module: tuple, name: str, first: bool):
        """A name in a module: its own, its globs', then (first in a path) a crate, the prelude: a tuple of items,
        a str (outside), () (none, the module read whole) or None (unknown)."""
        found = explicit(module, name)
        return found if found != () else beyond(module, name, first)

    def beyond(module: tuple, name: str, first: bool = True):
        """A name a module does not give itself."""
        found = through(module, name, globbed(module)) if globs[module] else ()
        return or_crate(module, name, found) if first else found

    def or_crate(module: tuple, name: str, found):
        """A path's first name, `found` by the globs: a crate's if they bring none, or, when a library's glob may bring
        any (`use neon::prelude::*`), if `Cargo.toml` names that crate."""
        crate = crate_of(module[0])
        known = crate is not None and (name in crate.paths or name in crate.outside)
        return crated(module[0], name) if found == () or found is None and known else found

    def crated(rel: str, name: str):
        """A crate's name, or the prelude's, as a file sees it."""
        crate = crate_of(rel)
        if crate is not None and name in crate.paths:  # a dependency on a crate of the host, renamed or not
            found = library_at.get(crate.paths[name])
            return (("module", (found, ())),) if found else None
        if crate is not None and name in crate.outside - STD:  # `foo = "1"`, the registry's, though the host has a `foo`
            return name
        if name in libraries:
            return (("module", (libraries[name], ())),)
        if name in PRELUDE or name in (crate.outside if crate is not None else STD):
            return "std" if name in ("core", "alloc") else name
        return None

    def walk(module: tuple, names: tuple, impl: tuple | None, own: tuple = (None, None, ())):
        """A path from a module: a tuple of items, a str (outside) or None. `impl` (rel, index) gives `Self`. `own`, for
        a `use`, is its module, the name it gives and what that is without it: `mod sleep; pub use sleep::sleep;`."""
        first, *rest = names
        if first == "crate":
            found = ((("module", r),) if (r := crate_root(module)) else None)
        elif first == "self":
            found = (("module", module),)
        elif first == "super":
            found = (("module", p),) if (p := parent(module)) else None
        elif first == "Self":
            t = self_type(*impl) if impl else None
            found = ((t[0], t[1]),) if isinstance(t, tuple) and t[0] in ("type", "trait") else None
        elif first == "":  # `::a`: a crate
            first, *rest = rest or [""]
            found = lookup((module[0], ("\0",)), first, True)
        else:
            found = own[2] or beyond(module, first) if first == own[1] else lookup(module, first, True)
        return follow(found, rest, own)

    def follow(found, rest, own: tuple = (None, None, ())) -> tuple | str | None:
        """The rest of a path, from what its first name is."""
        for i, name in enumerate(rest):
            if found is None or found == OUTSIDE:
                return found
            if isinstance(found, str):
                return "::".join((found, *rest[i:]))
            step = []
            for kind, what, *_ in found:  # a function's ("fn", rel, line) has no member
                if kind == "module":
                    step.append(parent(what) and (("module", parent(what)),) if name == "super" else
                                own[2] or beyond(what, name, False) if (what, name) == own[:2] else
                                lookup(what, name, False))
                elif kind == "alias":
                    t = evaluate(what)
                    step.append(associated(t, name) if t else None)
                elif kind == "type" and (what[1:] + (name,)) in reads[what[0]].fields:
                    step.append((("variant", (*what, name)),))
                elif kind in ("type", "trait"):
                    f = associated((kind, what), name)
                    held = constants.get((what, name), ()) if f is None else ()
                    step.append((("const", held[0]),) if len(held) == 1 else f)
            found = merge(step)
        return found

    def associated(t, name: str):
        """`T::f`: `f` of the type or trait `t`, a tuple of ("fn", rel, line) items, OUTSIDE or None."""
        if t == OUTSIDE or isinstance(t, tuple) and t[0] in ("opt", "tuple", "pointer", "away"):
            return OUTSIDE
        m = method(t, name)
        return tuple(("fn", *line) for line in m[1:]) if isinstance(m, tuple) else m

    # the types' methods, through their `impl`s; a trait's defaults
    impl_types: dict[tuple[str, int], tuple | str | None] = {}
    constants: dict[tuple, list] = defaultdict(list)  # (a type, a name) -> its `impl`s' constants so named
    traits_of: dict[tuple, set] = defaultdict(set)
    by_type: dict[tuple, dict[str, list]] = defaultdict(lambda: defaultdict(list))  # (line, its trait, "" if none)
    defaults: dict[tuple, dict[str, list]] = defaultdict(lambda: defaultdict(list))
    method_names = set()
    # a type's name -> the `impl`s of a trait that write it, "" for an `impl<T> Tr for &T`'s
    written_for: dict[str, list] = defaultdict(list)
    for rel, r in reads.items():
        for index, (_, (*_, ty), trait, _) in enumerate(r.impls):
            if trait and isinstance(ty, tuple) and (ty[0] == "path" or ty[0] == "generic" and r.heads[index][0]):
                written_for[ty[1][-1] if ty[0] == "path" else ""].append((rel, index))

    def self_type(rel: str, index: int | None):
        if index is None:
            return None
        if (rel, index) not in impl_types:
            impl_types[rel, index] = None  # a cycle: unknown
            t = evaluate(reads[rel].impls[index][1])
            impl_types[rel, index] = OUTSIDE if isinstance(t, tuple) and t[0] == "away" else t
        return impl_types[rel, index]

    @cached
    def type_of(rel: str, scope: tuple, impl: int | None, ty, bound: tuple = ()):
        """A written type's, `bound` its type parameters' values: ("type", key, arguments), ("trait", key), ("opt", t),
        ("pointer", name or "&", t), ("future", t), ("tuple", ts), ("iter", its item), ("away", name, arguments) an outside type that
        may deref to a host's, OUTSIDE or None."""
        if ty is None or isinstance(ty, str):
            return ty and OUTSIDE
        if ty == ("self",):
            return dict(bound).get("Self") or self_type(rel, impl)
        if ty == ("other",):
            return None
        if ty[0] == "generic":
            return dict(bound).get(ty[1])
        if ty[0] == "tuple":
            return "tuple", tuple(type_of(rel, scope, impl, t, bound) for t in ty[1])
        if ty[0] == "ref":
            t = type_of(rel, scope, impl, ty[2], bound)
            return ("pointer", ty[1], t) if isinstance(t, tuple) else t
        if ty[0] in ("assoc", "bound"):
            _, on, trait, name, given = ty
            on, *head = on if ty[0] == "assoc" else (on, "", None)
            tr = identity((rel, scope), trait) if ty[0] == "assoc" else declaring((rel, scope), trait, name)
            return output(type_of(rel, scope, impl, on, bound), head, tr, name,
                          tuple(type_of(rel, scope, impl, t, bound) for t in given))
        _, names, arguments = ty
        last = names[-1]
        given = tuple(type_of(rel, scope, impl, t, bound) for t in arguments)
        if last in OPTIONAL:
            return "opt", given[0] if given else None
        if last in POINTER and given:
            return "pointer", last, given[0]
        found = walk((rel, scope), names, (rel, impl) if impl is not None else None)
        if not isinstance(found, tuple):
            if found in GUARDS and given:
                return "pointer", last, given[0]
            return ("away", last, given) if found and last not in CONTAINERS and any(
                isinstance(t, tuple) and t[0] != "opt" for t in given) else found and OUTSIDE
        # an alias's, its own parameters bound, `type R<T> = Res<T>`; an outside one's only if no other is of the name
        types = [(k, w, given) if k == "type" else (k, w) if k == "trait" else opened(w, given)
                 for k, w, *_ in found if k in ("type", "trait", "alias")]
        return agreed([t for t in types if isinstance(t, tuple)] or [t for t in types if t])

    def declaring(place: tuple, bounds: tuple, name: str) -> tuple | None:
        """The trait that declares the type `name` of `T::name`, among the bounds of `T` and their supertraits (T-0215)."""
        todo, seen = [identity(place, names) for names in bounds], set()
        while todo:
            tr = todo.pop()
            if tr is None or tr in seen:
                continue
            seen.add(tr)
            if tr[0] == OUTSIDE:
                if name == "Item" and tr[1] in ("Iterator", "IntoIterator"):
                    return tr
            elif name in reads[tr[0]].declares.get(tr[1:], ()):
                return tr
            else:
                todo += [identity(tr[:2], names) for names in reads[tr[0]].supers.get(tr[1:], [])]
        return None

    def implementing(on, head: list, tr) -> tuple | None:
        """The one `impl` seen of a trait for a type, the type's `&`s and the trait's arguments `head` (None: whatever they
        are): (rel, index, its type parameters' values); `impl<T> Tr for &T` if there is none for the type itself. None if
        there are several, or if it is for some arguments of the type alone, `impl Tr for A<u8>`: another may be a macro's.
        shortcut: `impl Tr for A<u8>` is not told from `A<u16>`'s; to compare the arguments if a host's sends miss it."""
        refs, given = head
        while isinstance(on, tuple) and on[0] == "pointer" and on[1] in REFERENCES:
            refs, on = refs + on[1], on[2]
        if not tr or not isinstance(on, tuple):
            return None

        def held(name: str) -> list:
            found = []
            for rel, index in written_for[name]:
                behind, wanted = reads[rel].heads[index]
                if behind == refs and (given is None or len(wanted) == len(given) and all(
                        w in (None, g) for w, g in zip(wanted, given, strict=True))) and identity(
                        (rel, reads[rel].impls[index][0]), reads[rel].impls[index][2]) == tr:
                    found.append((rel, index))
            return found
        size = 2 if on[0] == "type" else 1
        own = [at for at in held(on[1][2] if on[0] == "type" else "Option" if on[0] == "opt" else "\0")
               if (self_type(*at) or ())[:size] == on[:size]]
        if not own and refs and len(of_any := held("")) == 1:
            [(rel, index)] = of_any
            return rel, index, ((reads[rel].impls[index][1][2][1], on),)
        written = reads[own[0][0]].impls[own[0][1]][1] if len(own) == 1 else None
        return (*own[0], arguments(written, on)) if written and all(
            isinstance(w, tuple) and w[0] == "generic" for w in written[2][2]) else None

    def output(on, head: list, tr, name: str, given: tuple):
        """`<A as Tr>::Out` (T-0216): what the `impl` of the trait `tr` for the type `on` gives by `type Out = ..;`, `given`
        the arguments of `Out`, else the trait's default; of a tuple, that of each part if a macro writes it so.
        shortcut: `T` of `impl<T> Tr<T> for A`, told by the trait's arguments alone, is unknown; to bind it from them if a
        host's sends miss it."""
        if isinstance(on, tuple) and on[0] == "tuple" and name in tupled.get(tr, ()):
            return "tuple", tuple(output(t, ["", None], tr, tupled[tr][name], given) for t in on[1])
        if (held := implementing(on, head, tr)) is None:
            return None
        rel, index, bound = held
        scope = reads[rel].impls[index][0]
        for behind in re.findall(r"&(?:mut)?", head[0])[::-1]:
            on = "pointer", behind, on
        bound = ("Self", on), *bound
        if name in reads[rel].outputs.get(index, ()):
            ty, own = reads[rel].outputs[index][name]
        elif tr[0] != OUTSIDE and name in reads[tr[0]].outputs.get(tr[1:], ()):
            (rel, scope, _), index, bound = tr, None, bound[:1]
            ty, own = reads[rel].outputs[tr[1:]][name]
        else:
            return None
        return type_of(rel, scope, index, ty, (*bound, *zip(own, given, strict=False)))

    def item(t, marks: str = ""):
        """What a `for` takes of a type (T-0215): the `Item` of its `impl IntoIterator`, or `Iterator`, for the same `&`s;
        without `&`, a variable may hold a reference: that of each `impl` there is, if they agree."""
        t = seen_through(t)
        if not isinstance(t, tuple) or t[0] in ("iter", "opt"):
            return t and t != OUTSIDE and t[1] or None
        into, iterator = (OUTSIDE, "IntoIterator"), (OUTSIDE, "Iterator")
        if implementing(t, ["", ()], iterator):
            return output(t, ["", ()], iterator, "Item", ())
        found = [m for m in ([marks] if marks else ["", *REFERENCES]) if implementing(t, [m, ()], into)]
        return agreed([output(t, [m, ()], into, "Item", ()) for m in found]) if found else None

    def iterated(t):
        """The item of a type that is itself an iterator."""
        t = seen_through(t)
        return item(t) if isinstance(t, tuple) and (t[0] == "iter" or implementing(
            t, ["", ()], (OUTSIDE, "Iterator"))) else None

    def seen_through(t):
        """A type, its `&`s aside."""
        while isinstance(t, tuple) and t[0] == "pointer" and t[1] in REFERENCES:
            t = t[2]
        return t

    def qualified(place: tuple, of: tuple, trait: tuple, name: str) -> tuple:
        """The type `A` of a path `<A as Tr>::f`, and the declarations of its `f`: the `impl`'s, else the trait's default."""
        on, tr = type_of(*place, of[0]), identity(place[:2], trait)
        if (held := implementing(on, of[1:], tr)) is None:
            return on, []
        own = [(held[0], line) for n, line in own_methods[held[0]].get(held[1], ()) if n == name]
        return on, own or (defaults[tr].get(name, []) if tr[0] != OUTSIDE else [])

    def opened(alias: tuple, given: tuple):
        """What an alias names, its parameters bound; a cycle, whose arguments may grow for ever, is unknown."""
        if alias in opening:
            return cut.append(None)
        opening.add(alias)
        try:
            return type_of(*alias[1], alias[2], tuple(zip(alias[3], given, strict=False)))
        finally:
            opening.discard(alias)

    def agreed(types):
        """The one type of several, its arguments aside where they differ alone; else None."""
        def bare(t):
            return (*t[:2], ()) if isinstance(t, tuple) and t[:1] == ("type",) else tuple(map(bare, t)) \
                if isinstance(t, tuple) else t
        left = set(types)
        left = left if len(left) == 1 else set(map(bare, left))
        left = left if len(left) == 1 else set(map(seen_through, left))
        return left.pop() if len(left) == 1 else None

    @cached
    def evaluate(e):
        """An `Expr`'s type, as `type_of`'s."""
        if e is None:
            return None
        kind = e[0]
        if kind == "outside":
            return OUTSIDE
        if kind == "type":
            (rel, scope, impl), ty = e[1], e[2]
            return type_of(rel, scope, impl, ty)
        if kind == "self":
            return self_type(e[1], e[2])
        if kind == "fn":
            return returned([(e[1], e[2])])
        if kind == "given":
            return given_to(*e[1:])
        if kind in ("call", "path"):
            (rel, scope, impl), names = e[1], e[2]
            found = walk((rel, scope), names, (rel, impl) if impl is not None else None)
            fns = [(i[1], i[2]) for i in found if i[0] == "fn"] if isinstance(found, tuple) else []
            if kind == "path" and found and found[0][0] == "const" and len(found) == 1:
                return evaluate(found[0][1])
            if kind == "call" and fns:
                return returned(fns, None, tuple(type_of(*e[1], ty) for ty in e[3]) if len(e) > 3 else ())
            # a derive's or a macro's, which give `Self`
            if kind == "call" and found is None and names[-1] in ("default", "from") and len(names) > 1:
                t = type_of(*e[1], ("path", names[:-1], ()))
                return t if isinstance(t, tuple) and t[0] == "type" else None
            # a tuple struct `T(x)`, a variant `K::V(x)`
            return ("type", found[0][1][:3], ()) if isinstance(found, tuple) and len(found) == 1 and found[0][0] in (
                "type", "variant") else None
        if kind == "of":
            on, lines = qualified(*e[1:5])
            return returned(lines, on, tuple(type_of(*e[1], ty) for ty in e[5]) if len(e) > 5 else ()) if lines else None
        if kind == "part":
            return part_of(evaluate(e[1]), e[2], e[3], e[4])
        if kind == "wrap":
            return "pointer", e[1], evaluate(e[2])
        if kind == "method":
            t, name = seen_through(evaluate(e[1])), e[2]
            of_std = isinstance(t, tuple) and t[0] == "opt" and name not in optional  # a host's trait gives it `ok`
            if of_std and name in UNWRAP | OPTIONAL_SAME:
                return t[1] if name in UNWRAP else t
            if of_std and name in ("as_deref", "as_deref_mut"):
                return "opt", t[1] if t[1] == OUTSIDE else derefed(seen_through(t[1]))
            if name == "clone" and isinstance(t, tuple) and t[0] in ("type", "pointer"):
                return t
            m, on = sent(t, name, e[3], starred(e[1])) or (None, None)
            if isinstance(m, tuple):
                return returned(m[1:], on, tuple(type_of(*e[3], ty) for ty in e[4]) if len(e) > 4 else ())
            if name in ITERATOR_SAME or name in ITERATOR_ONE or name == "enumerate":
                if (one_of := iterated(t)) is not None:
                    one_of = seen_through(one_of) if name in ("copied", "cloned") else one_of
                    return ("opt", one_of) if name in ITERATOR_ONE else ("iter", one_of) if name != "enumerate" else \
                        ("iter", ("tuple", (OUTSIDE, one_of)))
            return None
        if kind == "each":
            return item(evaluate(e[1]), e[2])
        if kind == "zip":
            held, other = iterated(evaluate(e[1][1])), item(evaluate(e[2]), e[3])
            return evaluate(e[1]) or (("iter", ("tuple", (held, other))) if held or other else None)
        on = evaluate(e[1])
        if kind == "star":
            return on
        on = seen_through(on)
        if kind == "unwrap":
            return on[1] if isinstance(on, tuple) and on[0] == "opt" else None
        if kind == "await":
            return on[1] if isinstance(on, tuple) and on[0] == "future" else None
        if kind == "index" and isinstance(on, tuple) and on[0] == "tuple":
            return on[1][e[2]] if -len(on[1]) <= e[2] < len(on[1]) else None
        if kind in ("field", "index"):
            found, seen = [], set()
            while isinstance(on, tuple) and on[1] not in seen:
                if on[0] == "type":
                    seen.add(on[1])
                if on[0] == "type" and str(e[2]) in reads[on[1][0]].fields.get(on[1][1:], ()):
                    found.append(on)
                on = derefed(on)
            if len(found) > 1:  # the first's, unless it is private: seen in its module, unknown out of it
                rel, scope, _ = found[0][1]
                found = found[:e[3][0] == rel and e[3][1][:len(scope)] == scope]
            return field(found[0][1], str(e[2]), found[0]) if found else None
        return None

    def given_to(e: tuple, place: int, i: int):
        """What the function that `e` calls gives, `i`th, to the closure at its argument `place` (T-0215): by the bound of
        each declaration it may be, when they agree; `x` for `Option::map(|x| ..)` and its like."""
        lines, on, shift = [], None, 0
        if e[0] == "fn":
            lines = [(e[1], e[2])]
        elif e[0] == "call":
            found = walk(e[1][:2], e[2], (e[1][0], e[1][2]) if e[1][2] is not None else None)
            lines, shift = [(f[1], f[2]) for f in found if f[0] == "fn"] if isinstance(found, tuple) else [], 1
        elif e[0] == "of":
            (on, lines), shift = qualified(*e[1:5]), 1
        else:
            t = seen_through(evaluate(e[1]))
            if isinstance(t, tuple) and t[0] == "opt":
                return t[1] if OPTIONAL_GIVEN.get(e[2]) == place and i == 0 else None
            m, on = sent(t, e[2], e[3], starred(e[1])) or (None, None)
            lines = m[1:] if isinstance(m, tuple) else []
            if not lines and place == 0 and e[2] in ITERATOR_GIVEN:
                return iterated(t) if i == 0 or e[2] in ("min_by", "max_by", "reduce") else None
        at, fixed = (e[3], 4) if e[0] == "method" else (e[1], 5 if e[0] == "of" else 3)
        turbofish = tuple(type_of(*at, ty) for ty in e[fixed]) if e[0] != "fn" and len(e) > fixed else ()
        types = set()
        for rel, line in lines:
            with_self, taken = reads[rel].takes.get(line, (False, {}))
            of, given = taken.get(place - (shift if with_self else 0), (None, ()))
            types.add(type_of(*of, given[i], bound_to(rel, line, on, turbofish)) if i < len(given) else None)
        return agreed(types) if types else None

    def field(key: tuple, name: str, t):
        """The type of a field of a struct or of a variant, by its key, `t` the type it is taken of."""
        f = reads[key[0]].fields.get(key[1:], {}).get(name)
        bound = zip(parameters.get(key[:3], ()), t[2], strict=False) if isinstance(t, tuple) and t[0] == "type" and \
            t[1] == key[:3] else ()
        return type_of(*f[1], f[2], tuple(bound)) if f is not None else None

    def part_of(t, place: tuple, names: tuple, at):
        """What the pattern `names(..)` or `names { .. }` takes, `at` a field or a place, of a value of type `t`."""
        rel, scope, impl = place
        found = walk((rel, scope), names, (rel, impl) if impl is not None else None)
        if isinstance(found, tuple) and len(found) == 1 and found[0][0] == "alias":
            found = (evaluate(found[0][1]),)
        if not isinstance(found, tuple) or len(found) != 1 or not found[0] or found[0][0] not in ("type", "variant"):
            return None
        key = found[0][1]
        while isinstance(t, tuple) and t[0] == "pointer":
            t = t[2]
        held = len(reads[key[0]].fields.get(key[1:], ()))
        return field(key, at if isinstance(at, str) else str(at if at >= 0 else held + at), t)

    def derefed(t):
        """What a type derefs to, once: by each `Deref` of it, its parameters by the arguments the written type gives
        (`T` of `Res<'w, T>`); None if it does not, or unread."""
        if t is None or t[0] == "pointer":
            return t and t[2]
        return agreed([type_of(*to[1], to[2], arguments(written, t)) for written, to in derefs[t[1]]]) \
            if t[0] == "type" and t[1] in derefs else None

    def arguments(written: tuple, t: tuple) -> tuple:
        """An `impl`'s type parameters, by the arguments of its type, an Expr, and those of `t`. Its type may be an
        alias, `impl<T> Al<T>` of `type Al<T> = D<A, T>`: each parameter stands for itself through it."""
        ty = written[2]
        own = tuple((w[1], w) for w in (ty[2] if isinstance(ty, tuple) and ty[0] == "path" else ())
                    if isinstance(w, tuple) and w[0] == "generic")
        on = type_of(*written[1], ty, own) if own else None
        place = 2 if t[0] == "type" else slice(1, 2)
        return tuple((w[1], a) for w, a in (zip(on[place], t[place], strict=False) if isinstance(on, tuple) and
                                            on[0] == t[0] and t[0] in ("type", "opt") else ()) if w in dict(own).values())

    def returned(lines, on=None, turbofish: tuple = ()):
        """The type a call of these declarations returns, when they agree; an `async fn`'s a future of it. A type
        parameter is the turbofish's if it gives each, or its `impl`'s by the type `on` it is sent to, which is `Self`."""
        types = set()
        for rel, line in lines:
            e, is_async, _ = reads[rel].returns.get(line, (None, False, ()))
            if e is None:
                return None
            t = type_of(*e[1], e[2], bound_to(rel, line, on, turbofish))
            types.add(("future", t) if is_async and t is not None else t)
        return agreed(types)

    def bound_to(rel: str, line: tuple, on, turbofish: tuple) -> tuple:
        """The type parameters a declaration's types are read with: its own by the turbofish, its `impl`'s by `on`."""
        own = reads[rel].returns[line][2]
        bound = tuple(zip(own, turbofish, strict=True)) if len(own) == len(turbofish) else ()
        return bound if on is None else (*bound, ("Self", on), *(
            arguments(reads[rel].impls[holder[rel, line]][1], on) if (rel, line) in holder else ()))

    def method(t, name: str):
        """`name` on a type: ("found", (rel, line), ..), OUTSIDE or None."""
        if t is None:
            return None
        if t == OUTSIDE or t[0] in ("opt", "tuple", "iter"):  # but a host's trait for a type outside it may have it
            return None if name in foreign else OUTSIDE
        if t[0] == "future":
            return None
        if t[0] == "trait":
            own = defaults[t[1]].get(name, [])
            return ("found", *own) if len(own) == 1 else None
        return one([line for line, _ in candidates(t[1], name)])

    def on_pointer(t: tuple, name: str, place: tuple) -> bool:
        """Whether a pointer has `name` itself, or by the host's `impl Tr for Arc<V>`, or `Arc<T>`, `Tr` in scope.
        shortcut: a block's `use Tr` is unread, the pointee's `name` then taken; to read it if a host's links suffer."""
        return name in POINTER.get(t[1], ()) or any(
            visible(place, tr) for of in (None, pointee(t)) for tr in lifted[t[1], of, name])

    def pointee(t: tuple) -> tuple | None:
        return t[2][1] if isinstance(t[2], tuple) and t[2][0] in ("type", "trait") else None

    def starred(e) -> int:
        """The stars of `(**x)`."""
        return 1 + starred(e[1]) if e is not None and e[0] == "star" else 0

    def one(chosen: list) -> tuple | None:
        return ("found", *chosen) if len({ids.get(line, line) for line in chosen}) == 1 else None

    def candidates(key: tuple, name: str, send: bool = False) -> list[tuple]:
        """`name` on a type of the host, (its line, its trait), an inherent one first; for a `send`, `x.f()`, one that
        takes `self`."""
        def kept(found: list) -> list:
            return [(line, tr) for line, tr in found if not (send and line[1] in reads[line[0]].selfless)]
        own = by_type[key].get(name)
        if own and (found := kept([o for o in own if o[1] == ""]) or kept(own)):
            return found
        # then a blanket `impl<R: Bound> Tr for R`, of a trait whose bounds the type implements
        return kept([(line, tr) for tr in traits_of[key] for line in defaults[tr].get(name, ())]) or kept(
            [(line, tr) for line, tr, needs in blanket.get(name, ())
             if all(b in MARKERS or b in implemented[key] for b in needs)])

    @cached
    def sent(t, name: str, place: tuple, stars: int):
        """`method` for `x.f()` at a place, a ctx, and the type that has it (T-0209): Rust looks for `f` on the type, then
        on what it derefs to, and so on. The type's own is left to the name when it may not be the one: a trait's not
        seen there (a block's `use` is unread), or by the `stars` of `(*x).f()`, which skip as many types, one less if
        `x` is a reference, unknown here."""
        seen = set()
        while isinstance(t, tuple) and t[0] in ("type", "pointer"):
            if t[0] == "pointer":
                if on_pointer(t, name, place):
                    return None, None
                t, stars = t[2], max(stars - 1, 0)
                continue
            if chosen := candidates(t[1], name, True):
                return one([line for line, tr in chosen if t[1] not in derefs or not stars and (
                    tr == "" or visible(place, tr))]), t
            if t[1] not in derefs or t[1] in seen or name in GIVEN or (own := hidden(t[1])) is None or name in own:
                return None, None
            seen.add(t[1])
            stars = max(stars - 1, 0)
            t = derefed(t)
        if isinstance(t, tuple) and t[0] == "away":
            # `Lazy<A>`, once_cell's: `A`'s own `f`, or one of its own
            held = any(isinstance((sent(g, name, place, 0) or (None,))[0], tuple) for g in t[2])
            return None if seen or held or t[1] in GUARD_NAMES else method(OUTSIDE, name), None
        return method(t, name), t

    @cached
    def hidden(key: tuple) -> set | None:
        """The methods a type may have that the reader does not see, None if any: a macro's, those of a trait it has by
        a derive, by another trait's bound, or by an `impl` of a type parameter or of a type unknown."""
        if key in opaque or key[2] in opaque:
            return None
        has, todo = set(), [*implemented[key], *derived[key]]
        while todo:
            tr = todo.pop()
            if tr is None or tr[0] == OUTSIDE and tr[1] not in PLAIN:
                return None
            if tr not in has and tr[0] != OUTSIDE:
                todo += [identity(tr[:2], names) for names in reads[tr[0]].supers.get(tr[1:], [])]
            has.add(tr)
        names, before = unplaced[key[2]].union(*(defaults[tr] for tr in has if tr[0] != OUTSIDE)), None
        while before != (len(has), len(names)):  # an `impl<T: Bound> Tr for T` may give the bound of another
            before = len(has), len(names)
            for tr, given, needs in loose:
                if all(b is None or b in has or b in MARKERS or b[0] == OUTSIDE and b[1] in PLAIN for b in needs):
                    has.add(tr)
                    names |= given
        return names

    for rel, r in reads.items():
        for owner, name, line in r.methods:
            method_names.add(name)
            if isinstance(owner, tuple):  # a trait's default
                defaults[rel, owner[1], owner[2]][name].append((rel, line))
    own_methods = {rel: defaultdict(list) for rel in reads}
    holder: dict[tuple, int] = {}  # a method -> its `impl`'s index
    for rel, r in reads.items():
        for owner, name, line in r.methods:
            if not isinstance(owner, tuple):
                own_methods[rel][owner].append((name, line))
                holder[rel, line] = owner

    def identity(module: tuple, names: tuple | None):
        """A trait's: its key, ("outside", its last name), or None (unknown)."""
        if not names:
            return None
        tr = walk(module, names, None)
        if isinstance(tr, str):
            return OUTSIDE, names[-1]
        kinds = [w for k, w, *_ in tr if k == "trait"] if isinstance(tr, tuple) else []
        return kinds[0] if len(kinds) == 1 else None

    tupled: dict[tuple, dict] = {}  # a trait -> {its type's name: the parts'}, by the `impl` a macro writes for tuples
    for rel, r in reads.items():
        for scope, trait, outs in r.tuples:
            if tr := identity((rel, scope), trait):
                tupled.setdefault(tr, {}).update(outs)

    lent: dict[tuple[str, str], list] = defaultdict(list)  # (an outside type's path, f) -> [(a host trait, f's line)]
    borrower: dict[tuple[str, int], str] = {}  # such an `impl`'s outside type

    def lend(rel: str, index: int, tr: tuple, own: list) -> None:
        """T-0203: what the host's `impl Tr for T` gives an outside `T`: its methods, else `Tr`'s defaults."""
        scope, (_, _, ty), *_ = reads[rel].impls[index]
        on = walk((rel, scope), ty[1], None) if isinstance(ty, tuple) and ty[0] == "path" else ty
        if not isinstance(on, str) or on == OUTSIDE:
            return
        borrower[rel, index] = on
        for name, line in own:
            if name not in generic.RUST.common:
                lent[on, name].append((tr, (rel, line)))
        for name in defaults[tr].keys() - {name for name, _ in own} - generic.RUST.common:
            lent[on, name] += [(tr, line) for line in defaults[tr][name]]

    def in_scope(module: tuple, tr: tuple) -> bool:
        """A trait's methods are seen where the trait is: by its name, another a `use` gives it, or `_`."""
        seen = merge([lookup(module, name, False) for name in (tr[2], "_", *named[module])])
        return isinstance(seen, tuple) and ("trait", tr) in seen

    def visible(place: tuple, tr: tuple) -> bool:
        """`in_scope` at a ctx, for a trait outside the host too, or one unknown, (None, its name). The trait of an
        `impl` is in scope in it."""
        module, held = place[:2], place[2] is not None and reads[place[0]].impls[place[2]][2]
        if held and held[-1] == tr[-1]:
            return True
        if tr[0] is None:
            return lookup(module, tr[1], False) != ()
        if tr[0] != OUTSIDE:
            return in_scope(module, tr)
        return tr[1] in PRELUDE or any(names[-1] == tr[1] for used in named[module].values() for names in used) or \
            isinstance(lookup(module, tr[1], False), str)

    implemented: dict[tuple, set] = defaultdict(set)  # a type's traits, as `identity` gives them
    blanket: dict[str, list] = defaultdict(list)  # f -> [(its line, its host trait, the bounds' identities)]
    # T-0209: what `sent` follows, then what `hidden` tells
    derefs: dict[tuple, list] = defaultdict(list)  # a type -> [(it as its `impl` writes it, target Expr)]
    derived: dict[tuple, set] = defaultdict(set)  # a type's traits by its derives, as `implemented`
    loose = []  # (its trait, its methods, its bounds) of each `impl` of a trait for a type parameter, or a type unknown
    unplaced: dict[str, set] = defaultdict(set)  # a type's name -> the methods of its `impl`s whose path is unknown
    lifted: dict[tuple, set] = defaultdict(set)  # (a pointer, the type it points to or None, f) -> the traits it is of
    for r in reads.values():
        for on, target, trait in r.derefs:  # not a host's own trait `Deref`
            if isinstance(t := evaluate(on), tuple) and t[0] == "type" and (
                    identity(on[1][:2], trait) or (OUTSIDE,))[0] == OUTSIDE:
                derefs[t[1]].append((on, target))
    for rel, r in reads.items():
        for scope, name, names in r.derives:
            for n in map(_segments, names) if (rel, scope, name) in derefs else []:
                tr = identity((rel, scope), n)
                ours = isinstance(tr, tuple) and tr[0] != OUTSIDE
                if ours or not n or n[-1] not in DERIVED:
                    derived[rel, scope, name].add(tr if ours else None)
    opaque |= {t[1] for at in holding if isinstance(t := self_type(*at), tuple) and t[0] == "type"}
    for rel, r in reads.items():
        for index, name, e in r.consts:
            if isinstance(t := self_type(rel, index), tuple) and t[0] == "type":
                constants[t[1], name].append(e)
    optional = set()  # those of an `impl` of a trait for an `Option` or a `Result`
    foreign = set()  # the methods of an `impl` of a trait, in the host, for a type outside it or unknown
    for rel, r in reads.items():
        for index, (scope, (_, _, ty), trait, _) in enumerate(r.impls):
            t = self_type(rel, index)
            if not isinstance(t, tuple) or t[0] != "type":
                if trait:  # `impl Ext for Result<T, E>`, `impl<T> Ext for T`: a std type's send may be one of these
                    own = own_methods[rel].get(index, [])
                    tr = identity((rel, scope), trait)
                    ours = isinstance(tr, tuple) and tr[0] != OUTSIDE
                    names = {name for name, _ in own} | (defaults[tr].keys() if ours else set())
                    foreign |= names
                    optional |= names if isinstance(t, tuple) and t[0] == "opt" else set()
                    if isinstance(t, tuple) and t[0] == "pointer":  # its `self: Pin<&mut Self>` is no such pointer
                        for name in names - {name for name, line in own if line in r.pinned}:
                            lifted[t[1], pointee(t), name].add(tr or (None, trait[-1]))
                    if t is None and ty != ("other",):
                        needs = [b[-1] if b and b[-1] in MARKERS else identity((rel, scope), b)
                                 for b in r.blankets.get(index, [])]
                        loose.append((tr, names, needs))
                        if ours and index in r.blankets and None not in needs:
                            for name, lines in defaults[tr].items():
                                blanket[name] += [(line, tr, needs) for line in lines]
                    if ours:
                        lend(rel, index, tr, own)
                elif t is None and isinstance(ty, tuple) and ty[0] == "path":
                    unplaced[ty[1][-1]] |= {name for name, _ in own_methods[rel].get(index, [])}
                continue
            if trait:
                tr = identity((rel, scope), trait)
                implemented[t[1]].add(tr)
                if isinstance(tr, tuple) and tr[0] != OUTSIDE:
                    traits_of[t[1]].add(tr)
            for name, line in own_methods[rel].get(index, []):
                by_type[t[1]][name].append(((rel, line), (tr or (None, trait[-1])) if trait else ""))

    # a type's own `f` wins over a trait's (`Vec::new`), and only its crate tells it has one: taken so for a common name
    # (`lend`), or when the `impl`'s `f` calls it (`fn reserve(..) { Vec::reserve(self, ..) }`)
    for rel in dict.fromkeys(rel for rel, _ in borrower):
        for (n, name, _), site in reads[rel].sites.items():
            at_self = site and site[0] == "send" and site[1] and site[1][0] == "self"
            index = site[1][2] if at_self or site and site[0] == "path" and len(site[2]) > 1 else None
            on = borrower.get((rel, index))
            if (on, name) in lent and (at_self or site[2][0] == "Self" or walk(site[1][:2], site[2][:-1], None) == on):
                starts = [at for _, at in own_methods[rel][index] if at[0] <= n]
                if starts and (max(starts)[0], name) in starts:  # the call's method, one of its line's
                    del lent[on, name]

    def settle(rel: str, u: generic.Use) -> tuple[list[str], str] | None:
        site = reads[rel].sites.get((u.line, u.name, u.text)) if rel in reads and u.kind != "reference" else None
        if site is None or site[0] == "local":
            return None
        if site[0] == "value":  # T-0199: a parameter or a local called, a closure: no function of the host
            return [], "external"
        if site[0] == "fn":
            lines = [(site[1], site[2])]
        elif site[0] == "of":
            _, lines = qualified(*site[1:])
        elif site[0] == "path":
            (rel, scope, impl), names = site[1], site[2]
            found = walk((rel, scope), names, (rel, impl) if impl is not None else None)
            if isinstance(found, str):
                on, _, name = found.rpartition("::")
                to = {ids.get(line) for tr, line in lent.get((on, name), ()) if in_scope((rel, scope), tr)}
                return (list(to), "ours") if len(to) == 1 and None not in to else ([], "external")
            fns = [(i[1], i[2]) for i in found if i[0] == "fn"] if isinstance(found, tuple) else []
            if not fns:
                return None
            lines = fns
        else:
            m, _ = sent(evaluate(site[1]), site[2], site[3], starred(site[1]))
            if m == OUTSIDE or m is None and site[2] not in method_names:
                return [], "external"
            if m is None:
                return None
            lines = list(m[1:])
        targets = {ids.get(line) for line in lines}
        return ([targets.pop()], "ours") if len(targets) == 1 and None not in targets else None

    def bind(_, files: list) -> callable:
        """`generic.contribute`'s `resolve`: `settle`, each callable's id known by its line and its name."""
        for rel, _, held, _ in files:
            group = {(d.kind, d.name): i for d, i in held.items() if d.kind != "overload"}
            for d, i in held.items():
                if d.kind in ("function", "method", "abstract"):
                    ids.setdefault((rel, (d.line, d.name.rsplit(".", 1)[-1])), i)
                elif d.kind == "overload":  # an overload's, its group's (T-0157)
                    ids[rel, (d.line, d.name.rsplit(".", 1)[-1])] = group[d.of, d.name]
        return settle

    # T-0184: a file's class of a name, when each of its `impl`s of that name is of a type outside the host
    # (`impl Tr for uuid::Uuid`, `use uuid::Uuid;`). One the reader cannot place still joins the host's.
    extended: dict[tuple[str, str], list[bool]] = defaultdict(list)
    for rel, r in reads.items():
        for index, (*_, written) in enumerate(r.impls):  # by the name written, as the generic reader's class
            if written is not None:
                extended[rel, written].append(self_type(rel, index) == OUTSIDE)
    return {key for key, away in extended.items() if all(away)}, bind


contribute = functools.partial(generic.contribute, generic.RUST, reader=_reader)

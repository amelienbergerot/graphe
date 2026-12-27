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
  `.await` of an `async fn`, a tuple's element `let (a, b) = ..`, `Arc::new(x)`, an `Option`'s `.take()`), a struct's
  field (`self.io`), through `&`, `Box`, `Arc`, `Rc` and `Pin`; a type outside the host (std's, a primitive's, an
  `Option`'s or a `Result`'s own method) is `external`, unless a trait's `impl` in the host for a type outside it has
  the method (`impl Ext for Result<..>`), and so is a send of a name no method of the host bears (mockall's `.once()`
  beside a `fn once`), as a send never reaches a free function.

A parameter or a local called, `f()`, a closure, is `external` (T-0199): no function of the host.

Anything else (a type parameter's value, a trait object's, a closure's parameter, a method a type gets from a derive
or `Deref`) is left to the generic reader's name, as before.
shortcut: a type's whole path is resolved, its generic arguments read only for `Option`, `Result`, `Box`, `Arc`, `Rc`
and `Pin`, which are known by their last name, a host's alias of them too (`io::Result<T>`); to resolve them if a
host's own `Result` or `Arc` is no wrapper.
shortcut: a glob whose own path goes through another glob of its cycle is unknown; to read it if a host's `callers`
miss it.
shortcut: a path `T::f()` on a type outside the host is `external` when the host's `impl` is of a trait outside too
(`Uuid::from(aci)`: the type's crate has its own `From`s, only the argument tells), a blanket one, or names the type by
another path (`Vec`, `std::vec::Vec`, a host's alias), or is one of several in several files; when the trait is a
block's `use`; and when `f` is a common name, or the `impl`'s own `f` calls the `f` of a type of that path, taken for
the type's own though its generic arguments, unread, may make it another `impl`'s (libsignal's
`Option::<String>::convert_from`). A type's own `f` neither tells is taken for the trait's, and two packages two
`Cargo.toml`s rename alike are one; to read the arguments' types if a host's `callers` miss them.
shortcut: a binding of a pattern other than `let x`, `let (a, b)` or a parameter (a `match` arm's, a `for`'s, an
`if let`'s, a closure's) has no type, and an `if let`'s hides its name to the end of the enclosing block, past the
`if`; to read its scope if a host's calls after an `if let` suffer.
shortcut: `#[path = ".."]`, `#[cfg]` and `macro_rules!` are not read: a module so placed is unknown, two items of a
name under exclusive `#[cfg]`s are both candidates (a tie settles nothing), an item a macro generates is no name; to
read them if a host's calls suffer.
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

from graphe import generic

# what is outside the host is a str: its path (`glam::Affine3`, `u32`, `std` for `core` and `alloc`), OUTSIDE if
# unknown; a type evaluated (`type_of`) is OUTSIDE whatever its path
OUTSIDE = "outside"
GRAMMAR = generic.RUST.grammars[".rs"][0]
PARSER = tree_sitter.Parser(GRAMMAR)
# the nodes `_read` looks at, the others never reached from Python
EVENTS = tree_sitter.Query(GRAMMAR, """
[(mod_item) (impl_item) (trait_item) (function_item) (function_signature_item) (closure_expression) (block)
 (let_declaration) (use_declaration) (struct_item) (enum_item) (union_item) (type_item) (call_expression)
 (macro_invocation) (match_arm) (let_condition)] @node
""")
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
UNWRAP = frozenset({"unwrap", "expect", "unwrap_unchecked"})  # with `?`, give an `Option`'s or `Result`'s first argument
OPTIONAL_SAME = frozenset({"take", "as_ref", "as_mut", "clone"})  # an `Option`'s that give an `Option` of its type
# a pointer's own methods, which its pointee's of the same name do not hide (`arc.clone()` is `Arc`'s)
POINTER = {"Box": {"clone", "as_ref", "as_mut", "borrow", "borrow_mut", "into", "leak", "into_raw", "pin", "downcast"},
           "Arc": {"clone", "as_ref", "borrow", "into", "downgrade", "as_ptr", "into_raw", "get_mut", "make_mut",
                   "try_unwrap", "into_inner", "ptr_eq", "strong_count", "weak_count"},
           "Pin": {"as_ref", "as_mut", "get_ref", "get_mut", "get_unchecked_mut", "set", "into_ref", "into_inner",
                   "map_unchecked", "map_unchecked_mut", "project", "project_ref", "clone"}}
POINTER["Rc"] = POINTER["Arc"]
# a macro's `{ .. }` at an item's place is items of that place, else an expression (T-0112's)
WRAPPED = generic.RUST.wrapped


def _text(node) -> str:
    return node.text.decode("utf-8", "replace")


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
    ("tuple", types), a str (outside) or None (unknown); an expression (`Expr`) is ("type", ctx, Ty),
    ("self", rel, impl), ("outside",), ("call", ctx, names), ("fn", rel, line), ("method", e, name),
    ("field", e, name), ("index", e, i), ("unwrap", e), ("await", e) or None."""
    items: list  # (scope, kind, name, line, alias Expr): kind fn, type, trait, alias, mod
    uses: list  # (scope, names, the name it binds or "*")
    impls: list  # (scope, self Expr, trait names or None, its type's last name as written)
    methods: list  # (impl index, or ("trait", scope, name), name, line)
    returns: dict  # (line, name) -> (return Expr, async)
    fields: dict  # (scope, struct name) -> {field: Expr}
    sites: dict  # (line, name, text) -> ("local",), ("fn", rel, line), ("path", ctx, names), ("send", Expr, name)
    blankets: list  # (scope, trait names, [each bound's names, None if unread]): `impl<R: AsyncRead> Ext for R`


BARRIER = "\0"  # a function's frame: no enclosing local is seen through it


def _read(rel: str, source: bytes) -> Read:
    items, uses, impls, methods, returns, fields, sites, blankets = [], [], [], [], {}, {}, {}, []
    scope: list[str] = []
    containers: list[tuple] = [("module",)]  # the innermost item's place: module, impl, trait or fn
    impl_now: list[int | None] = []
    generics: list[set[str]] = []
    # locals: name -> ("local", Expr), ("use", names), ("item", (line, name)), ("type",) a body's own, ("hidden",)
    frames: list[dict] = []

    def ctx() -> tuple:
        return rel, tuple(scope), impl_now[-1] if impl_now else None

    def own_generics(node) -> set[str]:
        found = node.child_by_field_name("type_parameters")
        return {_text(n) for p in (found.named_children if found is not None else [])
                for n in ([p] if p.type == "type_identifier" else p.named_children[:1])
                if n.type in ("type_identifier", "identifier")}

    def typed(node):
        if node is None:
            return None
        t = node.type
        if t == "reference_type":
            return typed(node.child_by_field_name("type"))
        if t == "primitive_type":
            return _text(node)
        if t in ("array_type", "pointer_type", "unit_type"):
            return OUTSIDE
        if t == "tuple_type":
            return "tuple", tuple(typed(c) for c in node.named_children)
        arguments = ()
        if t == "generic_type":
            found = node.child_by_field_name("type_arguments")
            arguments = tuple(typed(c) for c in (found.named_children if found is not None else [])
                              if not c.type.startswith("lifetime"))
            node, t = node.child_by_field_name("type"), node.child_by_field_name("type").type
        if t not in ("type_identifier", "scoped_type_identifier", "identifier", "scoped_identifier"):
            return None
        names = _segments(_text(node))
        if names is None or len(names) == 1 and any(names[0] in g for g in generics):
            return None
        if names == ("Self",):
            return ("self",)
        bound = lookup(names[0]) if frames else None
        if bound and bound[0] == "type" or globbed() and not (bound and bound[0] == "use"):
            return None
        return "path", expand(names), arguments

    def lookup(name: str):
        """A name's binding: past a function's own frame, a nested `fn` sees its blocks' items and uses, no local."""
        crossed = False
        for frame in reversed(frames):
            if name in frame and not (crossed and frame[name][0] in ("local", "hidden")):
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

    def value(node):
        t = node.type
        if t == "identifier":
            bound = lookup(_text(node))
            return bound[1] if bound and bound[0] == "local" else None
        if t == "self":
            bound = lookup("self")
            return bound[1] if bound else None
        if t == "unary_expression" and node.children[0].type != "*":
            return None
        if t in ("reference_expression", "parenthesized_expression", "unary_expression", "type_cast_expression"):
            if t == "type_cast_expression":
                return "type", ctx(), typed(node.child_by_field_name("type"))
            inner = node.child_by_field_name("value") or (node.named_children[-1] if node.named_children else None)
            return value(inner) if inner is not None else None
        if t == "field_expression":
            field = node.child_by_field_name("field")
            on = value(node.child_by_field_name("value"))
            if field.type == "integer_literal":
                return "index", on, int(_text(field))
            return "field", on, _text(field)
        if t == "try_expression":
            return "unwrap", value(node.named_children[0])
        if t == "await_expression":
            return "await", value(node.named_children[0])
        if t == "struct_expression":
            return "type", ctx(), typed(node.child_by_field_name("name"))
        if t in ("string_literal", "raw_string_literal", "integer_literal", "float_literal", "boolean_literal",
                 "char_literal", "array_expression", "tuple_expression", "unit_expression", "range_expression"):
            return ("outside",)
        if t == "call_expression":
            function = node.child_by_field_name("function")
            if function.type == "generic_function":
                function = function.child_by_field_name("function")
            if function.type == "field_expression":
                return "method", value(function.child_by_field_name("value")), _text(function.child_by_field_name(
                    "field"))
            names = _segments(_text(function)) if function.type == "scoped_identifier" else None
            arguments = node.child_by_field_name("arguments").named_children
            if names and len(names) >= 2 and names[-2] in POINTER and names[-1] == "new" and len(arguments) == 1:
                return "wrap", names[-2], value(arguments[0])  # `Arc::new(x)`
            site = bare(_text(function)) if function.type == "identifier" else path(function) \
                if function.type == "scoped_identifier" else None
            return None if site is None or site[0] in ("local", "value") else site if site[0] == "fn" else ("call", *site[1:])
        return None

    def bare(name: str) -> tuple:
        bound = lookup(name) if frames else None
        if bound is None:
            return ("local",) if globbed() else ("path", ctx(), (name,))
        if bound[0] == "item":
            return "fn", rel, bound[1]
        return ("path", ctx(), bound[1]) if bound[0] == "use" else ("value",)

    def path(node) -> tuple | None:
        names = _segments(_text(node))
        if not names:
            return None
        bound = lookup(names[0]) if frames else None
        if bound and bound[0] == "type" or globbed() and not (bound and bound[0] == "use"):
            return ("local",)  # a body's own type, or a glob's name
        return "path", ctx(), expand(names)

    def bind(pattern, e) -> None:
        """A pattern's names in the innermost frame: `x` (its Expr), `(a, b)` (each element), others hidden."""
        if not frames or pattern is None:
            return
        if pattern.type == "identifier":
            frames[-1][_text(pattern)] = ("local", e)
        elif pattern.type == "tuple_pattern":
            for i, p in enumerate(pattern.named_children):
                bind(p, ("index", e, i) if e is not None else None)
        elif pattern.type == "mut_pattern" and pattern.named_children:
            bind(pattern.named_children[-1], e)
        else:
            hide(pattern)

    def hide(pattern) -> None:
        if not frames or pattern is None:
            return
        stack = [pattern]
        while stack:
            n = stack.pop()
            if n.type == "shorthand_field_identifier" or n.type == "identifier" and not (
                    n.parent is not None and n.parent.child_by_field_name("type") == n):
                frames[-1][_text(n)] = ("hidden",)
            # not a `match` arm's guard: `Some(e) if g(e)` binds no `g`
            stack.extend(c for i, c in enumerate(n.children) if c.is_named and n.field_name_for_child(i) != "condition"
                         and c.type not in ("scoped_identifier", "type_identifier"))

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
        return [_segments(_text(b)) for f in found if f is not None for b in f.named_children
                if b.type not in ("removed_trait_bound", "lifetime")]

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
            pending += [(node.end_byte, e) for e in exits]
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
                blankets.append((tuple(scope), _segments(_text(trait)), bounds(node, _text(on))))
            written = on  # its last name as the generic reader names its class: a block's `use X as Y` unexpanded
            while written is not None and written.type in ("reference_type", "generic_type"):
                written = written.child_by_field_name("type")
            impls.append((tuple(scope), ("type", ctx(), typed(on)), _segments(_text(trait)) if trait is not None else None,
                          _text(written).rsplit("::", 1)[-1] if written is not None else None))
            impl_now.append(len(impls) - 1)
            containers.append(("impl", len(impls) - 1))
            exits.extend([generics.pop, impl_now.pop, containers.pop])
        elif t == "trait_item":
            name = _text(node.child_by_field_name("name"))
            if item_place():
                items.append((tuple(scope), "trait", name, line(node.child_by_field_name("name")), None))
            generics.append(own_generics(node))
            impl_now.append(None)
            containers.append(("trait", name))
            exits.extend([generics.pop, impl_now.pop, containers.pop])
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
            if t == "function_signature_item":
                return
            generics.append(own_generics(node))
            modifiers = next((c for c in node.children if c.type == "function_modifiers"), None)
            returns[at] = (("type", ctx(), typed(node.child_by_field_name("return_type"))),
                           modifiers is not None and b"async" in modifiers.text)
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
            for p in parameters.named_children if parameters is not None else []:
                if p.type == "parameter" and p.child_by_field_name("type") is not None:
                    bind(p.child_by_field_name("pattern"), ("type", ctx(), typed(p.child_by_field_name("type"))))
                else:
                    hide(p)
            exits.append(frames.pop)
        elif t == "block":
            frame = {}
            declare(frame, node.named_children, rows)
            frames.append(frame)
            if node.parent is not None and node.parent.type == "for_expression":
                hide(node.parent.child_by_field_name("pattern"))
            exits.append(frames.pop)
        elif t == "let_declaration" and frames:
            declared = node.child_by_field_name("type")
            given = node.child_by_field_name("value")
            e = ("type", ctx(), typed(declared)) if declared is not None else value(given) if given is not None \
                else None
            pattern = node.child_by_field_name("pattern")
            exits.append(lambda: bind(pattern, e))  # once its value is read: `let x = x.f();`
        elif t == "match_arm" and frames:
            frames.append({})
            hide(node.child_by_field_name("pattern"))
            exits.append(frames.pop)
        elif t == "let_condition":  # once its value is read: `if let Some(f) = f(x)`
            exits.append(lambda: hide(node.child_by_field_name("pattern")))
        elif t == "use_declaration":
            out = []
            use_tree(node.child_by_field_name("argument"), (), out)
            if item_place():
                uses.extend((tuple(scope), names, binding) for names, binding in out)
            elif frames:
                for names, binding in out:
                    frames[-1][binding if binding != "*" else BARRIER + "*"] = ("use", names)
        elif t in ("struct_item", "enum_item", "union_item", "type_item"):
            if not item_place():
                return
            name_node = node.child_by_field_name("name")
            name = _text(name_node)
            generics.append(own_generics(node))
            if t == "type_item":
                items.append((tuple(scope), "alias", name, line(name_node),
                              ("type", ctx(), typed(node.child_by_field_name("type")))))
            else:
                items.append((tuple(scope), "type", name, line(name_node), None))
                body = node.child_by_field_name("body")
                own = fields.setdefault((tuple(scope), name), {})
                for f in body.named_children if body is not None and t != "enum_item" else []:
                    if f.type == "field_declaration":
                        own[_text(f.child_by_field_name("name"))] = ("type", ctx(),
                                                                       typed(f.child_by_field_name("type")))
                    elif body.type == "ordered_field_declaration_list" and f.type not in ("attribute_item",
                                                                                         "visibility_modifier"):
                        own[str(len(own))] = ("type", ctx(), typed(f))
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
                site = "send", value(function.child_by_field_name("value")), _text(name)
            else:
                return
            text = re.sub(r"\s+", "", src[node.start_byte:name.end_byte].decode("utf-8", "replace"))[:generic.TEXT]
            key = (line(name), _text(name), text)
            sites[key] = site if sites.get(key, site) == site else None  # two of one key: unknown
        # shortcut: a macro inside a macro read 3 deep, as the generic reader (T-0112); deeper if a host's suffer
        elif t == "macro_invocation" and depth < 3:
            macro = node.child_by_field_name("macro")
            tokens = next((c for c in node.named_children if c.type == "token_tree"), None)
            if tokens is None or _text(macro).rsplit("::", 1)[-1] in generic.RUST.templates:
                return
            before, after = WRAPPED
            sub = before + tokens.text + after
            tree = PARSER.parse(sub).root_node
            if tree.has_error:
                return
            # the wrapper: fn > block > let > its value, the macro's arguments
            let = tree.named_children[0].child_by_field_name("body").named_children[0]
            argument = let.child_by_field_name("value")
            starts = argument.named_children if item_place() and argument.type == "block" else [argument]
            if frames and argument.type == "block" and not item_place():  # `cfg_x! { fn g() {} } g();`
                declare(frames[-1], argument.named_children, rows + tokens.start_point[0])
            walk(starts, sub, rows + tokens.start_point[0], depth + 1)

    walk([PARSER.parse(source).root_node], source, 0, 0)
    return Read(items, uses, impls, methods, returns, fields, sites, blankets)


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

    def crate_of(rel: str) -> Crate | None:
        held = [c for c in crates if not c.folder or rel.startswith(c.folder + "/")]
        return max(held, key=lambda c: len(c.folder)) if held else None

    def base(rel: str) -> str:
        """The folder of a module file's children: `a` for `a.rs`, its own folder for `mod.rs` or a crate's root."""
        return posixpath.dirname(rel) if rel in roots or posixpath.basename(rel) == "mod.rs" else rel[:-3]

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
    for rel, r in reads.items():
        for scope, kind, name, line, alias in r.items:
            if kind == "file":
                if not scope:
                    declared[rel].add(name)
                continue
            items[rel, scope][name].append(
                ("fn", rel, line) if kind == "fn" else ("module", (rel, scope + (name,))) if kind == "mod" else
                ("alias", alias) if kind == "alias" else (kind, (rel, scope, name)))
        for scope, names, binding in r.uses:
            (globs[rel, scope].append(names) if binding == "*" else named[rel, scope][binding].append(names))

    resolving = set()
    cut, unsure = [], []  # the cycles met under the outermost call, the results left unknown under one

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
                if found is None and len(cut) > before:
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
                    if (own := explicit(r[0][1], name)) != ():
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
            first, *rest = rest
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
                elif kind in ("type", "trait"):
                    step.append(associated((kind, what), name))
            found = merge(step)
        return found

    def associated(t, name: str):
        """`T::f`: `f` of the type or trait `t`, a tuple of ("fn", rel, line) items, OUTSIDE or None."""
        if t == OUTSIDE or isinstance(t, tuple) and t[0] in ("opt", "tuple", "pointer"):
            return OUTSIDE
        m = method(t, name)
        return tuple(("fn", *line) for line in m[1:]) if isinstance(m, tuple) else m

    # the types' methods, through their `impl`s; a trait's defaults
    impl_types: dict[tuple[str, int], tuple | str | None] = {}
    traits_of: dict[tuple, set] = defaultdict(set)
    by_type: dict[tuple, dict[str, list]] = defaultdict(lambda: defaultdict(list))  # (lines, inherent)
    defaults: dict[tuple, dict[str, list]] = defaultdict(lambda: defaultdict(list))
    method_names = set()

    def self_type(rel: str, index: int | None):
        if index is None:
            return None
        if (rel, index) not in impl_types:
            impl_types[rel, index] = None  # a cycle: unknown
            impl_types[rel, index] = evaluate(reads[rel].impls[index][1])
        return impl_types[rel, index]

    @cached
    def type_of(rel: str, scope: tuple, impl: int | None, ty):
        """A written type's: ("type", key), ("trait", key), ("opt", t), ("pointer", name, t), ("future", t),
        ("tuple", ts), OUTSIDE or None."""
        if ty is None or isinstance(ty, str):
            return ty and OUTSIDE
        if ty == ("self",):
            return self_type(rel, impl)
        if ty[0] == "tuple":
            return "tuple", tuple(type_of(rel, scope, impl, t) for t in ty[1])
        _, names, arguments = ty
        last = names[-1]
        if last in OPTIONAL:
            return "opt", type_of(rel, scope, impl, arguments[0]) if arguments else None
        if last in POINTER and arguments:
            return "pointer", last, type_of(rel, scope, impl, arguments[0])
        found = walk((rel, scope), names, (rel, impl) if impl is not None else None)
        if not isinstance(found, tuple):
            return found and OUTSIDE
        kinds = [(k, w) for k, w, *_ in found if k in ("type", "trait")] + \
            [t for k, w, *_ in found if k == "alias" and isinstance(t := evaluate(w), tuple)]
        return kinds[0] if len(set(kinds)) == 1 else None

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
        if kind == "call":
            (rel, scope, impl), names = e[1], e[2]
            found = walk((rel, scope), names, (rel, impl) if impl is not None else None)
            if not isinstance(found, tuple):
                return None
            fns = [(i[1], i[2]) for i in found if i[0] == "fn"]
            if fns:
                return returned(fns)
            built = [(k, w) for k, w, *_ in found if k == "type"]  # a tuple struct `T(x)`
            return built[0] if len(built) == 1 and len(found) == 1 else None
        if kind == "wrap":
            return "pointer", e[1], evaluate(e[2])
        if kind == "method":
            t, name = evaluate(e[1]), e[2]
            if isinstance(t, tuple) and t[0] == "opt" and name in UNWRAP | OPTIONAL_SAME:
                return t[1] if name in UNWRAP else t
            if name == "clone" and isinstance(t, tuple) and t[0] in ("type", "pointer"):
                return t
            m = method(t, name)
            return returned(list(m[1:])) if isinstance(m, tuple) else None
        on = evaluate(e[1])
        if kind == "unwrap":
            return on[1] if isinstance(on, tuple) and on[0] == "opt" else None
        if kind == "await":
            return on[1] if isinstance(on, tuple) and on[0] == "future" else None
        if kind == "index":
            return on[1][e[2]] if isinstance(on, tuple) and on[0] == "tuple" and e[2] < len(on[1]) else None
        if kind == "field":
            while isinstance(on, tuple) and on[0] == "pointer":
                on = on[2]
            if not isinstance(on, tuple) or on[0] != "type":
                return None
            rel, scope, name = on[1]
            f = reads[rel].fields.get((scope, name), {}).get(e[2])
            return evaluate(f) if f is not None else None
        return None

    def returned(lines: list):
        """The type a call of these declarations returns, when they agree; an `async fn`'s a future of it."""
        types = set()
        for rel, line in lines:
            e, is_async = reads[rel].returns.get(line, (None, False))
            t = evaluate(e)
            types.add(("future", t) if is_async and t is not None else t)
        return types.pop() if len(types) == 1 else None

    def method(t, name: str):
        """`name` on a type: ("found", (rel, line), ..), OUTSIDE or None."""
        if t is None:
            return None
        if t == OUTSIDE or t[0] in ("opt", "tuple"):  # but a host's trait for a type outside it may have it
            return None if name in foreign else OUTSIDE
        if t[0] == "pointer":
            return None if name in POINTER[t[1]] else method(t[2], name)
        if t[0] == "future":
            return None
        if t[0] == "trait":
            own = defaults[t[1]].get(name, [])
            return ("found", *own) if len(own) == 1 else None
        own = by_type[t[1]].get(name, [])
        inherent = [line for line, alone in own if alone]
        chosen = inherent or [line for line, _ in own]
        if not chosen:
            chosen = [line for tr in traits_of[t[1]] for line in defaults[tr].get(name, [])]
        if not chosen:  # a blanket `impl<R: Bound> Tr for R` of a trait whose bounds the type implements
            chosen = [line for tr, needs in blanket for line in defaults[tr].get(name, [])
                      if all(b in MARKERS or b in implemented[t[1]] for b in needs)]
        if len({ids.get(line, line) for line in chosen}) == 1:
            return ("found", *chosen)
        return None

    for rel, r in reads.items():
        for owner, name, line in r.methods:
            method_names.add(name)
            if isinstance(owner, tuple):  # a trait's default
                defaults[rel, owner[1], owner[2]][name].append((rel, line))
    own_methods = {rel: defaultdict(list) for rel in reads}
    for rel, r in reads.items():
        for owner, name, line in r.methods:
            if not isinstance(owner, tuple):
                own_methods[rel][owner].append((name, line))
    def identity(module: tuple, names: tuple | None):
        """A trait's: its key, ("outside", its last name), or None (unknown)."""
        if not names:
            return None
        tr = walk(module, names, None)
        if isinstance(tr, str):
            return OUTSIDE, names[-1]
        kinds = [w for k, w, *_ in tr if k == "trait"] if isinstance(tr, tuple) else []
        return kinds[0] if len(kinds) == 1 else None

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

    implemented: dict[tuple, set] = defaultdict(set)  # a type's traits, as `identity` gives them
    blanket = []  # (a host trait, its bounds' identities)
    foreign = set()  # the methods of an `impl` of a trait, in the host, for a type outside it or unknown
    for rel, r in reads.items():
        for scope, trait, needs in r.blankets:
            tr = identity((rel, scope), trait)
            needs = [b[-1] if b and b[-1] in MARKERS else identity((rel, scope), b) for b in needs]
            if isinstance(tr, tuple) and tr[0] != OUTSIDE and None not in needs:
                blanket.append((tr, needs))
        for index, (scope, _, trait, _) in enumerate(r.impls):
            t = self_type(rel, index)
            if not isinstance(t, tuple) or t[0] != "type":
                if trait:  # `impl Ext for Result<T, E>`, `impl<T> Ext for T`: a std type's send may be one of these
                    own = own_methods[rel].get(index, [])
                    foreign.update(name for name, _ in own)
                    tr = identity((rel, scope), trait)
                    if isinstance(tr, tuple) and tr[0] != OUTSIDE:
                        foreign.update(defaults[tr])
                        lend(rel, index, tr, own)
                continue
            if trait:
                tr = identity((rel, scope), trait)
                if tr is not None:
                    implemented[t[1]].add(tr)
                if isinstance(tr, tuple) and tr[0] != OUTSIDE:
                    traits_of[t[1]].add(tr)
            for name, line in own_methods[rel].get(index, []):
                by_type[t[1]][name].append(((rel, line), trait is None))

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
            m = method(evaluate(site[1]), site[2])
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

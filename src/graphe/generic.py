"""The generic reader (T-0030, ADR 0003): the languages without a dedicated reader, read the same way by tree-sitter.
A language is data only (`Language`): its grammars by suffix, a query of ours per grammar, the method names
never linked by name, and, for C/C++'s macros and C#'s `#if`, whether a file with errors is read and what is
blanked first. The reading, the owner of a call, the `Class.method` naming and the linking are written once.

The queries follow one capture convention (docs/readers.md): `@function`, `@method`, `@class`, each with its
`@name`; `@call` for `f()`, `@send` for `x.m()`; `@reference` for `new C()`, `extends C`; `@receiver` for a method's
type when it is declared outside it (Kotlin's `fun T.f()`); `@action` for an entry point's action outside any function (PHP's
`case 'x':`), its body's uses its own, one without a body leading to the next (`dispatches`, sure). A use belongs to
the innermost definition that contains it; a function in
a `@class` is its method; a method's class is its `@receiver`, or else the innermost `@class` that contains it; a
`@class` in a `@class` is `Outer.Inner` (T-0043), its methods `Outer.Inner.m`. `@qualifier` on a send is what it is
sent on (Rust's `T::f()`, Java's and Kotlin's `C.f()`): its last name, if it is a path of names. `@extension` on a
`@class` (Rust's `impl`): a class the file only extends, the host's only if another capture declares it, and joined
to that declaration when one file holds it (T-0102), unless `@outside` (`impl<T> Tr for T`), which no reference
reaches either; an `@outside` `@class` that extends nothing is named by a type it is not (Java's anonymous class,
T-0103), no reference's target nor a qualifier's class. `@abstract` (T-0081): a method without a body, Java's or
Kotlin's abstract or an interface's, a Swift protocol's requirement. `@base` on a `@reference`: a base list's, its heir the `@receiver` (Swift's `extension B: P`), or else the class that holds it.
`@suite` on a `@function` (T-0105): a name its `@name` is qualified by, gtest's `TEST_F(S, A)` the function `S.A` when the
language's `tests` takes its macro (`[c] test_macros` of graphe.toml, T-0144), no other capture of its node's; no call reaches it, a function being reached by its whole name.
`@package` and `@import` (T-0140), their `@name` a path: a file's package (Java's, Kotlin's) and an import (`a.b.C`,
`a.b.C as D`, `a.b.*`); a file whose query captures `@import` references only the host's classes it sees (`_seen`).
`@local` on a `@function` (T-0104): one in a function (Swift's nested `func`), no member, so no send's candidate, no
`C.f()`'s, overriding nothing; a bare call of its file reaches it by name (T-0152), rspec's `let(:x)` likewise. A language's `locals` (T-0137), the grammar's
`locals.scm`: a reference no local binds, and no other capture's name, is a `@call` (Ruby's bare `b`).

- a node per file, function, method (`Class.method`), abstract (`Class.method`), class and action; the definitions of
  one kind and name in a file are one
  (Rust's `struct T` and its `impl T`, Java's overloads), and a class a file only extends is no node when one other
  file declares it: its file and, by name, that class contain its methods, its blocks that class's `also` for the
  core (T-0102); a language's `members` (C++'s `T::f`, Swift's `extension T`) are contained so too by the one class of
  their receiver's name in another file (T-0130); the ids carry the extension (`a_t_go`);
- every link a call, a send or a reference makes is by the name alone (INFERRED), and only when the name has a single definition in the
  language (or family: C/C++, Java/Kotlin): a call or a send to a function or a method (an `apart` language, PHP: a
  call to a function, a send to a method), a reference to a class. A send never links a common name, unless its
  qualifier names a class of the host: then its candidates are that class's methods of the name only, linked by
  name when one is left (T-0080). A method `overrides` the abstract of its name in its class or a direct base
  (INFERRED); a declaration settles a tie only: several definitions that all override it, or none, link the call to
  it (T-0081). A bare call prefers, before that tie, the candidates of its caller's class, then those of its caller's
  file it can reach: its functions, the methods of the caller's class or of one enclosing it (T-0148).
  Each call or send is a site: `ours?`, `ambiguous`, `common` or `external` (no definition of that name);
- a language's files are read over processes from `SPLIT_BYTES` (T-0092, ADR 0005), the linking on their results
  in their order;
- a file that does not parse is skipped and named on stderr, unless the language is `tolerant` (C's macros, C#'s
  `#if`, Swift's newer syntax, Rust's `dyn 'a + Trait`);
- a macro's arguments, tokens to the grammar, are parsed again as an expression when the query captures them
  (`@tokens`, in the language's `wrapped` text, but its `templates`, Rust's `quote!`): their uses are the
  enclosing definition's (T-0112).
"""

from __future__ import annotations

import functools
import os
import re
import sys
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from typing import NamedTuple

import tree_sitter
import tree_sitter_c
import tree_sitter_c_sharp
import tree_sitter_cpp
import tree_sitter_java
import tree_sitter_kotlin
import tree_sitter_php
import tree_sitter_ruby
import tree_sitter_rust
import tree_sitter_swift

from graphe import root as graphe_root


class Language(NamedTuple):
    name: str
    grammars: dict[str, tuple[tree_sitter.Language, str]]  # suffix -> (grammar, query)
    common: frozenset[str]  # method names never linked from a send
    tolerant: bool = False  # a file that does not parse is read, not skipped (C's macros, C#, Swift, Rust)
    erased: re.Pattern[bytes] | None = None  # what it matches is blanked before parsing (one line, columns kept)
    # T-0143: what it matches is blanked, its lines kept, when the file and it alone in `wrapped` do not parse (C's)
    unread: re.Pattern[bytes] | None = None
    # a name the grammar takes for a keyword (PHP's `class readonly`, T-0145; C#'s `bool async`, T-0207): what it
    # matches but spaces is parsed as `_`s, read as itself
    renamed: re.Pattern[bytes] | None = None
    apart: bool = False  # a call is linked to a function only, a send to a method only (PHP)
    # T-0199: a function directly in such a node (a `block`) of a function or a method is a function of its own and
    # `@local`, no member, and a call is linked to a function only (Rust); a send to either, as an `impl dyn T`'s or an
    # `impl Tr for f32`'s methods are functions, the type no class
    nested: str | None = None
    folded: bool = False  # its function, method and class names are linked whatever their case (PHP, T-0145)
    # a method by `@receiver` in another file than its class is that class's member (C++'s `T::f`, Swift's
    # `extension T`; not Kotlin's `fun T.f()`), contained by it too (T-0130)
    members: bool = False
    # a locals query (the grammar's `locals.scm`, T-0137): a `@local.reference` no `@local.definition` before it in its
    # `@local.scope` binds (one whose `local.scope-inherits` is false sees no outer one) is a bare call (Ruby's `b`)
    locals: str = ""
    # the text around a piece of code that puts it in a function's body, to parse it again: a macro's arguments (its
    # query's `@tokens`) as an expression (Rust's, T-0112), an `unread` match as a statement (C's, T-0143)
    wrapped: tuple[bytes, bytes] = (b"", b"")
    templates: frozenset[str] = frozenset()  # the macros whose arguments are code to generate: not parsed again
    # T-0131: the nodes whose child macro holds items in its braces, defined at its place (Rust's module, `impl` and
    # trait bodies): `cfg_rt! { pub fn spawn() {..} }`
    places: frozenset[str] = frozenset()
    # the macros whose `@suite` capture is a test (gtest's, T-0105), `@_test`; `test_macros` of graphe.toml (T-0144)
    tests: re.Pattern[str] | None = None


class Definition(NamedTuple):
    kind: str  # function, method, class, action, abstract (a method without a body, T-0081)
    name: str  # `f`, `T.m`, `T`, `liste`
    line: int
    extension: bool = False  # a class this file only extends (Rust's `impl T`, `impl Tr for Vec<X>`), declares nowhere
    outside: bool = False  # an extension of no type of the host (Rust's `impl<T> Tr for T`), never joined (T-0102)
    lines: tuple[int, ...] = ()  # the line of each capture it merges (two `impl T` of a file), T-0102
    local: bool = False  # a function in a function (Swift's nested `func`), no member: only a bare call reaches it
    # T-0157: an `overload` is one declaration of a function, method or abstract its file declares several times (Java's
    # overloads, Rust's `fmt` of two `impl`s): `of` its group's kind, `index` its rank in the file (from 1), `arity` its
    # parameters' count, None when a default, a variadic, a receiver or a `self` leaves it open
    of: str = ""
    index: int = 0
    arity: int | None = None


TEXT = 60  # a call's or a send's text is cut there (the Java reader finds a send's receiver by it, T-0181)


STEPS = 50  # T-0214: a longer chain (a generated file's) is not read
CS_VARS = 10  # nor a `var` of a `var`'s value, so many times
CS_PATH = re.compile(r"(?:\w+[?!]*\.)*\w+[?!]*")


class Use(NamedTuple):
    kind: str  # call, send, reference; dispatches: from an action without a body (owner) to the next one (name)
    name: str  # the bare name used
    line: int
    owner: Definition | None  # None: the file
    text: str  # what is used, up to its name (`x.y.m`)
    qualifier: str | None = None  # the last name it is sent on (`T` for `a::T::f`, `Inner` for `Outer.Inner.f()`)
    heir: str | None = None  # a base list's: the class that inherits the name (`C` for `class C extends B`, T-0081)
    arity: int | None = None  # a call's or a send's arguments' count, None when unread (T-0157); a C# base's types'
    labels: tuple[str, ...] | None = None  # a Swift send's arguments': "_" without one, "{" a trailing closure (T-0206);
    # `_cs_arguments` of a C# call, `_cs_kinds` of a C# method's `header` (T-0214)
    # what binds the C# local or parameter a send starts with, None when it is none (T-0208): its `_cs_type`, or the
    # value a `var` is given (T-0214), a lambda's parameter (T-0219)
    bound: str | Value | None = None
    on: Value | None = None  # what a C# send is on, when that is no path of names: `x.F()` for `x.F().M()` (T-0214)
    gives: tuple[tuple[str, tuple[str, ...] | None], ...] = ()  # `_cs_gives` of a C# method's `header` (T-0219)


class Value(NamedTuple):
    """T-0214: a C# value by what it is read from, `x.y` in `x.y.F(1)?.p.G()`, then a step for each `.F(..)` and `.p`."""
    text: str  # `x`, `this.x.y`, `C`; "" for a bare call's, or when `bound` is its type: `new C()`, `(C)x`
    bound: str | Value | None  # of the first name of `text`, as a use's
    steps: tuple[Step, ...] = ()
    # T-0219: not what the last step returns, but what it gives a lambda's parameter: the lambda's place among the
    # arguments, or its name (`f: x => ..`), the parameter's place in the lambda, and their count
    given: tuple[int | str, int, int] | None = None


class Step(NamedTuple):
    name: str
    call: bool
    arity: int | None = None  # and `labels`, as a use's
    labels: tuple[str, ...] | None = None
    awaited: bool = False


DEFINITIONS = ("function", "method", "class", "action", "abstract")
OVERLOADABLE = ("function", "method", "abstract")  # T-0157: a file may declare one several times
# T-0157: a declaration's parameter list (Java, C#, C/C++ in its declarator, Kotlin, Rust, Ruby, PHP), else Swift's
# parameters, its own children; a call's arguments (Kotlin's and Swift's in a `call_suffix`, beside a trailing lambda).
_PARAMETER_LISTS = {"formal_parameters", "parameter_list", "parameters", "function_value_parameters",
                    "method_parameters"}
_ARGUMENT_LISTS = {"argument_list", "arguments", "value_arguments"}
_BODIES = {"block", "compound_statement", "function_body", "class_body", "statements", "body_statement"}
# open: a default (`= 0`), a variadic (`...`, `vararg`, `params`), C#'s extension receiver (`this`), Rust's `self`
_OPEN = re.compile(r"=|\.\.\.|\b(?:vararg|params|this|self)\b")


def _child(node: tree_sitter.Node, types: set[str], depth: int = 3) -> tree_sitter.Node | None:
    """The first node of one of `types` under `node`, breadth first, `depth` levels down, no body entered."""
    level = [node]
    for _ in range(depth):
        level = [c for n in level for c in n.named_children if c.type not in _BODIES]
        if found := next((c for c in level if c.type in types), None):
            return found
    return None


def _parameters(node: tree_sitter.Node) -> int | None:
    """T-0157: a declaration's parameters' count; None when it is open (a default, a variadic, a receiver) or unread.
    shortcut: by the text, so a `=` or `this` in a parameter's type (a C++ template's default) leaves it open too."""
    found = _child(node, _PARAMETER_LISTS)
    parameters = found.named_children if found is not None else         [c for c in node.named_children if c.type == "parameter"] if node.type == "function_declaration" else None
    if parameters is None or _OPEN.search(found.text.decode("utf-8", "replace") if found is not None else
                                          " ".join(p.text.decode("utf-8", "replace") for p in parameters)):
        return None
    counted = [p for p in parameters if "parameter" in p.type and "modifiers" not in p.type]
    if len(counted) == 1 and counted[0].text.strip() == b"void":  # C's `f(void)`
        return 0
    return len(counted)


def _takes(node: tree_sitter.Node) -> str:
    """T-0208: the arguments' counts a C# method with an open list takes: `1-3`, or `1-` with a `params`; ` this` after
    an extension method's, the one it extends counted."""
    found = node.child_by_field_name("parameters")
    counted = [p for p in found.named_children if p.type == "parameter"] if found is not None else []
    least = sum(all(c.type != "=" for c in p.children) for p in counted)
    most = "" if found is None or any(c.type == "params" for c in found.children) else len(counted)
    return f"{least}-{most}" + " this" * (counted != [] and any(c.text == b"this" for c in counted[0].children))


def _arguments(node: tree_sitter.Node) -> int | None:
    """T-0157: a call's arguments' count, a trailing lambda one of them (Kotlin's `f(a) { }`, Swift's); None when
    unread or spread (`*xs`)."""
    found = node.child_by_field_name("arguments")
    if found is None or found.type not in _ARGUMENT_LISTS:
        found = _child(node, _ARGUMENT_LISTS, 2)
    holder = found.parent if found is not None else _child(node, {"call_suffix"}, 1)
    if holder is None:
        return None
    arguments = [c for c in found.named_children if not c.type.startswith(("comment", "preproc"))] \
        if found is not None else []  # `preproc_`: C#'s `#pragma`, `#region`
    if any("spread" in a.type or a.text.startswith(b"*") for a in arguments):
        return None
    lambdas = sum("lambda" in c.type for c in holder.named_children) if holder is not node else 0
    outer = node.parent  # Kotlin's `f(a) { }`: a call of the call and its lambda
    if outer is not None and outer.type == node.type and outer.named_children[0] == node:
        lambdas += sum("lambda" in c.type for c in outer.named_children)
    return len(arguments) + lambdas


def _type_arguments(name: tree_sitter.Node) -> int | None:
    """T-0205: a C# base's type arguments' count (`C<int>`), None without any, and in another language."""
    whole = name.parent
    return len([c for c in whole.children[-1].named_children if c.type != "comment"]) \
        if whole.type == "generic_name" else None


def _branched(node: tree_sitter.Node, original: bytes) -> bool:
    """T-0211: whether an `#if` is among a C# call's own arguments, not in a block or a call in one of them: both its
    branches are read, so their count is not known."""
    found = node.child_by_field_name("arguments")
    for m in IF.finditer(original, found.start_byte, found.end_byte) if found is not None else ():
        inner = found.descendant_for_byte_range(m.start(), m.start())
        while inner != found and inner.type not in ("argument_list", "block", "initializer_expression", "switch_expression"):
            inner = inner.parent
        if inner == found:
            return True
    return False


def _labels(node: tree_sitter.Node) -> tuple[str, ...]:
    """T-0206: a Swift call's arguments' labels, `Use.labels`."""
    suffixes, outer = [node.named_children[-1]], node.parent
    if outer.type == node.type and outer.named_children[0] == node:  # `let y = x.m(a) { }`: a call of the call
        suffixes += [s for s in outer.named_children[1:] if s.named_children[0].type != "value_arguments"]
    labels, before = [], None
    for c in (c for s in suffixes for c in s.named_children):
        if c.type == "value_arguments":
            labels += [next((n.text.decode("utf-8", "replace") for n in a.named_children
                             if n.type == "value_argument_label"), "_")
                       for a in c.named_children if a.type == "value_argument"]
        elif c.type == "lambda_literal":  # `{ } onError: { }`
            labels.append(before.text.decode("utf-8", "replace") if before and before.type == "simple_identifier" else "{")
        before = c
    return tuple(labels)


# T-0208: where a C# class's member is declared, the last four with the parameters of a primary constructor
_CS_MEMBERS = {"field_declaration", "event_field_declaration", "property_declaration", "event_declaration",
               "class_declaration", "struct_declaration", "record_declaration", "interface_declaration"}
# where a local is seen, a parameter's declaration included; a statement alone (`if (a) b(out var x);`) is one too
_CS_SCOPES = _CS_MEMBERS | {
    "compilation_unit", "declaration_list", "block", "switch_section", "switch_expression_arm", "lambda_expression",
    "anonymous_method_expression", "for_statement", "foreach_statement", "while_statement", "do_statement",
    "using_statement", "fixed_statement", "catch_clause", "query_expression", "arrow_expression_clause",
    "accessor_declaration", "local_function_statement", "method_declaration", "constructor_declaration",
    "destructor_declaration", "operator_declaration", "conversion_operator_declaration", "indexer_declaration",
    "delegate_declaration"}


def _cs_scope(node: tree_sitter.Node) -> tree_sitter.Node:
    """T-0208: the node a C# local, parameter or type parameter is seen in: a pattern's or an `out`'s is its statement's
    block, but in a loop; a `switch`'s sections are one block, but for a `case`'s pattern."""
    while node.type not in _CS_SCOPES:
        above = node.parent
        if above is None:  # a misread file's root
            break
        if node.type.endswith("_statement") and above.type not in ("block", "labeled_statement", "global_statement"):
            return above.parent if above.type == "switch_section" else node
        node = above
    return node


def _cs_type(node: tree_sitter.Node) -> str:
    """T-0208: the type a C# declaration writes, or its `new C(..)`: `N.C`, `C`2` with two type arguments, `C?`; "" when
    there is none to read, an array's, a tuple's, `Outer<T>.C`."""
    built = node.type == "variable_declarator"
    found = (node.parent if built else node).child_by_field_name("type")
    if found is not None and found.type == "implicit_type" and built:
        value = [c for c in node.named_children if c.type != "comment"][-1]
        found = value.child_by_field_name("type") if value.type == "object_creation_expression" else None
    return _cs_named(found)


def _cs_named(found: tree_sitter.Node | None) -> str:
    """`_cs_type` of a type's node."""
    optional = ""
    while found is not None and found.type in ("nullable_type", "ref_type", "scoped_type"):
        optional = optional or "?" * (found.type == "nullable_type")
        found = found.child_by_field_name("type")
    if found is None or found.type not in ("identifier", "generic_name", "qualified_name", "alias_qualified_name"):
        return ""
    name = found if found.type in ("identifier", "generic_name") else found.child_by_field_name("name") or found
    rank = f"`{_type_arguments(name.named_children[0]) or 0}" if name.type == "generic_name" else ""
    end = name.named_children[0].end_byte if rank else found.end_byte
    path = re.sub(r"\s+", "", found.text[:end - found.start_byte].decode("utf-8", "replace"))
    return "" if "<" in path else path + rank + optional


CS_ARGUMENTS = {"lambda_expression": "=>", "anonymous_method_expression": "=>", "string_literal": '"',
                "verbatim_string_literal": '"', "raw_string_literal": '"', "interpolated_string_expression": '"',
                "integer_literal": "0", "real_literal": "0", "boolean_literal": "0", "character_literal": "0",
                "typeof_expression": "Type"}
CS_PARAMETERS = {"Expression": "=>", "Func": "=>", "Action": "=>", "Predicate": "=>", "string": '"', "String": '"',
                 "object": "object", "Type": "Type"}


def _cs_arguments(call: tree_sitter.Node, given: bool) -> tuple[int, tuple[str, ...] | None]:
    """T-0214: what tells the overload a C# call is of: its arguments' count, then `<` when it has type arguments,
    `M<int>(..)` (T-0211), and what each argument is, `=>` a lambda, `()` one with no untyped parameter, which C# 10
    gives to an `object` too (T-0219), `"` a string, `0` a number or a boolean, `Type` a `typeof(..)`, "" any other; None
    when there is nothing to tell."""
    kinds, known = [], False
    for a in call.child_by_field_name("arguments").named_children:
        if (kind := a.type) != "argument":
            if not kind.startswith(("comment", "preproc")):  # misread
                kinds.append("")
            continue
        parts = a.children
        kinds.append(CS_ARGUMENTS.get(parts[-1].type, "") if parts else "")
        if kinds[-1] == "=>" and all(c.type != "implicit_parameter" and (c.type != "parameter_list" or all(
                p.child_by_field_name("type") is not None for p in c.named_children if p.type == "parameter"))
                for c in parts[-1].named_children):
            kinds[-1] = "()"
        known = known or kinds[-1] != ""
    if known and any(a.child_by_field_name("name") is not None for a in call.child_by_field_name("arguments").named_children):
        known = False
    return len(kinds), ("<",) * given + tuple(kinds) * known or None


def _cs_own(method: tree_sitter.Node) -> set[str]:
    """The names of a C# method's type parameters."""
    own = method.child_by_field_name("type_parameters")
    return {p.child_by_field_name("name").text.decode("utf-8", "replace") for p in own.named_children
            if p.type == "type_parameter"} if own is not None else set()


def _cs_kinds(method: tree_sitter.Node) -> tuple[str, ...]:
    """T-0214: what each parameter of a C# method takes, as `_cs_arguments` says it, `object` and `T`, a type parameter of
    its own, too, `:C` for any other named type (T-0219), else ""; an extension's receiver by its `_cs_type`."""
    found, kinds, own = method.child_by_field_name("parameters"), [], _cs_own(method)
    for p in found.named_children if found is not None else ():
        if p.type == "parameter":
            of = p.child_by_field_name("type")
            if not kinds and any(c.text == b"this" for c in p.children):
                kinds.append(_cs_named(of))
                continue
            while of is not None and of.type == "nullable_type":
                of = of.child_by_field_name("type")
            name = "" if of is None else (of.named_children[0] if of.type == "generic_name" else of).text.decode(
                "utf-8", "replace").rpartition(".")[2]
            kinds.append("T" if name in own else CS_PARAMETERS.get(name) or (
                "0" if of is not None and of.type == "predefined_type" else f":{name}" if name.isidentifier() else ""))
    return tuple(kinds)


def _cs_gives(method: tree_sitter.Node) -> tuple[tuple[str, tuple[str, ...] | None], ...]:
    """T-0219: each parameter of a C# method, its name and the `_cs_type`s of what it gives a lambda, `C` for an
    `Action<C>`, a `Func<C, R>`, an `Expression` of one; "" for a type parameter of its own, None when it is no such."""
    found, given, own = method.child_by_field_name("parameters"), [], _cs_own(method)
    for p in found.named_children if found is not None else ():
        if p.type != "parameter":
            continue
        of, types = p.child_by_field_name("type"), None
        while of is not None and of.type in ("nullable_type", "qualified_name", "generic_name"):
            if of.type != "generic_name":
                of = of.child_by_field_name("type" if of.type == "nullable_type" else "name")
                continue
            name, held = of.named_children[0].text, [c for c in of.named_children[-1].named_children if c.type != "comment"]
            if name in (b"Action", b"Func", b"Predicate"):
                types = tuple("" if re.match(r"\w*", t)[0] in own else t
                              for t in map(_cs_named, held[:-1] if name == b"Func" else held))
            of = held[0] if name == b"Expression" and held else None
        named = p.child_by_field_name("name")
        given.append(("" if named is None else named.text.decode("utf-8", "replace"),
                      () if of is not None and of.text == b"Action" else types))
    return tuple(given)


def _cs_returned(method: tree_sitter.Node) -> str:
    """T-0214: `_cs_type` of what a C# method returns, after a `Task<C>`'s own that of its `C`: "Task`1 C"; "" for a type
    parameter of its own."""
    found = method.child_by_field_name("returns")
    typed = _cs_named(found)
    if re.fullmatch(r"(?:[\w.]*\.)?(?:Value)?Task`1", typed):
        typed += f" {_cs_named(found.named_children[-1].named_children[0])}" if found.type == "generic_name" else ""
    return "" if re.split(r"[ ?]", typed.rstrip("?"))[-1] in _cs_own(method) else typed


USES = ("call", "send", "reference")
# T-0140: a file's package and imports, uses of no owner that link nothing; T-0197: an `alias` too (C#'s `using X = Y;`),
# and, for the C# reader (T-0198), a class opened (`static`), the name a `member` declares (with its owner), a base no
# class of the host's (`foreign`), a namespace opened (`using`, T-0201) and a declaration's `header` (T-0205: its node's
# type and the `HEADER` parts of it, with its parameters' count, its owner itself, or its class when it has no body); a
# `static` and a `using` for every file by their qualifier, `global`
# `member` with its type, `parameter`, a function's, and `modifier`, a word on its owner: the Swift reader's (T-0206);
# C#'s `member` has its type too, its text where it is declared and its `HEADER` parts (T-0208)
SCOPES = ("package", "import", "alias", "static", "using", "member", "foreign", "header", "parameter", "modifier")
ROLES = {r: i for i, r in enumerate(DEFINITIONS + USES + SCOPES)}
HEADER = {"modifier", "type_parameter_list", "explicit_interface_specifier"}
# T-0205: in a class's header, an `#if` branch that is not one more interface (`, IFoo`, `: IFoo`)
VARIED = re.compile(rb"(?m)^[ \t]*#[ \t]*(?:if|elif|else)\b.*\n\s*(?!:\s*I[A-Z][a-z])[^,\s{#]")
IF = re.compile(rb"(?m)^[ \t]*#[ \t]*if\b")  # T-0211: in a method's, its parameters' count is not known
# T-0092: a language's files are read over 8 processes from 4 MB, as their parse weighs more than their count. On an
# idle machine, a host of a language's first k files, the split off then on (medians of five to seven): 8 workers
# started from the build's process cost about 0.55 s; Go broke even between 2.94 and 4.58 MB (800 and 1200 of gitea's
# files), C/C++ between 3.98 and 9.14 MB (200 and 400 of protobuf's). 8 workers were the fastest on gitea, 4, 12 and
# 16 slower, 4 and 8 within the noise on protobuf (ADR 0005).
# shortcut: one threshold in bytes for every language, though their parse per byte differs (the two windows meet
# between 3.98 and 4.58 MB only); to weigh each language's time per byte if a host's split loses.
# shortcut: each language decides alone, so one beside a larger one splits too (protobuf's Java and C#: 0.15 s lost,
# libsignal's Rust: no gain); to split the largest only if a host loses more.
SPLIT_BYTES = 4_000_000
SPLIT_WORKERS = 8

# The functions of a trait without a body (`fn sides(&self);`) are not captured: they would make each name ambiguous.
# A call with a turbofish (`f::<T>(x)`, `x.f::<T>()`) is a call of its name too (T-0131).
# An `impl` is `@extension`; one of a type parameter (`impl<T> Tr for T`), of a path into the standard library
# (`impl Tr for std::time::Duration`) or of a type of the prelude (`impl<T> Tr for Vec<T>`) is `@outside` too, as it
# extends no type of the host (T-0102). Only the shapes the `impl` pattern captures: `impl Tr for std::cell::RefCell<X>`
# is no class, as before.
# Another crate's type (`impl Tr for uuid::Uuid`, `use uuid::Uuid;`) is told from the host's by the Rust reader (T-0184).
_RS_PATH = "(scoped_type_identifier path: (_) @path name: (type_identifier) @name)"
_RS_PRELUDE = '(#match? @name "^(Box|Option|Result|String|Vec)$")'
RUST_QUERY = """
(function_item name: (identifier) @name) @function
[(struct_item name: (type_identifier) @name)
 (enum_item name: (type_identifier) @name)
 (union_item name: (type_identifier) @name)
 (trait_item name: (type_identifier) @name)] @class
(impl_item type: [
  (type_identifier) @name
  (generic_type type: (type_identifier) @name)
  (scoped_type_identifier name: (type_identifier) @name)
  (reference_type type: [
    (type_identifier) @name
    (generic_type type: (type_identifier) @name)
    (scoped_type_identifier name: (type_identifier) @name)])]) @class @extension
(impl_item type_parameters: (type_parameters (type_parameter name: (type_identifier) @parameter))
  type: [(type_identifier) @name (reference_type type: (type_identifier) @name)]
  (#eq? @parameter @name)) @class @extension @outside
(impl_item type: [_PATH (reference_type type: _PATH)]
  (#match? @path "^(::)?(std|core|alloc)(::|$)")) @class @extension @outside
(impl_item type: [(type_identifier) @name (generic_type type: (type_identifier) @name)
  (reference_type type: [(type_identifier) @name (generic_type type: (type_identifier) @name)])]
  _PRELUDE) @class @extension @outside
(call_expression function: [(identifier) @name (generic_function function: (identifier) @name)]) @call
(call_expression function: [(field_expression field: (field_identifier) @name)
  (generic_function function: (field_expression field: (field_identifier) @name))]) @send
(call_expression function: [(scoped_identifier path: (_)? @qualifier name: (identifier) @name)
  (generic_function function: (scoped_identifier path: (_)? @qualifier name: (identifier) @name))]) @send
(struct_expression name: [
  (type_identifier) @name
  (scoped_type_identifier name: (type_identifier) @name)]) @reference
(macro_invocation macro: [(identifier) @name (scoped_identifier name: (identifier) @name)] (token_tree) @tokens)
""".replace("_PATH", _RS_PATH).replace("_PRELUDE", _RS_PRELUDE)

# The common names: the standard library's and the usual crates' (tokio, futures, http) that one function of
# libsignal would collect from every `Vec::with_capacity`, `std::future::ready`, `f.debug_struct(..).field` (T-0032,
# `check`'s most frequent sends linked by name, from `field` to `builder` below); the others, from `take` on, are
# guessed: the std traits' and iterators' methods. shortcut: a hand-kept list; to extend when `check` shows a
# standard name among the most frequent sends linked by name (`ours?`) on a host.
RUST = Language("rust", {".rs": (tree_sitter.Language(tree_sitter_rust.language()), RUST_QUERY)}, frozenset({
    "new", "default", "clone", "len", "is_empty", "push", "pop", "get", "get_mut", "insert", "remove", "contains",
    "iter", "iter_mut", "into_iter", "map", "and_then", "ok_or", "unwrap", "expect", "to_string", "to_owned", "from",
    "into", "as_ref", "as_str", "fmt", "eq", "cmp", "hash", "next", "collect", "write", "read", "extend", "clear",
    "field", "as_slice", "ok", "err", "decode", "transpose", "with_capacity", "ready", "recv", "channel", "is_none",
    "then", "concat", "null", "timeout", "current", "as_secs", "as_millis", "status", "any", "sort", "as_mut",
    "as_pin_mut", "builder", "take", "encode", "send", "is_some", "spawn", "block_on", "lock", "join", "to_vec",
    "try_from", "try_into", "parse", "split", "chain", "filter", "fold", "find", "zip", "copied", "cloned", "flatten",
    "unwrap_or", "unwrap_or_default", "unwrap_or_else", "map_err", "context", "with_context", "run", "call", "poll",
    "checked_add", "checked_sub", "first", "fill"}),
    # Grammar 0.24.2 rejects a lifetime first in a trait object (`dyn 's + FnOnce(..)`): 1 of libsignal's 612 files,
    # read all the same (T-0040). shortcut: a Rust file that does not parse is not named on stderr; to name it if a
    # host's garbage shows.
    tolerant=True,
    # T-0112: a macro's arguments are parsed again as the value of a `let` (a `[..]` an array, a `{..}` a block);
    # `quote!` and its kin hold code to generate, no call of their function, `cfg!` a condition (`any(unix, test)`). shortcut: a hand-kept list; to extend
    # when a host's code-generating macro gives calls that are no one's.
    wrapped=(b"fn __graphe__() { let _ = ", b"; }"), templates=frozenset({"quote", "parse_quote", "quote_spanned", "cfg"}),
    places=frozenset({"source_file", "declaration_list"}), nested="block")

# A method without a body, abstract or an interface's, is `@abstract` (T-0081), a native one none (its body is in C or
# Rust, libsignal's JNI); a constructor is the method `C.C`. An anonymous class's body (T-0103) is a `@class` named by
# the type it builds, `A.Runnable` in `A`, `@outside` as no type of the host: no reference reaches it, the `new`
# before its body stays the enclosing definition's. shortcut: two anonymous `Runnable`s of a class are one, and one with
# a nested class `A.Runnable`, its line the first one's (the others' lines their enclosing method's for `affected`); to
# number them if a host's `explain` needs them apart. shortcut: the type it builds is
# no base of it, so its methods override nothing (protobuf: 12 `overrides` lost, `AllocatedBuffer`'s own anonymous
# subclass); to make it a `@base` of the body if a host's calls through a declaration stay ambiguous.
JAVA_QUERY = """
[(class_declaration name: (identifier) @name)
 (interface_declaration name: (identifier) @name)
 (enum_declaration name: (identifier) @name)
 (record_declaration name: (identifier) @name)] @class
(method_declaration name: (identifier) @name body: (block)) @method
((method_declaration name: (identifier) @name !body) @abstract (#not-match? @abstract "\\\\bnative\\\\b"))
(constructor_declaration name: (identifier) @name) @method
(object_creation_expression type: [
  (type_identifier) @name
  (scoped_type_identifier (type_identifier) @name .)
  (generic_type [(type_identifier) @name (scoped_type_identifier (type_identifier) @name .)])] (class_body) @class @outside)
(method_invocation !object name: (identifier) @name) @call
(method_invocation object: (_) @qualifier name: (identifier) @name) @send
(object_creation_expression type: [
  (type_identifier) @name
  (scoped_type_identifier (type_identifier) @name .)
  (generic_type [(type_identifier) @name (scoped_type_identifier (type_identifier) @name .)])]) @reference
(superclass [
  (type_identifier) @name
  (scoped_type_identifier (type_identifier) @name .)
  (generic_type [(type_identifier) @name (scoped_type_identifier (type_identifier) @name .)])]) @reference @base
(super_interfaces (type_list [
  (type_identifier) @name
  (scoped_type_identifier (type_identifier) @name .)
  (generic_type [(type_identifier) @name (scoped_type_identifier (type_identifier) @name .)])])) @reference @base
(extends_interfaces (type_list [
  (type_identifier) @name
  (scoped_type_identifier (type_identifier) @name .)
  (generic_type [(type_identifier) @name (scoped_type_identifier (type_identifier) @name .)])])) @reference @base
(package_declaration [(identifier) (scoped_identifier)] @name) @package
"""

# The common names: the JDK's (and JRuby's `newString`) that one method of protobuf would collect from every
# `s.getBytes`, `clazz.getMethod`, `buffer.flip`, `map.keySet` (T-0033, `check`'s most frequent sends linked by name,
# from `getBytes` to `getPackage` below); the others are guessed: the methods of the collections, `Object`,
# `String`, `Optional`, the streams, the threads, the boxed numbers and `Arrays`. shortcut: a hand-kept list; to
# extend when `check` shows a standard name among the most frequent sends linked by name (`ours?`) on a host.
JAVA = Language("java", {".java": (tree_sitter.Language(tree_sitter_java.language()), JAVA_QUERY)}, frozenset({
    "get", "set", "add", "put", "remove", "size", "isEmpty", "contains", "equals", "hashCode", "toString", "length",
    "append", "close", "build", "of", "valueOf", "apply", "accept", "run", "call", "next", "hasNext", "stream",
    "map", "filter", "collect", "forEach", "getName", "getValue", "getKey", "clear", "addAll", "format",
    "getBytes", "getMethod", "keySet", "flip", "remaining", "startsWith", "endsWith", "newString", "array",
    "hasArray", "arrayOffset", "slice", "replace", "push", "emptySet", "empty", "loadClass", "getPackage",
    "entrySet", "values", "iterator", "charAt", "substring", "indexOf", "trim", "split", "compareTo", "getClass",
    "isPresent", "orElse", "ifPresent", "println", "print", "write", "read", "flush", "start", "join", "getMessage",
    "intValue", "longValue", "parseInt", "asList", "sort", "copyOf", "max", "min"}),
    # T-0195: the grammar (0.23.5) does not read an annotation before `...` (`@Nullable Object @Nullable ... args`):
    # guava's `Preconditions.java` and 12 others were skipped whole. shortcut: one on another line than its `...`, or
    # with brackets in its arguments, keeps the file skipped; to widen if a host's file is.
    erased=re.compile(rb"@[\w.]+(?:\([^()\n]*\))?(?=[ \t]*\.\.\.)"))


# C# (T-0035): the upstream `tags.scm` captures only `x.M()`, the bare `F()` is ours. A type is named by its last name,
# bare, generic, qualified or behind the `pb::` alias of generated code. A method without a body (abstract, an
# interface's) is not captured, where Java's is `@abstract` (T-0081), but an `extern` one is (T-0213), and a constructor is the method `C.C`. A property is the method `C.P` (T-0041), so the
# calls of its `get`, `set` and `=> expr` are its own; read without a call, it has no caller but as a delegate invoked
# (`codec.ValueWriter(..)`, 14 on protobuf), and an auto-property (`{ get; set; }`) is a node all the same. An
# interface's or abstract property is written alike but has no body, as a signature: not captured (8 on protobuf).
# shortcut: an indexer, an event's accessors, a local function, an operator and a destructor are no definitions, their
# calls belong to the class (or the method); to capture them if a host's `explain` needs them. shortcut: a property's
# name counts among the definitions of that name, so a method so named is ambiguous (`JsonToken.Name`,
# `SegmentedBufferHelper.IsAtEnd`: 31 sites on protobuf) and a library's send of that name is linked to it (NUnit's
# `Assert.False`, then a common name); to keep properties out of a call's targets, the delegates' calls lost, if a
# host's methods suffer.
_CS_NAME = "[(identifier) @name (generic_name (identifier) @name)]"
_CS_TYPE = (f"[(identifier) @name (generic_name (identifier) @name) (qualified_name name: {_CS_NAME}) "
            f"(alias_qualified_name name: {_CS_NAME})]")
CSHARP_QUERY = f"""
[(class_declaration name: (identifier) @name)
 (interface_declaration name: (identifier) @name)
 (struct_declaration name: (identifier) @name)
 (enum_declaration name: (identifier) @name)
 (record_declaration name: (identifier) @name)] @class
(method_declaration name: (identifier) @name body: (_)) @method
(method_declaration (modifier "extern") name: (identifier) @name !body) @method
(constructor_declaration name: (identifier) @name) @method
([(class_declaration body: (declaration_list (property_declaration name: (identifier) @name) @method))
  (struct_declaration body: (declaration_list (property_declaration name: (identifier) @name) @method))
  (record_declaration body: (declaration_list (property_declaration name: (identifier) @name) @method))]
 (#not-match? @method "^([^{{=]* )?abstract "))
(invocation_expression function: {_CS_NAME}) @call
(invocation_expression function: (member_access_expression name: {_CS_NAME})) @send
(invocation_expression function: (conditional_access_expression (member_binding_expression name: {_CS_NAME}))) @send
(object_creation_expression type: {_CS_TYPE}) @reference
(base_list {_CS_TYPE}) @reference @base
(primary_constructor_base_type type: {_CS_TYPE}) @reference @base
[(namespace_declaration name: (_) @name @package) (file_scoped_namespace_declaration name: (_) @name @package)]
(using_directive name: (identifier) (_) @name) @alias
(using_directive "global"? @qualifier "static" (_) @name) @static
[(class_declaration name: (identifier) @name @header) (interface_declaration name: (identifier) @name @header)
 (struct_declaration name: (identifier) @name @header) (record_declaration name: (identifier) @name @header)
 (enum_declaration name: (identifier) @name @header) (method_declaration name: (identifier) @name @header)
 (property_declaration (modifier "static") name: (identifier) @name @header)]
(using_directive "global"? @qualifier !name [(identifier) (qualified_name) (alias_qualified_name)] @name) @using
([(variable_declarator name: (identifier) @name) (property_declaration name: (identifier) @name)
  (event_declaration name: (identifier) @name) (local_function_statement name: (identifier) @name)
  (parameter name: (identifier) @name) (implicit_parameter) @name
  (type_parameter name: (identifier) @name) (foreach_statement left: (identifier) @name)
  (declaration_pattern name: (identifier) @name) (recursive_pattern name: (identifier) @name)
  (declaration_expression name: (identifier) @name)
  (tuple_pattern name: (identifier) @name) (catch_declaration name: (identifier) @name)
  (from_clause name: (identifier) @name) (let_clause . (identifier) @name)
  (join_clause (identifier) @name . "in") (join_into_clause (identifier) @name) (query_expression (identifier) @name)
  (parameter_list name: (identifier) @name) (parenthesized_variable_designation name: (identifier) @name)
  (invocation_expression function: (is_expression right: (implicit_type))
   arguments: (argument_list (argument (identifier) @name)))] @member)
(invocation_expression function: (identifier) @_var arguments: (argument_list (argument (identifier) @name))
 (#eq? @_var "var")) @member
"""

CSHARP = Language("csharp", {".cs": (tree_sitter.Language(tree_sitter_c_sharp.language()), CSHARP_QUERY)},
                  # The common names: the BCL's that one method of protobuf would collect from every
                  # `builder.Append` (a StringBuilder), `enumerator.MoveNext`, `typeof(T).GetProperty` (T-0035,
                  # `check`'s most frequent sends linked by name, the first three); the others are guessed: the
                  # methods of `object`, the strings, the collections, LINQ, the streams and reflection. NUnit's
                  # `Assert.False`, `True`, `Null`, `IsEmpty` (72, 38, 27, 1 on protobuf) were `external` until a
                  # property is a method (T-0041): then linked to `JsonToken.False`, `ByteString.IsEmpty`...
                  # shortcut: a hand-kept list; to extend when `check` shows a standard name among the most frequent
                  # sends linked by name (`ours?`) on a host.
                  frozenset({
                      "Append", "MoveNext", "GetProperty", "AppendLine", "AppendFormat", "ToString", "Equals",
                      "GetHashCode", "GetType", "CompareTo", "Add", "AddRange", "Remove", "RemoveAt", "Contains",
                      "ContainsKey", "TryGetValue", "Clear", "CopyTo", "ToArray", "ToList", "ToDictionary", "Select",
                      "Where", "Any", "All", "First", "FirstOrDefault", "Single", "Count", "Sum", "OrderBy",
                      "SequenceEqual", "GetEnumerator", "Dispose", "Split", "Join", "Substring", "IndexOf",
                      "StartsWith", "EndsWith", "Trim", "Replace", "ToUpper", "ToLower", "ToUpperInvariant",
                      "ToLowerInvariant", "Write", "WriteLine", "ReadLine", "ReadToEnd", "Flush", "Close", "Invoke",
                      "GetValue", "SetValue", "GetMethod", "GetField", "GetCustomAttributes", "IsAssignableFrom",
                      "False", "True", "Null", "IsEmpty"}),
                  # protobuf's generated code cuts its base list with `#if` (`: pb::IMessage<T>` `#if ..` `, ..`
                  # `#endif`): the grammar does not parse it, 44 of 224 files skipped. The directives erased, 2 left
                  # (`f() = x;`, and an expression whose two branches then follow each other), read all the same: no
                  # method lost its class. shortcut: both branches are read (their calls counted twice, their
                  # definitions one); to keep one branch if a host's definitions differ between them. shortcut: a C#
                  # file that does not parse is no longer named on stderr; to name it if a host's garbage shows.
                  tolerant=True, erased=re.compile(rb"(?m)^[ \t]*#[ \t]*(?:if|elif|else|endif)\b.*$"),
                  # `async` a name (EF Core's `bool async`), by what follows it: no lambda, method nor `delegate` (T-0207)
                  renamed=re.compile(rb"\basync\b(?=\s*(?:[),;?:.\]}&|^!]|=(?!>)))"))


# Ruby (T-0036): the upstream `tags.scm` takes a bare identifier for a call, which may be a local variable: ours
# captures the explicit calls, `b()`, `c arg`, `x.c`, and a bare `b` no local binds (`locals`, T-0137). A module is a
# class, as it holds its `def self.m`; a `class << self` is none, its methods its class's. `C.new` is a reference to
# `C`.
# A module being a class, a class in a module is `Module.Class` (T-0043): `Google.Protobuf.Descriptor`. shortcut: a
# scoped module is named by its last name, so one class is `Protobuf.X` under `module Google::Protobuf` and
# `Google.Protobuf.X` under `module Google` `module Protobuf`; to name a module by its whole path if a host's `explain`
# needs them together. A symbol a macro takes defines the method of its name (T-0151): `attr_reader :x`, `attr`,
# `attr_accessor`, `cattr_*`, `mattr_*`, `class_attribute`, `define_method(:x)`, rails' `delegate :x, to:`. rspec's
# `let(:x)`, `let!(:x)` and `subject(:x)` define `x`, their block its body (T-0152).
# shortcut: an `alias`, a writer (`attr_writer :x`, an accessor's `x=`), a `delegate`'s `prefix:` name, a fixture
# accessor (`fixtures :taggings`, then `taggings(:a)`) and a name computed at runtime (`define_method(m)`) are no
# definition, so a bare call to one goes by name to a namesake elsewhere, and a setter call `x.y = v` is a send `y`,
# not `y=`; to capture them if a host's accessors need callers.
_RB_CONSTANT = "[(constant) @name (scope_resolution name: (constant) @name)]"
RUBY_QUERY = f"""
[(class name: {_RB_CONSTANT}) (module name: {_RB_CONSTANT})] @class
(call receiver: {_RB_CONSTANT} method: (identifier) @_eval block: (_) (#eq? @_eval "class_eval")) @class
[(method name: (_) @name) (singleton_method name: (_) @name)] @method
(call !receiver method: [(identifier) (constant)] @name) @call
(call receiver: (_) method: [(identifier) (constant)] @name) @send
(superclass {_RB_CONSTANT}) @reference
(call receiver: {_RB_CONSTANT} method: (identifier) @_new (#eq? @_new "new")) @reference
(call !receiver method: (identifier) @_macro arguments: (argument_list (simple_symbol) @name @method)
 (#match? @_macro "^(attr(_reader|_accessor)?|[cm]attr_(reader|accessor)|class_attribute|define_method|delegate)$"))
(call !receiver method: (identifier) @_let arguments: (argument_list . (simple_symbol) @name)
 (#match? @_let "^(let!?|subject)$")) @method @local
"""

# T-0137: a bare `b` is a call unless it is a local variable, told by the grammar's `locals.scm`, with what it leaves
# out: a `def self.m`, a class's and a module's body are scopes of their own, a `rescue => e` and a `for` bind.
# shortcut: a pattern's binding (`in {x:}`, `in [a, b]`) is a call; to bind it if a host's sites show them.
_RB_LOCALS = tree_sitter_ruby.LOCALS_QUERY + """
((singleton_method) @local.scope (#set! local.scope-inherits false))
([(class) (module) (singleton_class)] @local.scope (#set! local.scope-inherits false))
(exception_variable (identifier) @local.definition)
(for pattern: (identifier) @local.definition)
"""

# The common names: `new` (892 sends `C.new`, 9 `def self.new` in protobuf), `each` (38) and `pack` (6 of its 9 sends
# `Array#pack`, linked to `Any.pack`), measured on protobuf (T-0036, `check`); the others are guessed: the methods of
# `Object`, the conversions, `Enumerable`, `Array`, `Hash`, `String` and `IO`. A name whose sends are mostly protobuf's
# is left out: `push`, `pop`, `first`, `delete`, `keys` (its `RepeatedField` and `Map` mirror `Array` and `Hash`),
# `eql?` (its messages'). shortcut: a
# hand-kept list; to extend when `check` shows a standard name among the most frequent sends linked by name (`ours?`)
# on a host.
RUBY = Language("ruby", {".rb": (tree_sitter.Language(tree_sitter_ruby.language()), RUBY_QUERY)}, frozenset({
    "new", "each", "pack", "to_s", "inspect", "hash", "dup", "clone", "freeze", "frozen?", "is_a?", "kind_of?",
    "respond_to?", "send", "public_send", "nil?", "class", "tap", "then", "to_i", "to_f", "to_sym", "to_str",
    "to_proc", "map", "select", "reject", "each_with_index", "each_with_object", "each_pair", "include?", "any?",
    "all?", "find", "count", "sum", "min", "max", "sort", "sort_by", "reduce", "inject", "flat_map", "flatten",
    "compact", "uniq", "zip", "join", "key?", "fetch", "merge", "dig", "empty?", "size", "split", "strip",
    "gsub", "sub", "start_with?", "end_with?", "upcase", "downcase", "read", "write", "puts", "print", "close",
    "call"}), locals=_RB_LOCALS)


# PHP (T-0044), the `php` reader in place of the PHP reader by patterns since T-0045. The grammar with its HTML
# (`language_php`), so a page's text holds no call. A class, an interface, a trait and an enum are a class, a namespace
# none; a method without a body (an interface's, abstract) is not captured, where Java's is `@abstract` (T-0081).
# `x->m()`, `x?->m()` and `X::m()` (`self::`, `parent::`) are sends; `new C`, `extends`, `implements`, a trait's `use`
# and a caught type (`catch (A | B $e)`) references by the last name. A function's, a method's and a class's names are
# case-insensitive, so linked `folded` (T-0145). shortcut: no namespace read, two names differing by their case only in
# two namespaces are one, ambiguous; to read the namespaces if a host's calls suffer. shortcut: a call through a
# variable (`$f()`, `$x->$m()`) is none, and an anonymous class at a file's top is no class, its methods functions; to
# capture them if a host's `explain` needs them. A `case 'x':` or `case "x":` (T-0145) outside any function is an
# action (an entry point's `switch ($action)`: Grid Zero's 8), on one line or not. shortcut: a word only (a constant,
# `default:`, `"a$b"` are none); to take a constant if a host's router uses them. `class readonly` and `new readonly()`
# (a keyword since PHP 8.1, which grammar 0.25.2 rejects as a name there: protobuf's `Previous/readonly.php`) are
# parsed `renamed` (T-0145), not `new readonly class() {}` (an anonymous class); `extends readonly`, `readonly::f()`
# parse as they are. shortcut: that name only; to add another keyword when a host's file is skipped for one.
_PHP_NAME = "[(name) @name (qualified_name (name) @name .)]"
PHP_QUERY = f"""
[(class_declaration name: (name) @name) (interface_declaration name: (name) @name)
 (trait_declaration name: (name) @name) (enum_declaration name: (name) @name)] @class
(function_definition name: (name) @name) @function
(method_declaration name: (name) @name body: (compound_statement)) @method
(function_call_expression function: {_PHP_NAME}) @call
[(member_call_expression name: (name) @name) (nullsafe_member_call_expression name: (name) @name)
 (scoped_call_expression name: (name) @name)] @send
[(object_creation_expression {_PHP_NAME}) (base_clause {_PHP_NAME}) (class_interface_clause {_PHP_NAME})
 (use_declaration {_PHP_NAME}) (catch_clause type: (type_list (named_type {_PHP_NAME})))] @reference
(case_statement value: [(string (string_content) @name) (encapsed_string . (string_content) @name .)]
 (#match? @name "^\\\\w+$")) @action
"""

# `apart`: on protobuf, 219 bare calls to PHP's built-ins (`count()` 185, `substr()` 19, `pack()`) went to its
# methods of that name. No common name: every send linked by a standard name on protobuf is to one of its own methods
# (`$any->pack`, `getFile`), PHP's library being functions (T-0044, `check`).
PHP = Language("php", {".php": (tree_sitter.Language(tree_sitter_php.language_php()), PHP_QUERY)}, frozenset(),
               apart=True, folded=True, renamed=re.compile(rb"(?i)(?<=\bclass)\s+readonly\b|(?<=\bnew)\s+readonly\b(?!\s+class\b)"))


# Swift (T-0037): the upstream `tags.scm` captures no call. A class, a struct, an enum and an actor are one
# `class_declaration`, a class; a protocol is one too. An `extension C` is no class: its methods are `C`'s by
# `@receiver` (as Go's did, T-0118's reader since), so that a type extended in several files stays one class and its references are linked. A
# method is captured as a direct child of its body, the only way to tell a type's from an extension's; `init` is
# `C.init`, a computed property `var p: T { .. }` the method `C.p` (577 on libsignal, whose 670 calls would be their
# class's; reading `x.p` is no call, so it has no caller). A type is named by its last name, generic or not.
# T-0104: an operator is the method named by it (`C.==`, a function at the file's level), a subscript the method
# `C.subscript`, and a `func` in a function, a method or a closure a definition, owning its calls: in a type its
# method (`C.check`), elsewhere a function, by the generic reader's rules (an extension is no class), and `@local`,
# no member. An operator and a subscript have no caller: `a == b` and `x[i]` are no calls. shortcut: a protocol's
# operator and subscript requirements are no declarations, and a stored property's initial value or observers
# (`didSet`) call from the class; to capture them if a host's `explain` needs them. shortcut: an operator's id is its
# name's slug made unique (`C.==` and `C.!=` both `c___`, the second read `_2`); to name them by words if a host's
# saved ids move. A protocol's `func` requirement is `@abstract` (T-0081), and a base list, a type's, a protocol's or
# an extension's, is `@base`. shortcut: an `init` and a property requirement are none, `init` a common name and a
# property often stored; to capture them if a host's calls through a protocol's property stay ambiguous.
# shortcut: a call to a capitalised name (`C(..)`, `Foo.Bar(..)`) is a reference to that type, a lower-case one
# a call, Swift's naming convention; to tell them apart by their definitions if a host breaks it. shortcut: the grammar
# reads `defer { }` as a call `defer`, and the standard `withUnsafePointer(to:)` and `withUnsafeMutablePointer(to:)`
# are linked to a host's method of that name (libsignal's, 24 bare calls all the standard's): no calls, so a host's
# own bare function so named gets no caller; to drop them by their `to:` label if a host defines one.
_SW_LAST = ("[(user_type (type_identifier) @{c} .) "
            "(user_type (type_identifier) @{c} . (type_arguments) .)]")
_SW_EXTENDED = _SW_LAST.format(c="receiver")
_SW_TYPE = _SW_LAST.format(c="name")
_SW_FUNCTION = ("[(function_declaration name: (simple_identifier) @name body: (_)) "
                "(init_declaration \"init\" @name body: (_)) "
                "(subscript_declaration \"subscript\" @name) "
                "(property_declaration name: (pattern bound_identifier: (simple_identifier) @name) "
                "computed_value: (_))]")
# an operator's name is a token of its own (`==`, a custom `<=>`), the grammar's `name:` its return type's too; a
# predicate in an alternation would filter all its branches, so its patterns are apart
_SW_OPERATOR = '(function_declaration name: _ @name body: (_))'
_SW_IS_OPERATOR = '(#match? @name "^[-/=+!*%<>&|^~?.]+$")'
# T-0206: what `swift.py` reads of the names a send is on: each a declaration binds (a variable, a parameter, an enum's
# case, a type parameter, an alias, a closure's `[self = x]`, an error to the grammar), with its written type or that of
# the `T(..)` it is given; a type's `class` or `protocol`, its visibility, whether it is a function's (its own name) or an
# extension's; a method's `static` or `class`; an extension's whole path.
_SW_BUILT = ("[(constructor_expression constructed_type: (_) @qualifier) "
             + " ".join(f"{before}(call_expression . {called} @qualifier){')' * bool(before)}"
                        for before in ("", "(try_expression (try_operator) @_try expr: ")
                        for called in ("(simple_identifier)", "(navigation_expression)"))
             + "]")
SWIFT_QUERY = f"""
[(class_declaration name: (type_identifier) @name) (protocol_declaration name: (type_identifier) @name)] @class
(source_file (function_declaration name: (simple_identifier) @name body: (_)) @function)
(statements (function_declaration name: (simple_identifier) @name body: (_)) @function @local)
(class_declaration name: (type_identifier) body: [(class_body {_SW_FUNCTION} @function)
                                                   (enum_class_body {_SW_FUNCTION} @function)])
(class_declaration name: {_SW_EXTENDED} body: (class_body {_SW_FUNCTION} @method))
(source_file {_SW_OPERATOR} @function {_SW_IS_OPERATOR})
(class_declaration name: (type_identifier) body: [(class_body {_SW_OPERATOR} @function)
                                                   (enum_class_body {_SW_OPERATOR} @function)] {_SW_IS_OPERATOR})
(class_declaration name: {_SW_EXTENDED} body: (class_body {_SW_OPERATOR} @method) {_SW_IS_OPERATOR})
(call_expression (simple_identifier) @name
 (#not-match? @name "^([A-Z]|(defer|withUnsafePointer|withUnsafeMutablePointer)$)")) @call
(call_expression (simple_identifier) @name (#match? @name "^[A-Z]")) @reference
(call_expression (navigation_expression suffix: (navigation_suffix suffix: (simple_identifier) @name))
 (#not-match? @name "^[A-Z]")) @send
(call_expression (navigation_expression suffix: (navigation_suffix suffix: (simple_identifier) @name))
 (#match? @name "^[A-Z]")) @reference
(call_expression (prefix_expression target: (simple_identifier) @name)) @send
(constructor_expression constructed_type: {_SW_TYPE}) @reference
(protocol_declaration body: (protocol_body (protocol_function_declaration name: (simple_identifier) @name) @abstract))
(class_declaration name: (type_identifier) (inheritance_specifier inherits_from: {_SW_TYPE}) @reference @base)
(protocol_declaration (inheritance_specifier inherits_from: {_SW_TYPE}) @reference @base)
(class_declaration name: {_SW_EXTENDED} (inheritance_specifier inherits_from: {_SW_TYPE}) @reference @base)
(class_declaration name: (optional_type) (inheritance_specifier inherits_from: {_SW_TYPE}) @reference)
(import_declaration (modifiers)? @qualifier (identifier) @name) @using
(pattern bound_identifier: (simple_identifier) @name @member)
(pattern . (simple_identifier) @name @member .)
[(if_statement bound_identifier: (simple_identifier) @name @member)
 (guard_statement bound_identifier: (simple_identifier) @name @member)
 (while_statement bound_identifier: (simple_identifier) @name @member)
 (lambda_parameter name: (simple_identifier) @name @member)
 (capture_list_item name: (simple_identifier) @name @member value: (_))
 (computed_setter (simple_identifier) @name @member)
 (willset_clause (simple_identifier) @name @member)
 (didset_clause (simple_identifier) @name @member)
 (enum_entry name: (simple_identifier) @name @member)
 (type_parameter . (type_identifier) @name @member)
 (typealias_declaration . name: (type_identifier) @name @member)
 (associatedtype_declaration . name: (type_identifier) @name @member)
 (ERROR (array_literal (assignment target: (directly_assignable_expression (self_expression) @name @member))))]
(property_declaration name: (pattern bound_identifier: (simple_identifier) @name @member)
 . (type_annotation (_) @qualifier .))
(protocol_property_declaration name: (pattern bound_identifier: (simple_identifier) @name @member)
 . (type_annotation (_) @qualifier .))
(lambda_parameter name: (simple_identifier) @name @member (_) @qualifier .)
(property_declaration name: (pattern bound_identifier: (simple_identifier) @name @member) . value: {_SW_BUILT}
 (#not-eq? @_try "try?"))
(parameter name: (simple_identifier) @name name: (_) @qualifier .) @parameter
[(class_declaration "class" @name @modifier) (protocol_declaration "protocol" @name @modifier)]
[(class_declaration (modifiers (visibility_modifier) @name @modifier))
 (protocol_declaration (modifiers (visibility_modifier) @name @modifier))]
[(function_declaration "class" @name @modifier)
 (function_declaration (modifiers (property_modifier) @name @modifier))
 (protocol_function_declaration (modifiers (property_modifier) @name @modifier))
 (property_declaration (modifiers (property_modifier) @name @modifier))]
(class_declaration name: (user_type) @name @modifier)
(statements (class_declaration name: (type_identifier) @name @modifier))
(class_declaration name: (user_type) @qualifier
 body: (class_body (class_declaration name: (type_identifier) @name @modifier)))
"""

# The common names: `init` (611 sends `self.init`, `.init`, `super.init`), `append` (71, `Data`'s), `combine` (3 of
# its 4 sends `Hasher.combine`, linked to `GroupSendEndorsement.combine`) and `withCString` (`String`'s, which libsignal
# wraps on `Optional`), measured on libsignal (T-0037, `check`); the others are guessed: the standard library's
# collections, sequences, `Codable`, `Hashable` and unsafe pointers. `remove` is left out: its one send is
# libsignal's `svrB.remove()`. shortcut: a hand-kept list; to extend when `check` shows a standard name among the most
# frequent sends linked by name (`ours?`) on a host.
SWIFT = Language("swift", {".swift": (tree_sitter.Language(tree_sitter_swift.language()), SWIFT_QUERY)}, frozenset({
    "init", "append", "combine", "withCString", "map", "filter", "reduce", "forEach", "compactMap", "flatMap",
    "contains", "first", "last", "insert", "removeAll", "sorted", "sort", "joined", "split", "description", "hash",
    "encode", "decode", "withUnsafeBytes", "withUnsafeBufferPointer", "withUnsafeMutableBufferPointer",
    "withUnsafeMutableBytes", "index", "firstIndex", "count", "isEmpty", "prefix", "suffix", "dropFirst", "dropLast",
    "enumerated", "zip", "makeIterator", "next", "get", "set", "value", "copyBytes"}),
    # The grammar does not parse 10 of libsignal's 218 files (parameter packs `repeat (each T)`, `case .self`,
    # `catch E.c(_:)`, `() = try x`); read all the same, they lose no definition. shortcut: a Swift file that does
    # not parse is not named on stderr; to name it if a host's garbage shows.
    tolerant=True, members=True)


# Kotlin (T-0038): the grammar ships no `tags.scm`, the query is ours. A class, an interface, an enum and an `object`
# are classes; a companion object is none, its functions its class's. A function is captured as a direct child of a
# file or of a type's body, an anonymous object's too: `object : Runnable { }` in `A` is the class `A.Runnable`, by its
# first supertype, as Java's anonymous class (T-0103); a bare `object { }` and a local function are none, their calls
# their enclosing function's. shortcut: an anonymous object outside any class is the bare `Runnable`; to name it by its
# file if a host's `explain` confuses it. A type's function without a body (an interface's, an abstract one, an `expect`
# class's) is `@abstract`, as Java's (T-0081), a file's (`expect fun f()`) a function (T-0141); an `external` one is
# none, as Java's native.
# An extension function
# `fun Foo.Bar.f()` is the method `Bar.f` by `@receiver` (as Go's did): libsignal's 73, its `toFfiArgType` of each type
# apart. A secondary constructor is the method `C.constructor`. A type is named by its last name, generic or not.
# shortcut: a property's getter or setter (32 on libsignal) and an `init { }` block are no definitions, their calls
# their class's; to capture them as Swift's computed properties if a host's `explain` needs them. shortcut: the grammar
# reads no class body on one line (`class C { fun f() {} }`) and takes `Array<Int>(1)` without a trailing lambda for
# comparisons; to take a newer grammar if a host loses code to them. A call to a
# capitalised name (`C(..)`, `Foo.Bar(..)`) is captured as a reference, a lower-case one as a call, Kotlin's naming
# convention; the Kotlin reader tells them apart by their definitions (T-0141).
_KT_LAST = ("[(user_type (identifier) @{c} .) "
            "(user_type (identifier) @{c} . (type_arguments) .)]")
_KT_TYPE = _KT_LAST.format(c="name")
_KT_RECEIVER = _KT_LAST.format(c="receiver")
# The name right after the modifiers, the type parameters or nothing: a receiver between them is an extension.
_KT_FUNCTION = ("[(function_declaration . name: (identifier) @name (function_body)) "
                "(function_declaration (modifiers) . name: (identifier) @name (function_body)) "
                "(function_declaration (type_parameters) . name: (identifier) @name (function_body)) "
                "(secondary_constructor \"constructor\" @name)]")
# The same without a body (T-0141): its last child is its parameters, its type or its constraints.
_KT_LAST_CHILD = ("[(function_value_parameters) (user_type) (nullable_type) (function_type) (parenthesized_type) "
                  "(non_nullable_type) (type_constraints)]")
_KT_BODILESS = [f"(function_declaration {before} . name: (identifier) @name {_KT_LAST_CHILD} .)"
                for before in ("", "(modifiers)", "(type_parameters)", _KT_RECEIVER, f"(nullable_type {_KT_RECEIVER})")]
# `external` among the modifiers and the annotations, before `fun`: not a parameter so named.
_KT_EXTERNAL = (r"^(?:@[\\w.:]+(?:\\((?:[^()]|\\([^()]*\\))*\\))?\\s+|(?!fun\\b)\\w+\\s+)*?external\\s")
_KT_SPECIFIER = ("(delegation_specifier {t})", "(delegation_specifier (constructor_invocation {t}))",
                 "(delegation_specifier (explicit_delegation {t}))")
_KT_SPECIFIERS = tuple(s.format(t=_KT_TYPE) for s in _KT_SPECIFIER)
# an anonymous object's functions where its first supertype names it a class: not `object : () -> Unit`
_KT_NAMED = " ".join(s.format(t=_KT_LAST.format(c="supertype")) for s in _KT_SPECIFIER)
# `!f(x)`, which the grammar reads as a call of `!f`, is a call of `f` (T-0141).
# A Kotlin file's `@package` and `@import`s tell its references to the host's classes from the standard library's
# (T-0140, `_seen`): libsignal's `ByteArray(32)` is no reference to its Java `zkgroup.internal.ByteArray` (T-0108).
KOTLIN_QUERY = f"""
[(class_declaration name: (identifier) @name) (object_declaration name: (identifier) @name)] @class
(source_file {_KT_FUNCTION} @function)
(class_declaration [(class_body {_KT_FUNCTION} @function) (enum_class_body {_KT_FUNCTION} @function)])
[(object_declaration (class_body {_KT_FUNCTION} @function)) (companion_object (class_body {_KT_FUNCTION} @function))]
(object_literal (delegation_specifiers . [{" ".join(_KT_SPECIFIERS)}]) (class_body) @class @outside)
(object_literal (delegation_specifiers . [{_KT_NAMED}]) (class_body {_KT_FUNCTION} @function))
(function_declaration {_KT_RECEIVER} . name: (identifier) @name (function_body)) @function
(function_declaration (nullable_type {_KT_RECEIVER}) . name: (identifier) @name (function_body)) @function
(call_expression (identifier) @name (#not-match? @name "^[A-Z]")) @call
(call_expression . (unary_expression . "!" (identifier) @name) (#not-match? @name "^[A-Z]")) @call
(call_expression (identifier) @name (#match? @name "^[A-Z]")) @reference
(package_header (qualified_identifier) @name) @package
(import (qualified_identifier) @name) @import
(call_expression (navigation_expression . (_) @qualifier (identifier) @name .) (#not-match? @name "^[A-Z]")) @send
(call_expression (navigation_expression (identifier) @name .) (#match? @name "^[A-Z]")) @reference
""" + "".join(
    # a base list (T-0081) but an anonymous object's (`object : Listener`), as Java's anonymous class (T-0103)
    f"({parent} (delegation_specifiers {specifier} @reference{'' if parent == 'object_literal' else ' @base'}))\n"
    for parent in ("class_declaration", "object_declaration", "companion_object", "object_literal")
    for specifier in _KT_SPECIFIERS) + "".join(
    f'(({parent} {bodiless} @{role}) (#not-match? @{role} "{_KT_EXTERNAL}"))\n'
    for parent, role in (("source_file", "function"), ("class_body", "abstract"), ("enum_class_body", "abstract"))
    for bodiless in _KT_BODILESS)

# The common names: `get` (78 sends, `CompletableFuture.get`, linked to `TestingIntBox.get`), `toString` (32), `map`
# (31, mostly a collection's, linked to `RequestResult.map`) and `hashCode`, measured on libsignal (T-0038, `check`);
# the others are guessed: `Any`'s, the scope functions, the collections', the arrays' and `Result`'s. Left out, their
# sends mostly libsignal's: `await` (its `CompletableFuture.await`), `start`, `of`, and `remove` and `invoke`, whose one
# send each is libsignal's (`svrB.remove()`, `SetProfileHelpers.invoke`); `start`, `of` and `remove` are Java's (`JVM`). Out since Java is read with it (T-0042):
# `thenApply`, `thenCompose`, `complete`, `completeExceptionally`, the methods of libsignal's own Java
# `CompletableFuture` (56 of its Java sends were linked to them), and `toByteArray`, protobuf's (306 Java sends).
# shortcut: a hand-kept list; to extend when `check` shows a standard name among the most frequent sends linked by name
# (`ours?`) on a host.
KOTLIN = Language("kotlin", {".kt": (tree_sitter.Language(tree_sitter_kotlin.language()), KOTLIN_QUERY)}, frozenset({
    "get", "toString", "map", "hashCode", "equals", "compareTo", "let", "apply", "also", "run", "use", "takeIf",
    "filter", "forEach", "flatMap", "mapNotNull", "first", "firstOrNull", "last", "single", "toList", "toSet", "toMap",
    "toTypedArray", "joinToString", "contains", "isEmpty", "isNotEmpty", "set", "add", "addAll", "put",
    "clear", "copyOf", "copyOfRange", "contentEquals", "contentHashCode", "close", "split",
    "getOrNull", "getOrThrow", "getOrElse",
    "onSuccess", "onFailure", "fold", "iterator", "next", "hasNext"}),
    # The grammar (1.1.0) does not read a trailing comma before `>` (`T : Any,` then `>` on the next line): protobuf's
    # `ExtendableMessageExtensions.kt` and its lite twin were skipped whole (T-0109). The comma is erased, as C#'s `#if`
    # lines are; outside type arguments and parameters `,` is never followed by `>`, but in a string or a comment.
    # shortcut: a comment between the comma and `>` (`T : Any, // c`) keeps the file skipped; to skip comments in the
    # pattern if a host's file is. T-0196: `annotation class A` without a body, two in a row, is read as an expression,
    # `annotation` a name; the keyword is erased, `annotation class` a `class` like another here.
    erased=re.compile(rb",(?=\s*>)|\bannotation(?=[ \t]+class\b)"))

# Java and Kotlin are one family (T-0042), as C and C++: a Kotlin call to its host's Java is linked, and the reverse.
# Each file keeps its grammar and query; the common names are both lists, the erasures too: Java has no `,` before `>`
# (T-0109), Kotlin no annotation before `...` (T-0195), so neither changes the other's files. Not `tolerant`, as each was. shortcut: Java's
# `start`, `of` and `remove` silence 16 of libsignal's Kotlin sends to its own; out, Java's `List.of` would be linked to
# Kotlin's `BadgeVisibility.of` (35 sends) and 501 of protobuf's sends made ambiguous; to give each grammar its own list
# if a host's Kotlin loses more. Kotlin's standard types are no reference (T-0108, by its imports since T-0140; a
# Java file's references are still by name, its `import` unread, its package read for Kotlin's). A Java send on a value
# of a type outside the host is `external` by the Java reader when it reads the type (T-0181: moshi's `reader.getPath()`
# no longer to a Kotlin namesake), and on any value never a Kotlin file's function or extension (T-0139: protobuf's
# `container.getValue().unpack()`, on a generated message).
# Both languages have a reader of their own over this entry (`graphe/java.py`, T-0180; `graphe/kotlin.py`, T-0141),
# which settles a call before the name decides.
JVM = Language("java", {**JAVA.grammars, **KOTLIN.grammars}, JAVA.common | KOTLIN.common,
               erased=re.compile(JAVA.erased.pattern + b"|" + KOTLIN.erased.pattern))


# C and C++ (T-0034): the upstream `tags.scm` capture no call. A query pattern sees direct children only, so the
# forms a name takes are spelled out: wrapped in pointers or a reference (`char** f()`, `T& C::m()`), qualified up
# to 8 levels (`::ns::C::m`, `_CPP_QUALIFIED`), the class the innermost scope (`C<T>::m` too). A prototype
# (`int f(int);`, a method declared in its class) and a declaration without a body (`class C;`, `= default`) are not
# captured: each would make a name ambiguous between the `.h` and the file that defines it. shortcut: a scope is taken
# for a class, so `void internal::Helper() {}` is the method `internal.Helper`; to tell a namespace from a class if a
# host needs it.
_C_DECLARATOR = ("[{f} (pointer_declarator declarator: {f}) (pointer_declarator declarator: (pointer_declarator "
                 "declarator: {f})){ref}]")
_C_DEFINITIONS = """
(function_definition declarator: {declarator} body: (_)) @function
[(struct_specifier name: {type} body: (_))
 (union_specifier name: {type} body: (_))
 (enum_specifier name: {type} body: (_))
 (type_definition type: [(struct_specifier !name body: (_)) (union_specifier !name body: (_))]
  declarator: (type_identifier) @name)] @class
(call_expression function: {call}) @call
(call_expression function: (field_expression field: {field})) @send
"""
_C_FUNCTION = "(function_declarator declarator: (identifier) @name)"
C_QUERY = _C_DEFINITIONS.format(declarator=_C_DECLARATOR.format(f=_C_FUNCTION, ref=""), type="(type_identifier) @name",
                                call="(identifier) @name", field="(field_identifier) @name")
# The forms are listed flat: py-tree-sitter 0.26.1 drops a match whose alternation holds a captured alternation
# (`[[(identifier) (field_identifier)] @name (qualified_identifier)]` misses `int a() {}` in a class).
# A query has no descendant: each depth is spelled out (T-0147), a leading `::` a level of its own. shortcut: `{n}`
# under 7 `qualified_identifier` at most, protobuf's deepest call 6 levels (`::google::protobuf::internal::a::b::f`);
# to add levels if a host's go deeper.
_CPP_QUALIFIED = "{n} " + " ".join("(qualified_identifier name: " * k + "[{n}]" + ")" * k for k in range(1, 8))
_CPP_SCOPED = ("(qualified_identifier scope: [(namespace_identifier) @receiver (template_type name: (type_identifier) "
               "@receiver)] name: [(identifier) @name (destructor_name) @name (operator_name) @name])")
_CPP_FUNCTION = ("(function_declarator declarator: [(identifier) @name (field_identifier) @name "
                 f"(destructor_name) @name (operator_name) @name {_CPP_QUALIFIED.format(n=_CPP_SCOPED)}])")
_CPP_TYPE = "(type_identifier) @name (template_type name: (type_identifier) @name)"
_CPP_CALL = "(identifier) @name (template_function name: (identifier) @name)"
# `a::C::f()` is sent on its innermost scope, `C` (T-0133), as Rust's `T::f()` (T-0080)
_CPP_SENT = f"(qualified_identifier scope: (_)? @qualifier name: [{_CPP_CALL}])"
CPP_QUERY = _C_DEFINITIONS.format(
    declarator=_C_DECLARATOR.format(f=_CPP_FUNCTION, ref=f" (reference_declarator {_CPP_FUNCTION})"),
    type=f"[{_CPP_TYPE}]", call=f"[{_CPP_CALL}]",
    field="[(field_identifier) @name (template_method name: (field_identifier) @name)]") + f"""
(class_specifier name: [{_CPP_TYPE}] body: (_)) @class
(call_expression function: [{_CPP_QUALIFIED.format(n=_CPP_SENT)}]) @send
(new_expression type: [{_CPP_QUALIFIED.format(n=_CPP_TYPE)}]) @reference
(base_class_clause [{_CPP_QUALIFIED.format(n=_CPP_TYPE)}]) @reference
; gtest's `TEST_F(Suite, Name) {{..}}`, which parses as a function `TEST_F`: the function `Suite.Name` (T-0105), when
; the language's `tests` takes `TEST_F` (`_C_TESTS`)
(function_definition declarator: (function_declarator declarator: (identifier) @_test
  parameters: (parameter_list . (parameter_declaration type: (type_identifier) @suite)
                              . (parameter_declaration type: (type_identifier) @name) .))
  body: (_)) @function
"""
# gtest's macros, and a host's wrapper named like them (protobuf's `PB_TEST`, `PB_TEST_F`, T-0117), not `TEST_2D(..)`,
# `LATEST(A, B) {..}` nor another constructor. A host whose wrapper is named otherwise (`MY_CASE(S, N)`, one function
# per file), or whose macro so named defines no test, names its own in `[c] test_macros` instead (T-0144).
_C_TESTS = re.compile(r"([A-Z0-9]+_)*TEST(_[FP])?")

_C = tree_sitter.Language(tree_sitter_c.language())
_CPP = tree_sitter.Language(tree_sitter_cpp.language())
# Where a name made like a macro (T-0034, below) is kept (T-0115): a constant after these, the macro `#define` or
# `#undef` names, and a constant before `,`, `=` (not `==`) or `)`; each measured on protobuf, the files with an error
# node and the definitions it gives back. The spaces are literal: `=  A_B` (two) is erased.
_C_KEPT_AFTER = (b"::", b"#define ", b"#undef ", b"(", b",", b", ", b"=", b"= ", b"case ", b"return ")
# The attribute macros erased with their arguments (T-0133): protobuf's `class PROTOBUF_EXPORT PROTOBUF_ALIGNAS(8)` /
# `Arena final {` read as a function `Arena`. shortcut: one name, its arguments on one line, one nesting level; to add
# a host's other ones (`UPB_ALIGN_AS(8)`, `ABSL_GUARDED_BY(mu)`) if it loses a class or a function to one.
_C_ATTRIBUTES = rb"PROTOBUF_ALIGNAS"
_C_ERASED = re.compile(rb"(?m)^[ \t]*#[ \t]*(?:if|ifdef|ifndef|elif|elifdef|elifndef|else|endif)\b.*$|\b"
                       + b"".join(b"(?<!" + re.escape(a) + b")" for a in _C_KEPT_AFTER)
                       + rb"(?:(?:" + _C_ATTRIBUTES + rb")[ \t]*\((?:[^()\n]|\([^()\n]*\))*\)"
                       + rb"|[A-Z][A-Z0-9]*_[A-Z0-9_]*[A-Z0-9]\b(?!\s*\()(?![ \t]*(?:,|=(?!=)|\))))")
# A statement-like macro call, `NAME(..);` opening its line after a statement (`;`, `{`, `}`, `if (c)`) or an
# `#include` (`>`, `"`), blank and `//` lines between, its arguments three parentheses deep on any number of lines
# (T-0143): protobuf's `EXPECT_BOOL_FIELD(bool, true, "true");` (a type for an argument) and `EXPECT_DEATH(X env({}),
# "..");` (a declaration) opened an error node that took the tests after them. Not `p =` / `UPB_PTR_AT(m, f(d), T*);`,
# a statement's next line. Erased (`unread`) when it does not parse alone, on protobuf: its 32 tests so lost read, the
# files with an error node 331 -> 318. shortcut: its calls go with it (`ASSIGN_OR_RETURN(const auto p, f(r));`), and
# one after a `#define X 1` or four parentheses deep is kept; to read its arguments again (T-0112) if a host loses calls.
# A comment runs to its newline: `(?://[^\n]*)*` backtracks exponentially on a `//////` banner.
_C_STATEMENT = re.compile(rb"(?m)(?<=[;{})>\"])(?:\s|//[^\n]*\n)*^[ \t]*[A-Z][A-Z0-9_]*"
                          rb"\((?:[^();]|\((?:[^();]|\((?:[^();]|\([^();]*\))*\))*\))*\);")
# C and C++ are one family (T-0034): a C++ call to a C function is linked. A `.h` is read as C++, which reads C.
C = Language("c", {".c": (_C, C_QUERY), **dict.fromkeys((".h", ".cpp", ".cc", ".cxx", ".hpp"), (_CPP, CPP_QUERY))},
              # The common names: the standard library's (and absl's `Status::message`) that one function of
              # protobuf would collect from every `std::string(..)`, `v.emplace_back`, `s.append`, `v.reserve`
              # (T-0034, `check`'s most frequent sends linked by name, from `string` to `count` below); the others are
              # guessed: the methods of the containers, the strings, the smart pointers, `optional` and `std::`'s
              # functions. shortcut: a hand-kept list; to extend when `check` shows a standard name among the most
              # frequent sends linked by name (`ours?`) on a host.
              frozenset({
                  "string", "append", "emplace_back", "pop_back", "reserve", "message", "str", "release", "count",
                  "size", "empty", "begin", "end", "cbegin", "cend", "push_back", "data", "get", "reset", "find",
                  "insert", "erase", "clear", "at", "front", "back", "c_str", "substr", "length", "emplace", "resize",
                  "swap", "value", "has_value", "value_or", "ok", "status", "move", "forward", "make_unique",
                  "make_shared", "min", "max", "assign", "compare", "contains", "load", "store", "lock", "unlock",
                  "join", "push", "pop", "top", "rfind", "find_first_of", "starts_with", "ends_with", "what"}),
              # The macros the grammar cannot read, upper case with an underscore and no arguments:
              # `class PROTOBUF_EXPORT Foo` reads as a function `Foo`, `f() const ABSL_ATTRIBUTE_LIFETIME_BOUND {` (834
              # on protobuf) as no function, `UPB_INLINE void f()` and `T* PROTOBUF_NONNULL C::f()` as garbage. Erased
              # on protobuf: 2542 classes and 26202 functions and methods against 2208 and 23811, no name made of a
              # macro left. A constant so named is kept (`_C_KEPT_AFTER`), and a conditional directive is blanked
              # whole, both branches read, as C#'s (T-0115): `#if PROTOBUF_RTTI` erased to `#if` and a class's braces
              # split between `#if` and `#else` made error nodes that swallowed what followed. On protobuf, the files
              # with an error node 765 -> 334, functions and methods 30761 -> 31133, its gtest tests read as
              # `Suite.Name` 4742 -> 4844 of 4876. shortcut: a constant elsewhere (`x * FOO_BAR;`, `c ? A_B : C_D`,
              # `=  A_B`), a class so named (`struct MY_POINT {`), an attribute before `)` or `,` are taken for the
              # other, a macro with arguments is not erased but `_C_ATTRIBUTES`, a directive continued by `\`
              # keeps its next lines, and a definition in each branch of an `#if` is two; to tell them apart if a
              # host loses code.
              tolerant=True, erased=_C_ERASED, unread=_C_STATEMENT, wrapped=(b"void f() {", b"}"), tests=_C_TESTS,
              members=True)


@functools.cache
def _query(grammar: tree_sitter.Language, text: str) -> tree_sitter.Query:
    return tree_sitter.Query(grammar, text)


def _grammar(language: Language, file: str) -> tuple[tree_sitter.Language, str]:
    return next(g for suffix, g in language.grammars.items() if file.endswith(suffix))


def _free(root: tree_sitter.Node, grammar: tree_sitter.Language, text: str) -> list[tree_sitter.Node]:
    """T-0137: the `@local.reference`s of a locals query that no `@local.definition` before them binds, in their
    `@local.scope` or one it inherits from, the file's last."""
    query = _query(grammar, text)
    order = {"local.scope": 0, "local.definition": 1, "local.reference": 2}
    marks = [(node.start_byte, order[role], node, query.pattern_settings(index).get("local.scope-inherits") != "false")
             for index, captures in tree_sitter.QueryCursor(query).matches(root)
             for role, nodes in captures.items() if role in order for node in nodes]
    marks.sort(key=lambda m: (m[0], m[1], -m[2].end_byte))
    defined = {(m[2].start_byte, m[2].end_byte) for m in marks if m[1] == 1}
    scopes: list[tuple[int, set[bytes], bool]] = [(root.end_byte + 1, set(), False)]  # (its end, its names, inherits)
    free = []
    for start, role, node, inherits in marks:
        while len(scopes) > 1 and scopes[-1][0] <= start:
            scopes.pop()
        if role == 0:
            scopes.append((node.end_byte, set(), inherits))
        elif role == 1:
            scopes[-1][1].add(node.text)
        elif (node.start_byte, node.end_byte) not in defined:
            for _, names, inheriting in reversed(scopes):
                if node.text in names:
                    break
                if not inheriting:
                    free.append(node)
                    break
    return free


def parsed(parser: tree_sitter.Parser, source: bytes) -> tuple[bytes, tree_sitter.Node]:
    """T-0196: a file's tree and the source it is of. Kotlin's grammar (1.1.0) reads some top-level declarations under
    two annotations or more as an expression, with no error, and the file loses them: no `.kt` has an expression there,
    so such a one's annotations but the last are blanked, their lines kept, and the file parsed again."""
    while True:
        root = parser.parse(source).root_node
        extra = []
        for node in root.named_children:
            annotations = []
            while node.type == "annotated_expression":  # Kotlin's alone
                annotations += [c for c in node.named_children if c.type == "annotation"]
                node = node.named_children[-1]
            # `@Suppress ("x")`: the annotation's own arguments, the declaration after it well read
            if annotations and node.type not in ("annotation", "parenthesized_expression"):
                extra += annotations[:-1] or annotations
        if not extra:
            return source, root
        for a in extra:
            source = source[:a.start_byte] + re.sub(rb"[^\n]", b" ", source[a.start_byte:a.end_byte]) \
                + source[a.end_byte:]


def read(language: Language, file: str, source: bytes) -> tuple[list[Definition], list[Use], bool]:
    """A file's definitions and uses, each use with its owner, and whether it is generated (`_generated`). Raises
    SyntaxError if the file does not parse and the language is not `tolerant`."""
    grammar, text = _grammar(language, file)
    original = source
    if language.erased:
        source = language.erased.sub(lambda m: b" " * len(m[0]), source)
    if language.renamed:
        source = language.renamed.sub(lambda m: re.sub(rb"\S", b"_", m[0]), source)
    parser = tree_sitter.Parser(grammar)
    source, root = parsed(parser, source)
    if root.has_error and language.unread:
        before, after = language.wrapped
        source = language.unread.sub(
            lambda m: re.sub(rb"[^\n]", b" ", m[0]) if parser.parse(before + m[0] + after).root_node.has_error
            else m[0], source)
        root = parser.parse(source).root_node
    # shortcut: unless the language is `tolerant`, one error node skips the whole file (protobuf: 3 Kotlin files,
    # BACKLOG.md); to make it `tolerant` once measured on its host, or a newer grammar, when one is published.
    if root.has_error and not language.tolerant:
        raise SyntaxError(file)
    generated = _marked(root, original)  # erasure keeps every length: the tree's offsets hold in `original`
    # (start, end, role, name) -> (start, end, role, name node, receiver, node, ...): a node two patterns capture is one,
    # `@outside` if either says so (Rust's `impl<T> Tr for T` is an `impl` too)
    found: dict[tuple[int, int, str, int], tuple] = {}

    def capture(tree: tree_sitter.Node, shift: tuple[int, int] = (0, 0), depth: int = 0, items: bool = False) -> None:
        """The captures of a tree: the file's, or (T-0112) a macro's arguments parsed again, `shift` (bytes, rows)
        from their place in the file, `depth` macros deep, `items` when they stand at an item's place (T-0131)."""
        delta = shift[0]
        for _, captures in tree_sitter.QueryCursor(_query(grammar, text)).matches(tree):
            if "tokens" in captures:
                if depth < 3 and captures["name"][0].text.decode("utf-8", "replace") not in language.templates:
                    up = captures["tokens"][0].parent.parent
                    up = up.parent if up is not None and up.type == "expression_statement" else up
                    # T-0131: a module's, an `impl`'s or a trait's body, or the braces of a macro so placed
                    placed = up is not None and (up.type in language.places or items and up.type == "block" and
                                                 up.start_byte == len(language.wrapped[0]))
                    reparse(captures["tokens"][0], shift, depth, placed)
                continue
            if "suite" in captures and not (language.tests and language.tests.fullmatch(
                    captures["_test"][0].text.decode("utf-8", "replace"))):
                continue  # not a test macro: its other captures read it (the function `TEST_2D`)
            role = min(captures.keys() & ROLES.keys(), key=ROLES.get)
            node, name = captures[role][0], captures["name"][0]
            # a macro's arguments: their uses only, but the items of one at an item's place; never the wrapper
            if depth and role not in USES and (not items or node.start_byte < len(language.wrapped[0])):
                continue
            if name.is_missing:  # a name the grammar inserted to recover: C++'s `enum : int {..}` (T-0034)
                continue
            key = (node.start_byte + delta, node.end_byte + delta, role, name.start_byte + delta)
            foreign = "outside" in captures or key in found and found[key][-1]
            typed = found[key][6] if role == "member" and key in found else None  # T-0206: of two captures, the typed
            found[key] = (*key[:3], name, captures.get("receiver", [None])[0], node,
                          captures.get("qualifier", [typed])[0], "extension" in captures, "base" in captures,
                          "local" in captures, shift, captures.get("suite", [None])[0], foreign)

    def reparse(tokens: tree_sitter.Node, shift: tuple[int, int], depth: int, items: bool) -> None:
        """T-0112: a macro's arguments, a `@tokens` capture the grammar leaves unparsed (Rust's `assert_eq!(f(x), y)`),
        parsed again as an expression in the language's `wrapped` text; their uses are the enclosing definition's, at
        their place in the file. Arguments that do not parse so (`assert_matches!(x, P if ..)`) are left, as before.
        shortcut: 3 macros deep (`assert_eq!(vec![f()], ..)`); to go deeper if a host's calls are lost there.
        shortcut: a pattern argument without a guard reads as a call (`matches!(e, Error::Io(_))`, a send `Io`, mostly
        `external`), and a definition among them is none (`m! { fn g() { h() } }`: `h` is the enclosing definition's),
        but in a macro at an item's place, a `places` node's child (T-0131: tokio's `cfg_rt! { pub fn spawn() {..} }`,
        whose braces are items of that place); to skip a pattern's position if a host's sites suffer."""
        before, after = language.wrapped
        sub = parser.parse(before + tokens.text + after).root_node
        if not sub.has_error:  # the wrapper sits on the first row: a row of `sub` is one of the file from the tokens'
            capture(sub, (shift[0] + tokens.start_byte - len(before), shift[1] + tokens.start_point[0]), depth + 1,
                    items)

    capture(root)
    if language.locals:  # T-0137: a free reference is a call, unless it is another capture's name (`def b`, `x.b`)
        named = {f[3].start_byte for f in found.values()}
        for ref in _free(root, grammar, language.locals):
            if ref.start_byte not in named:
                key = (ref.start_byte, ref.end_byte, "call", ref.start_byte)
                found[key] = (*key[:3], ref, None, ref, None, False, False, False, (0, 0), None, False)
    # a `@suite`'s definition (gtest's `TEST_F(S, A)`, T-0105) is its node's only one: not the function `TEST_F` too
    suited = {key[:3] for key, f in found.items() if f[-2] is not None}
    found = {key: f for key, f in found.items() if key[:3] not in suited or f[-2] is not None}
    definitions, uses = [], []
    # A file's definitions of one kind and name are one: Rust's `struct T` and its `impl T`, Java's overloads.
    # shortcut: the line (and the extent) is the first one's; to give the node every line if `explain --source`
    # needs the others. A class in a class is `Outer.Inner` (T-0043), so `X.Builder` and `Y.Builder` stay apart.
    by_kind_name: dict[tuple[str, str], Definition] = {}
    stack: list[tuple[int, Definition]] = []  # the open definitions: (their end, them)
    bare = None  # the last action without a body, and its node: it leads to the case that follows it
    # By position, an outer node before the inner one it starts with (`f(g())`), a definition before a use there.
    declared = set()  # the (kind, name) a capture other than an `@extension` defines
    inside = set()  # the (kind, name) a capture other than an `@outside` defines: `impl T` beside `impl Tr for std::T`
    members = set()  # the (kind, name) a capture other than a `@local` defines: a method beside a nested namesake
    lines: dict[tuple[str, str], list[int]] = defaultdict(list)
    overloads: dict[tuple[str, str], list[Definition]] = defaultdict(list)  # (kind, name) -> each declaration
    # T-0208: a C# name's declarations met so far, the last one's scope the innermost: (its end, `_cs_type`, its start); a type
    # parameter's by `<T`, of no type. `met`: those not asked for yet, as most never are and a scope is long to find
    bound: dict[str, list[tuple[int, str | Value, int]]] = defaultdict(list)
    met: dict[str, list[tuple[int, tree_sitter.Node]]] = defaultdict(list)
    branches = language.name == "csharp" and IF.search(original)

    def nearest(name: str, start: int) -> str | Value | None:
        """What binds the C# name so declared nearest, None when no local, parameter or type parameter is."""
        for at, node in met.pop(name, ()):
            typed = written(node, at)
            if not typed and node.type == "variable_declarator" and len(node.named_children) > 1 \
                    and node.parent.child_by_field_name("type").type == "implicit_type":
                typed = value([c for c in node.named_children if c.type != "comment"][-1]) or ""
            elif not typed and node.type in ("implicit_parameter", "parameter") and node.child_by_field_name("type") is None:
                typed = given_to(node) or ""
            if isinstance(typed, Value):
                deep = typed
                for _ in range(CS_VARS):
                    deep = deep.bound if isinstance(deep, Value) else None
                typed = "" if isinstance(deep, Value) else typed
            up = _cs_scope(node)
            if nearest(name, at) not in (None, typed) and bound[name][-1][0] == up.end_byte:
                typed = ""  # in each branch of an `#if`, two types
            bound[name].append((up.end_byte, typed, up.start_byte))
        while bound.get(name) and bound[name][-1][0] <= start:
            bound[name].pop()
        # the value of a name declared before may be asked for once a lambda after it is met: `b.F(b => ..)`
        return next((typed for _, typed, since in reversed(bound.get(name, ())) if since <= start), None)

    def written(node: tree_sitter.Node, start: int) -> str:
        """`_cs_type`, but "" for a type parameter."""
        typed = _cs_type(node)
        return "" if typed and nearest("<" + re.match(r"\w*", typed)[0], start) is not None else typed

    def value(node: tree_sitter.Node) -> Value | None:
        """T-0214: a C# expression's, None when it is no call's, no path's, no `new C()`'s nor a `(C)x`'s."""
        steps, awaited = [], False
        while len(steps) < STEPS:
            kind = node.type
            if kind in ("parenthesized_expression", "await_expression") or kind == "postfix_unary_expression" \
                    and node.children[-1].type == "!":
                awaited = awaited or kind == "await_expression"
                node = next((c for c in node.named_children if c.type != "comment"), None)
                if node is None:
                    return None
                continue
            if kind in ("cast_expression", "object_creation_expression"):
                typed = "" if awaited else written(node, node.start_byte)
                return Value("", typed, tuple(reversed(steps))) if typed else None
            call = kind == "invocation_expression"
            of = node.child_by_field_name("function") if call else node
            text = "" if call or of.end_byte - of.start_byte > TEXT else re.sub(r"\s+", "", of.text.decode("utf-8", "replace"))
            if CS_PATH.fullmatch(text) and of.type in (
                    "identifier", "this", "base", "member_access_expression", "conditional_access_expression"):
                first = None if awaited else nearest(re.match(r"\w+", text)[0], of.start_byte)
                return None if awaited or first == "" else Value(text, first, tuple(reversed(steps)))
            on = of.child_by_field_name("expression") or of.child_by_field_name("condition")
            named = of if on is None else of.child_by_field_name("name") or of.named_children[-1].child_by_field_name("name")
            if named is None or named.type not in ("identifier", "generic_name") or on is None and not call:
                return None
            generics = named.type == "generic_name"
            name = (named.named_children[0] if generics else named).text.decode("utf-8", "replace")
            if awaited and name == "ConfigureAwait" and call and on is not None:  # of the same value
                node = on
                continue
            steps.append(Step(name, call, *(None, None) if not call or branches and _branched(node, original) else
                              _cs_arguments(node, generics), awaited))
            node, awaited = on, False
            if on is None:
                return Value("", None, tuple(reversed(steps)))
        return None

    def given_to(node: tree_sitter.Node) -> Value | None:
        """T-0219: what an untyped C# lambda's parameter is, by the call the lambda is an argument of."""
        beside = [c for c in node.parent.named_children if c.type == "parameter"] if node.type == "parameter" else [node]
        argument = (node.parent.parent if node.type == "parameter" else node.parent).parent
        if argument is None or argument.type != "argument" or argument.parent.parent.type != "invocation_expression":
            return None
        call, named = value(argument.parent.parent), argument.child_by_field_name("name")
        if call is None or call.steps[-1].arity is None:
            return None
        place = named.text.decode("utf-8", "replace") if named is not None else [
            c for c in argument.parent.named_children if not c.type.startswith(("comment", "preproc"))].index(argument)
        return call._replace(given=(place, beside.index(node), len(beside)))

    def bindings(node: tree_sitter.Node, used: str, start: int) -> tuple[str | Value | None, Value | None]:
        """`Use.bound` and `Use.on` of a C# send, of its text."""
        if CS_PATH.fullmatch(used):
            return nearest(used.partition(".")[0].rstrip("?!"), start) if met or bound else None, None
        of = node.child_by_field_name("function")
        on = of.child_by_field_name("expression") or of.child_by_field_name("condition")
        return None, on and value(on)

    for start, end, role, name_node, receiver, node, qualifier, extension, base, local, (delta, rows), suite, foreign \
            in sorted(found.values(), key=lambda f: (f[0], -f[1], f[2] in USES)):
        while stack and stack[-1][0] <= start:
            stack.pop()
        # from the text before `renamed` (`readonly`, not `________`): every length kept, the offsets hold
        name = original[name_node.start_byte + delta:name_node.end_byte + delta].decode("utf-8", "replace")
        line = name_node.start_point[0] + 1 + rows
        if suite is not None:
            name = f"{suite.text.decode('utf-8', 'replace')}.{name}"
        if role in SCOPES:  # its path, and the name an import gives: its alias, its last name, or `*` (a `;` may follow)
            if role == "alias":  # the name it gives, what it names; one for every file by its qualifier, `global`
                given = re.fullmatch(r"\s*(global\s)?.*?(\w+)\s*=\s*", source[start:name_node.start_byte].decode(
                    "utf-8", "replace"), re.S)
                uses.append(Use(role, given[2], line, None, re.sub(r"\s+|^global::|<.*", "", name),
                                "global" if given[1] else None))
                continue
            if role == "member" and language.name == "csharp":
                up = node if node.type in _CS_MEMBERS else node.parent.parent
                if node.type == "type_parameter" or up is None or up.type not in _CS_MEMBERS:
                    met["<" * (node.type == "type_parameter") + name].append((start, node))
                    if not "A" <= name[:1] <= "Z":  # what a capitalised name hides, `X.m()` asks (T-0198)
                        continue
                    text = typed = "local"
                else:
                    typed = written(node, start)
                    parts = up.children if up.type.startswith(("field", "event", "property")) else ()
                    text = " ".join([up.type, *(c.text.decode("utf-8", "replace") for c in parts if c.type in HEADER)])
                uses.append(Use(role, name, line, stack[-1][1] if stack else None, text, typed))
                continue
            if role in ("member", "parameter", "modifier"):
                text = name
                if role == "parameter":  # whole, and the `=` of a default, which the grammar puts after it
                    text = node.text.decode("utf-8", "replace") + "=" * (getattr(node.next_sibling, "type", "") == "=")
                elif role == "member":  # what it is declared in: `class_body`, a property, `statements`, a local (T-0206)
                    up = node.parent
                    while up.type in ("pattern", "property_declaration", "protocol_property_declaration", "enum_entry"):
                        up = up.parent
                    text = up.type
                uses.append(Use(role, name, line, stack[-1][1] if stack else None, text,
                                qualifier.text.decode("utf-8", "replace") if qualifier else None))
                continue
            if role == "header":
                whole = node.parent
                parts = [c.text.decode("utf-8", "replace") for c in whole.children if c.type in HEADER]
                body = whole.child_by_field_name("body")
                before = original[name_node.end_byte:body.start_byte if body else whole.end_byte]
                if VARIED.search(before) or branches and whole.type == "method_declaration" and IF.search(before):
                    parts.append("#if")
                arity = stack[-1][1].arity if stack and stack[-1][1].kind == "overload" else _parameters(whole)
                if arity is None and whole.type == "method_declaration":
                    parts.append(_takes(whole))
                returned = _cs_returned(whole) if whole.type == "method_declaration" else ""
                if returned and nearest("<" + re.match(r"\w*", returned)[0], start) is not None:
                    returned = ""
                gives = _cs_gives(whole) if whole.type == "method_declaration" else ()
                if any(types and any(types) for _, types in gives):
                    gives = tuple((of, types and tuple(
                        t and ("" if nearest("<" + re.match(r"\w*", t)[0], start) is not None else t) for t in types))
                        for of, types in gives)
                uses.append(Use(role, name, line, stack[-1][1] if stack else None, " ".join([whole.type, *parts]),
                                returned, arity=arity,
                                labels=_cs_kinds(whole) if whole.type == "method_declaration" else None, gives=gives))
                continue
            rest = source[name_node.end_byte:end].decode("utf-8", "replace")
            alias = re.search(r"\bas\s+(\w+)", rest)
            uses.append(Use(role, "*" if "*" in rest else alias[1] if alias else name.rsplit(".", 1)[-1],
                            line, None, re.sub(r"\s+", "", name),
                            qualifier.text.decode("utf-8", "replace") if qualifier else None))
            continue
        if role in USES:
            used = source[start:name_node.end_byte + delta].decode("utf-8", "replace")
            # a path of names only, its generic arguments dropped (`Vec::<u8>`); `f().g`, `new C().g` have none
            last = re.fullmatch(r"(?:[\w:.]*(?:::|\.))?(\w+)(?:::)?(?:<.*>)?",
                                re.sub(r"\s+", "", qualifier.text.decode("utf-8", "replace"))) if qualifier else None
            owner = stack[-1][1] if stack else None
            # an extension's base list is its type's (`extension B: P`, the `@receiver`), else its class's
            heir = (receiver.text.decode("utf-8", "replace") if receiver is not None else
                    owner.name if owner and owner.kind == "class" else None) if base else None
            used = re.sub(r"\s+", "", used)  # a reference's whole path, which T-0140 reads (`a.b.C`), else 60 characters
            if role == "reference":
                arity, labels = _type_arguments(name_node) if base else None, None
            elif language.name == "csharp":
                arity, labels = _cs_arguments(node, original[name_node.end_byte:name_node.end_byte + 1] == b"<")
                arity = None if branches and _branched(node, original) else arity
            else:
                arity, labels = _arguments(node), _labels(node) if role == "send" and language.name == "swift" else None
            uses.append(Use(role, name, line, owner, used if role == "reference" else used[:TEXT],
                            last[1] if last else None, heir, arity, labels,
                            *(bindings(node, used, start) if language.name == "csharp"
                              and role == "send" else ())))
            continue
        if role == "action" and stack:
            continue  # a function's own `switch`, or one nested in an action: no entry point's, its calls stay there
        kind = role
        name = name.removeprefix(":")  # a Ruby symbol names the method a macro defines (`attr_reader :x`, T-0151)
        # shortcut: a `@receiver` is a last name, so a method declared outside its nested class (C++'s
        # `Outer::Inner::m`, Kotlin's `fun Outer.Inner.f()`, Swift's `extension Outer.Inner`) is `Inner.m`, apart from
        # the class's own `Outer.Inner.m`; to capture the receiver's whole path if a host's `explain` needs them together.
        cls = receiver.text.decode("utf-8", "replace") if receiver is not None else \
            next((d.name for _, d in reversed(stack) if d.kind == "class"), None)
        if language.nested and role == "function" and stack and stack[-1][1].kind != "class" \
                and node.parent is not None and node.parent.type == language.nested:
            cls, local = None, True
        if role in ("class", "abstract"):
            name = f"{cls}.{name}" if cls else name
        elif role != "action":  # an action is named as it is, in no class
            kind, name = ("method", f"{cls}.{name}") if cls else ("function", name)
        if (kind, name) not in by_kind_name:
            by_kind_name[kind, name] = Definition(kind, name, line)
            definitions.append(by_kind_name[kind, name])
        if not extension:
            declared.add((kind, name))
        if not local:
            members.add((kind, name))
        # an `@outside` block is no line of its class's (T-0102). shortcut: its methods merge with the file's others all
        # the same (`T.from` of `impl From<T> for std::T` beside `impl T`); to name them apart if a host's do.
        if not foreign:
            inside.add((kind, name))
            lines[kind, name].append(line)
        if bare and kind == "action" and bare[0].name != name:
            following = bare[1].next_named_sibling
            while following is not None and following.type == "comment":
                following = following.next_named_sibling
            if following == node:  # not past a `default:` or a case of another value, nor into another switch
                uses.append(Use("dispatches", name, line, bare[0], name))
        if kind == "action":
            # without a body: nothing but punctuation after its name (`case 'liste':`)
            empty = not re.search(rb"\w", source[name_node.end_byte:end])
            bare = (by_kind_name[kind, name], node) if empty else None
        # T-0157: a callable's each declaration owns its uses, an `overload` when its file declares it several times
        declaration = None
        if kind in OVERLOADABLE:
            declaration = Definition("overload", name, line, local=local, of=kind, index=len(overloads[kind, name]) + 1,
                                     arity=_parameters(node))
            overloads[kind, name].append(declaration)
        stack.append((end, declaration or by_kind_name[kind, name]))
    # marked once the whole file is read: its `struct T` may follow its `impl T`
    final = {d: d._replace(extension=(d.kind, d.name) not in declared, outside=(d.kind, d.name) not in inside,
                           lines=tuple(lines[d.kind, d.name]), local=(d.kind, d.name) not in members)
             for d in definitions}
    for key, declarations in overloads.items():  # one declaration is its group; several, each an `overload`
        for d in declarations:
            final[d] = d if len(declarations) > 1 else final[by_kind_name[key]]
    return list(dict.fromkeys(final.values())), [u._replace(owner=final.get(u.owner)) for u in uses], generated


# T-0079: what a tool writes in the leading comments of a file it generates: protobuf's compiler (every language it
# writes), Go's convention (a whole line), upb's amalgamator (a whole line, T-0107), FlatBuffers' flatc (every
# language it writes, T-0132). Below the first code, the same text marks nothing.
# shortcut: four markers only; to add a tool's marker when a host's `check` shows its files among the ambiguous names.
# shortcut: the Python and JS readers look for no marker, their generated files (`_pb2.py`) are named by
# `.gitattributes` only; to look for `GENERATED` from them when a host's `check` shows one among the ambiguous names.
GENERATED = re.compile(rb"Generated by the protocol buffer compiler\.\s+DO NOT EDIT!|^// Code generated .* DO NOT EDIT\.\r?$"
                       rb"|^/\* Amalgamated source file \*/\r?$"
                       rb"|automatically generated by the FlatBuffers compiler, do not modify", re.M)
GENERATED_WORDS = (b"DO NOT EDIT", b"Amalgamated", b"FlatBuffers")  # one is in each, found 25 times faster (T-0208)


def _marked(root: tree_sitter.Node, source: bytes) -> bool:
    """True if a known marker is in the file's leading comments (GLOSSARY.md, generated file): on the tree `read`
    parsed (T-0087), the text taken from the source before erasure."""
    if not any(w in source for w in GENERATED_WORDS) or not GENERATED.search(source):  # most files: no walk
        return False
    leading = []
    for child in root.children:
        if "comment" not in child.type and child.type != "php_tag":  # PHP's comments come after its `<?php`
            break
        leading.append(source[child.start_byte:child.end_byte])
    return bool(GENERATED.search(b"\n".join(leading)))


def _id(text: str) -> str:
    return re.sub(r"\W", "_", text).lower()


def _reader_language(name: str) -> Language | None:
    """The language of the reader `name` in `READERS`, as a worker finds it: its grammars do not pickle (ADR 0005)."""
    from graphe.readers import READERS  # here: graphe.readers imports this module
    reader = READERS.get(name)
    return reader.args[0] if isinstance(reader, functools.partial) else None


def _read_named(name: str, root: Path, tests: re.Pattern[str] | None, rel: str) -> tuple[list[Definition], list[Use],
                                                                                       bool] | None:
    """`_read_file` in a worker, the language sent by its reader's name, with the host's `tests`."""
    return _read_file(_reader_language(name)._replace(tests=tests), root, rel)


def _read_file(language: Language, root: Path, rel: str) -> tuple[list[Definition], list[Use], bool] | None:
    """`read` of a file of the host, None if it does not parse."""
    try:
        return read(language, rel, (root / rel).read_bytes())
    except SyntaxError:
        return None


def _class_name(whole: str) -> str:
    """The class a member's whole name is in: `Outer.Inner` of `Outer.Inner.m`."""
    return whole.rsplit(".", 1)[0]


def _imports(language: Language, file: str) -> bool:
    """T-0140: whether the query of a file captures `@import` (Kotlin's, not Java's): its references are `_seen`. By its
    text: to compile Swift's took 1.6 s, for nothing when other processes read the files (T-0206)."""
    return re.search(r"@import\b", _grammar(language, file)[1]) is not None


def _seen(uses: list[Use], named_in: dict[str, set[str]], paths: set[str]) -> dict[Use, Use]:
    """T-0140: the uses of a file whose query reads its imports (Kotlin's), each as it is linked, its references to the
    host's classes it sees only, as Kotlin resolves a name; an alias by the name it imports. A bare `C` is seen
    imported from a class of the host (its whole path, `import a.b.Outer.Inner`), else declared in the file's package,
    its file's or another's, Java's too;
    `Outer.C` if `Outer` is seen; `a.b.C`, a path of lower-case names, if it is a host's class. Any other is the standard
    library's or a library's (`ByteArray(32)`, `Exception()`, `kotlin.ByteArray(n)`, `: Map.Entry<K, V>`): no reference.
    shortcut: a star import (none on the sample hosts) sees its package's classes by their bare name, a nested one too
    (as its own package's do), a nested class of a supertype is unseen in its heir, and `x.Inner()` (an inner class on
    an instance) is taken for a package's; to read them if a host's `callers` of a class miss its own.
    A seen name is still linked by its name over the family; the Kotlin reader, which knows the class its import
    designates, settles it first (T-0141)."""
    package = next((u.text for u in uses if u.kind == "package"), "")
    imported = {u.name: u.text for u in uses if u.kind == "import" and u.name != "*"}
    visible = named_in[package].union(*(named_in[u.text] for u in uses if u.kind == "import" and u.name == "*"))

    def seen(name: str) -> bool:
        return imported[name] in paths if name in imported else name in visible

    kept = {}
    for u in uses:
        kept[u] = u
        if u.kind == "reference":
            first, dot, _ = u.text.partition(".")
            if not (seen(first) if first[:1].isupper() else u.text in paths):
                del kept[u]
            elif not dot and u.name in imported:
                kept[u] = u._replace(name=imported[u.name].rsplit(".", 1)[-1])
    return kept


def _renamed(uses: list[Use], shared: dict[str, str], paths: set[str]) -> list[Use]:
    """T-0197: a file's uses, what it names by an alias (C#'s `using X = A.B.C;`, `shared` the host's `global` ones)
    named `C`: a send `X.m()`, a reference `X`. When no class of the host is `A.B.C`, or ends so (`using X = C;` in its
    namespace), it is a library's: the send is `outside`, the reference dropped. An alias of a namespace is seen in
    `X::C` and `X.C` only, which their last name links.
    shortcut: a file's classes are in its first namespace, so an alias of a second one's class is taken for a
    library's, and of two aliases of one name (an `#if` and its `#else`) the last counts; to read each if a host's do.
    Only an alias qualifies its send: in any other `C.m()`, `C` may be a property (`Value.GetHashCode()`), which the C#
    reader tells from a class (T-0201)."""
    aliases = shared | {u.name: u.text for u in uses if u.kind == "alias"}
    if not aliases:
        return uses
    host = {a: any(p == path or p.endswith("." + path) for p in paths) for a, path in aliases.items()}
    kept = []
    for u in uses:
        if u.kind == "reference":  # its text runs from its base list or its `new`: `:B,X`, `newX`, not `newpb::X`
            name = None if u.text.removesuffix(u.name).endswith(("::", ".")) else u.name
        else:
            name = u.text.partition(".")[0]
            name = name if u.text == f"{name}.{u.name}"[:TEXT] else None  # not `x.X.m()`, `f()`
        if name in aliases:
            path = aliases[name].rsplit(".", 1)[-1]
            if u.kind == "send":
                u = u._replace(qualifier=path) if host[name] else u._replace(kind="outside")
            elif host[name]:
                u = u._replace(name=path)
            elif u.heir:
                u = u._replace(kind="foreign", name=aliases[name])
            else:
                continue
        kept.append(u)
    return kept


def contribute(language: Language, project, resolve=None, reader=None) -> dict:
    """The contribution of one language (docs/contribution.md): only its own definitions are linked. A host without
    its files contributes nothing, not even an empty coverage. `resolve`, a dedicated reader's (the Java reader's,
    T-0180), is given the project and the files read, `(rel, file id, held, uses)`, and returns what settles a use:
    `(rel, use)` -> `(targets, verdict)`, `ours` with one target for sure, `ours?` with one by name, any other verdict
    with none, or None to leave it to the name, as below; a third element says that its target is not to be refined by
    the arguments' count (the Swift reader's, T-0206, which reads the defaults). A `reference` may be settled too
    (Kotlin's `C(..)`, T-0141): to a class, a `references` link, or to the function it calls. `reader`, in place of `resolve` (the Rust reader's,
    T-0184), is given the project and the files that parse, before any node, and returns the classes `(rel, name)` a file only extends that
    are none of the host's (`@outside`, joined to no class) and its `resolve`, its tables read once."""
    paths = sorted({p for suffix in language.grammars for p in project.files(suffix)})
    if not paths:
        return {}
    nodes, links, sites, ids = [], [], [], set()

    def node(nid: str, label: str, kind: str, rel: str, line: int, name: str) -> str:
        base, n = nid, 2  # made unique (`Get` and `get`, two `init`): an id taken would merge them
        while nid in ids:
            nid, n = f"{base}_{n}", n + 1
        ids.add(nid)
        nodes.append({"id": nid, "label": label, "kind": kind, "source_file": rel, "source_location": f"L{line}",
                      "name": name})
        return nid

    def link(source: str, target: str, relation: str, rel: str, line: int, sure: bool = True) -> None:
        links.append({"source": source, "target": target, "relation": relation,
                      "confidence": "EXTRACTED" if sure else "INFERRED", "source_file": rel,
                      "source_location": f"L{line}", "context": ""})

    read_files = []  # (rel, the file's id, its definitions, the id of each that has its node, the uses)
    files = []  # (rel, the file's id, the id of each definition, the uses)
    marked = []  # the generated files (T-0079)
    skipped = {}  # the files that do not parse, with their reason (T-0155)
    callables: dict[str, list[str]] = defaultdict(list)  # bare name -> function and method ids
    classes: dict[str, list[str]] = defaultdict(list)
    methods: dict[tuple[str, str], list[str]] = defaultdict(list)  # (bare class name, bare name) -> method ids
    declared = set()  # the bare names of the classes the host declares, not only extends (std's `HashMap`)
    rels = [path.relative_to(project.root).as_posix() for path in paths]
    fold = str.lower if language.folded else str  # the key of a name in every table of names (T-0145)
    # T-0092 (ADR 0005): the files read over processes, the linking below on their results in their order, so the graph
    # is the same. A worker finds the language by its reader's name (a generic language is named as its reader): a
    # language that is not its reader's (a test's) is read here.
    split = sum(p.stat().st_size for p in paths) >= SPLIT_BYTES and _reader_language(language.name) is language
    if (macros := project.configuration.get("test_macros")) is not None:  # T-0144: in place of the language's
        if not isinstance(macros, list) or not all(isinstance(m, str) for m in macros):
            raise RuntimeError(f'[{language.name}] test_macros ({graphe_root.CONFIGURATION}): a list of names, '
                               '["TEST", "TEST_F"]')
        language = language._replace(tests=re.compile("|".join(map(re.escape, macros))))
    if split:
        with ProcessPoolExecutor(min(SPLIT_WORKERS, os.cpu_count() or 1)) as pool:
            results = list(pool.map(functools.partial(_read_named, language.name, project.root, language.tests), rels,
                                    chunksize=8))
    else:
        results = [_read_file(language, project.root, rel) for rel in rels]
    # T-0184: the classes `reader` names, `(rel, name)`, are `@outside` too, a file's `use` saying what it extends
    away, resolve = reader(project, [rel for rel, r in zip(rels, results, strict=True) if r]) if reader else (
        set(), resolve)
    if away:
        for k, (rel, r) in enumerate(zip(rels, results, strict=True)):
            new = {d: d._replace(outside=True) for d in (r[0] if r else ())
                   if d.kind == "class" and d.extension and (rel, d.name) in away}
            if new:  # a use's owner is a definition, the class's own (a `const` of its `impl`) the new one
                results[k] = ([new.get(d, d) for d in r[0]],
                              [u._replace(owner=new.get(u.owner, u.owner)) for u in r[1]], r[2])
    # T-0102: a class a file only extends (Rust's `impl T`, `impl Tr for T`) joins the class of that whole name, when
    # one file declares it: no node of its own, its uses that class's, its methods contained by that class (by name)
    # and by their file. One `@outside` (`impl<T> Tr for T`, `impl Tr for std::time::Duration`, another crate's type by
    # the Rust reader, T-0184) stays its file's class. Outside by its file and its name: a file extending both the
    # host's `Uuid` and `uuid::Uuid` joins both to the host's, as before.
    # shortcut: declared in several files (libsignal's 26 `Error`s) or in none, it stays its file's class too, the
    # Rust reader's `use` telling only another crate's type from the host's, not which host `Error` it extends; to
    # tell it if a host's `T { .. }` suffer.
    declaring = Counter(fold(d.name) for r in results if r for d in r[0] if d.kind == "class" and not d.extension)
    for rel, result in zip(rels, results, strict=True):
        if result is None:
            print(f"graphe: {rel} does not parse ({language.name}): skipped", file=sys.stderr)
            skipped[rel] = f"does not parse ({language.name})"
            continue
        definitions, uses, generated = result
        overloaded = [d for d in definitions if d.kind == "overload"]  # T-0157: their nodes once every other's is made
        definitions = [d for d in definitions if d.kind != "overload"]
        if generated:
            marked.append(rel)
        fid = node(_id(rel), rel.rsplit("/", 1)[-1], "file", rel, 1, rel)
        own = {d: node(f"{fid}_{d.kind}_{_id(d.name)}" if d.kind in ("action", "abstract") else f"{fid}_{_id(d.name)}",
                       d.name if d.kind in ("class", "action") else f"{d.name}()", d.kind, rel, d.line, d.name)
               for d in definitions if not (d.extension and not d.outside and declaring[fold(d.name)] == 1)}
        read_files.append((rel, fid, definitions, own, uses, overloaded))
    # T-0157: a declaration of an overloaded callable is a node `overload`, which its group (the node of the name, its id
    # unchanged) contains; made after every other node, so that no id moves
    groups: dict[str, list[tuple[str, int | None]]] = defaultdict(list)  # a group's id -> its overloads' (id, arity)
    for rel, fid, _, own, _, overloaded in read_files:
        group_of = {(d.kind, d.name): i for d, i in own.items()}
        for d in overloaded:
            group = group_of[d.of, d.name]
            own[d] = node(f"{fid}_overload_{_id(d.name)}", f"{d.name}()", "overload", rel, d.line, d.name)
            link(group, own[d], "contains", rel, d.line)
            groups[group].append((own[d], d.arity))
    declaration = {fold(d.name): i for *_, own, _, _ in read_files for d, i in own.items() if d.kind == "class" and not d.extension}
    # T-0140: the classes of each package, by their bare name and by their whole path (`a.b.Outer.Inner`)
    named_in: dict[str, set[str]] = defaultdict(set)
    paths = set()
    for _, _, definitions, _, uses, _ in read_files:
        package = next((u.text for u in uses if u.kind == "package"), "")
        for d in definitions:
            if d.kind == "class" and not d.outside:
                named_in[package].add(d.name.rsplit(".", 1)[-1])
                paths.add(f"{package}.{d.name}" if package else d.name)
    shared = {u.name: u.text for *_, uses, _ in read_files for u in uses if u.kind == "alias" and u.qualifier}
    if any(u.kind == "alias" for *_, uses, _ in read_files for u in uses):
        read_files = [(*f[:4], _renamed(f[4], shared, paths), f[5]) for f in read_files]
    also: dict[str, list[str]] = defaultdict(list)  # a class's id -> the `file:Lline` of each extension it joined
    seen, written = {}, {}  # a file -> its uses as linked by name (`_seen`), as written
    for rel, fid, definitions, own, uses, overloaded in read_files:
        held = {d: own.get(d) or declaration[fold(d.name)] for d in [*definitions, *overloaded]}
        in_file = {d.name: i for d, i in own.items() if d.kind == "class"}
        joined = {d.name for d in definitions if d not in own}
        anonymous = {d.name for d in definitions if d.kind == "class" and d.outside and not d.extension}
        for d in definitions:
            if d not in own:
                # joined: its class has its node, its links, elsewhere, and its blocks here for the core (`also`)
                also[held[d]] += [f"{rel}:L{line}" for line in d.lines]
                continue
            # by the bare name a use carries: `Inner` for `Outer.Inner`, `m` for `T.m`; no call reaches an action, no
            # reference an `@outside` (`impl<T> Tr for T` is no host's `struct T`); a function's name is whole, so a
            # gtest test (`S.A`) is no call's, nor the core's, which reaches a function by its label (T-0116).
            if d.kind != "action" and not (d.kind == "class" and d.outside):
                bare = d.name if d.kind == "function" else d.name.rsplit(".", 1)[-1]
                (classes if d.kind == "class" else callables)[fold(bare)].append(held[d])
            if d.kind == "class" and not d.extension and not d.outside:  # Java's anonymous `Runnable` is no host's
                declared.add(fold(d.name.rsplit(".", 1)[-1]))
            cls = _class_name(d.name) if d.kind in ("method", "abstract") else None
            # an anonymous `Retriever`'s `get` is no `Retriever.get()` (T-0103), a nested `check` no `C.check()` (T-0104)
            if cls and cls not in anonymous and not d.local:
                methods[tuple(map(fold, d.name.rsplit(".", 2)[-2:]))].append(held[d])
            # a method's class holds it when it is defined in the same file (a receiver's type, Kotlin's, may be in another one); the
            # class its file's extension joined holds it too, by name (T-0102), and a member's one class elsewhere (T-0130)
            link(in_file.get(cls, fid), held[d], "contains", rel, d.line)
            if cls in joined or (language.members and cls and not d.local and cls not in in_file
                                 and cls not in anonymous and declaring[fold(cls)] == 1):
                link(declaration[fold(cls)], held[d], "contains", rel, d.line, sure=False)
        written[rel] = uses
        if _imports(language, rel):
            seen[rel] = _seen(uses, named_in, paths)
            uses = [seen[rel][u] for u in uses if u in seen[rel]]
        files.append((rel, fid, held, uses))
    for n in nodes:
        if n["id"] in also:
            n["also"] = also[n["id"]]
    functions ={n["id"] for n in nodes if n["kind"] == "function"}
    # T-0104: a nested function is no member, no send's candidate; a bare call reaches it from its file only (T-0152,
    # as an rspec `let`). shortcut: from anywhere in its file, its scope unread, preferred there (T-0148); to read the
    # enclosing function's if a host's nested names make its calls ambiguous.
    local_ids = {i for *_, held, _ in files for d, i in held.items() if d.local}
    # T-0148: a method's id -> its class's whole name, a nested function's too (`class_of`), a member's only
    # (`member_of`); a node's id -> its file
    class_of = {i: fold(_class_name(d.name)) for *_, held, _ in files for d, i in held.items()
                if d.kind in ("method", "abstract")}
    member_of = {i: c for i, c in class_of.items() if i not in local_ids}
    file_of = {n["id"]: n["source_file"] for n in nodes}

    def caller_class(caller: Definition | None) -> str | None:
        """T-0148: the class a bare call is made in, folded: a class's body its class, a method's its class, a gtest
        test's (`S.A`) its suite; None in a file's body, an action's or a function's."""
        if caller is None or caller.kind == "action" or caller.kind != "class" and "." not in caller.name:
            return None
        return fold(caller.name if caller.kind == "class" else _class_name(caller.name))

    declarations = {n["id"]: Path(n["source_file"]).suffix for n in nodes if n["kind"] == "abstract"}
    # T-0081: a method overrides the declaration of its name in its class (Swift's protocol extension) or in a class
    # its base list names, when there is one: its class by its whole name (its bases gathered from all its files,
    # Swift's extensions), a base by its bare name, as a use names it.
    # shortcut: the direct bases only, so `C extends A implements I` where `A` leaves `I.m` abstract does not
    # override `I.m`; to walk the bases when a host's calls through an inherited interface stay ambiguous.
    # shortcut: by the name, not the signature, so a concrete `f()` beside an `abstract f(int)` of its class overrides
    # it; to compare the parameters if a host's overloads are linked to their abstract sibling.
    bases: dict[str, set[str]] = defaultdict(set)  # a class's whole name -> the bare names in its base lists
    for *_, uses in files:
        for u in uses:
            if u.heir:
                bases[fold(u.heir)].add(fold(u.name))
    settle = resolve(project, files) if resolve else None
    above: dict[str, set[str]] = defaultdict(set)  # a class's whole name -> the bases' ids the language's reader settles
    for rel, uses in written.items() if settle else ():
        for u in uses:
            if u.heir and (found := settle(rel, u)) is not None:
                above[fold(u.heir)].update(found[0])
    class_ids = {(rel, fold(d.name)): i for rel, _, held, _ in files for d, i in held.items() if d.kind == "class"}
    abstracts: dict[str, list[str]] = defaultdict(list)  # a declaration's whole name -> its ids
    for n in nodes:
        if n["id"] in declarations:
            abstracts[fold(n["name"])].append(n["id"])
    overrides: dict[str, set[str]] = defaultdict(set)  # a method's id -> the declarations it overrides
    for rel, _, held, _ in files:
        for d, i in held.items():
            if d.kind == "method" and not d.local:
                cls, name = d.name.rsplit(".", 1)
                for targets in [abstracts.get(fold(d.name), [])] + [
                        [t for t in methods.get((base, fold(name)), []) if t in declarations]
                        for base in sorted(bases[fold(cls)])]:
                    if len(targets) > 1:  # libsignal's `SessionStore`, Java's and an internal Kotlin one (T-0141)
                        targets = [t for t in targets if class_ids.get((file_of[t], class_of[t])) in above[fold(cls)]] \
                            or [t for t in targets if declarations[t] == Path(rel).suffix]
                    if len(targets) == 1 and targets[0] not in overrides[i]:
                        overrides[i].add(targets[0])
                        link(i, targets[0], "overrides", rel, d.line, sure=False)
    referred = {i for ids_ in classes.values() for i in ids_}
    for rel, fid, held, _ in files:
        actions = {d.name: i for d, i in held.items() if d.kind == "action"}
        for u in written[rel]:
            owner = held[u.owner] if u.owner else fid
            if u.kind == "dispatches":
                link(owner, actions[u.name], "dispatches", rel, u.line)
                continue
            if u.kind in SCOPES:
                continue
            if u.kind == "outside":  # T-0197
                sites.append({"verdict": "external", "file": rel, "line": u.line, "name": u.name, "text": u.text})
                continue
            settled = settle(rel, u) if settle else None
            if settled is None and rel in seen and (u := seen[rel].get(u)) is None:
                continue  # a reference to no class of the host the file sees (T-0140)
            ours = (classes if u.kind == "reference" else callables).get(fold(u.name), [])
            # T-0080: `T::f()`, `C.f()` sent on a class of the host: only its methods `f` are candidates, a common
            # name too, still by name (the class is found by its name, no import read); none, the name alone decides
            # as before (a static method `C` inherits).
            # shortcut: no imports, so a library's type named like a declared one is taken for it, a variable so
            # named too; where a language's reader reads its imports, it settles that call before (Java's, T-0180;
            # Rust's `use`, T-0131).
            qualifier = fold(u.qualifier or "")
            named = methods.get((qualifier, fold(u.name)), []) if qualifier in declared else []
            built = u.kind == "reference"  # its target a class, not a function
            if settled is not None:
                ours, verdict, *chosen = settled
                built = built and not (ours and ours[0] not in referred)
                if not built:
                    sites.append({"verdict": verdict, "file": rel, "line": u.line, "name": u.name, "text": u.text})
                if not ours:
                    continue
            elif u.kind != "reference":
                if language.apart:
                    ours = [t for t in ours if (t in functions) == (u.kind == "call")]
                elif language.nested and u.kind == "call":
                    ours = [t for t in ours if t in functions]
                if u.kind == "send":
                    ours = [t for t in ours if t not in local_ids]
                ours = [t for t in ours if t not in local_ids or file_of[t] == rel]  # T-0152: a local, from its file
                ours = named or ours
                # T-0148: a bare call prefers its caller's class (a method's, a gtest test's suite, a class's own body),
                # then its caller's file's functions and the methods of its class or of a class enclosing it, each when
                # it leaves one. It runs before T-0081's tie below, so it may move a call T-0081 linked to a declaration.
                if u.kind == "call":
                    caller_cls = caller_class(u.owner)
                    ours = [t for t in ours if caller_cls and member_of.get(t) == caller_cls] or ours
                    ours = [t for t in ours if file_of[t] == rel and (t not in class_of or caller_cls and (
                        caller_cls == class_of[t] or caller_cls.startswith(class_of[t] + ".")))] or ours
                # T-0081: a declaration settles a tie only: several definitions that all override it, or none
                concrete = [t for t in ours if t not in declarations]
                shared = [t for t in ours if t in declarations and all(t in overrides[c] for c in concrete)]
                ours = concrete if len(concrete) == 1 else shared if len(shared) == 1 else ours
                verdict = "external" if not ours else \
                    "common" if not named and u.kind == "send" and u.name in language.common \
                    else "ours?" if len(ours) == 1 else "ambiguous"
                sites.append({"verdict": verdict, "file": rel, "line": u.line, "name": u.name, "text": u.text})
                if verdict != "ours?":
                    continue
            target = ours[0] if len(ours) == 1 else None
            # T-0157: an overloaded group's one declaration of the call's arguments' count, when each one's is known;
            # else the group, and a call from an overload to another of its group is no recursion
            if target in groups and not (settled and chosen) and u.arity is not None and all(
                    a is not None for _, a in groups[target]):
                fits = [o for o, a in groups[target] if a == u.arity]
                target = fits[0] if len(fits) == 1 else target
            if target and target != owner:
                link(owner, target, "references" if built else "calls", rel, u.line,
                     sure=settled is not None and verdict == "ours")
    return {"nodes": nodes, "links": links, "sites": sites, "generated": marked, "skipped": skipped}

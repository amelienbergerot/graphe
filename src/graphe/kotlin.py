"""The Kotlin reader (T-0141, ADR 0003's dedicated reader on ktor's proof): the JVM family's nodes as the generic reader
makes them (`generic.JVM`, Java and Kotlin one entry, T-0042), a Java file's calls by the Java reader, and, before the
name decides, a Kotlin file's calls and references settled by Kotlin's own rules (`resolve`), each value typed:

- a bare call `f()`: a local function or value; then, the innermost first, each implicit receiver (a class, an extension's
  receiver, a lambda's by its parameter's type, `Route.() -> Unit`), its member before an extension on it; then the
  file's explicit imports, its package, its star imports, Kotlin's default ones. A name the file imports from outside the
  host is `external`, never a namesake. Past a receiver whose members are unread (a library's class, or its heir), what
  is found farther is by name (`ours?`), but a class's constructor;
- `x.f()` by the type of `x`: declared, or inferred from its value (a call's result, generics bound by the arguments, a
  property, an `is` or `!= null` test, `when`, `as`, a lambda's parameter): its member, up its supertypes, else the
  extension on that type the file sees; none: `external`;
- `C(..)`: a class's constructor (a `references` link), a function so named or a companion's `invoke` (`calls`), by the
  arguments; a `typealias` is its class;
- overloads by the arguments' types, the most specific of all a type's methods, inherited ones too, then the one with
  fewer defaults used;
- an `expect` and its `actual`s by the source set (`jvm/src`, `src/jvmMain`): a file sees the declarations of all its own
  platforms, its platform's `actual` before the `expect`.

What is known for sure is `ours` (an EXTRACTED link). A value of unknown type is left to the name among what the file may
see: one definition is `ours?` (INFERRED), several `ambiguous`. The host's files are read as written into tuples (`File`),
over processes past the generic reader's threshold (ADR 0005); then every body is run once (`Resolver`). What the reader
knows of the libraries is a short text of Kotlin, `kotlin_library.py`.

shortcut: a file the grammar does not parse (T-0142) gives no node, so no link to it; its first class is still read, for
what extends it; to read the rest when the grammar does.
shortcut: operators (`a + b`, `a[i]`, `for`, `by`) and property reads give no link, as in the generic reader; they are
typed only; to capture them if a host's `operator fun` misses its callers.
shortcut: a Java method's parameters are unread, so any arguments fit; to read them if a host's Kotlin calls to Java
overloads suffer.
shortcut: whether a type is nullable is not kept: on an `A?`, a member `f` of `A` is taken before an extension
`A?.f()`, which is Kotlin's; to keep it if a host declares both.
shortcut: a local that holds a value found past a lambda's unread receiver (`val h = headers`) is typed as if for sure;
to carry the doubt in the type if a host's wrong links come from it.
shortcut: a platform is known by its source set's name (jvm, js and wasm, native), not by the Gradle files, and a module's
dependencies are unread: of two modules' namesakes, the nearest folder's; to read the build if a host's do.
"""
from __future__ import annotations

import functools
import os
import re
import sys
from concurrent.futures import ProcessPoolExecutor
from typing import NamedTuple

import tree_sitter

from graphe import generic, java
from graphe.kotlin_library import LIBRARY

GRAMMAR = generic.KOTLIN.grammars[".kt"][0]
PARSER = tree_sitter.Parser(GRAMMAR)
# Libraries' interfaces that hide nothing from a bare call: their one member is the heir's to define.
SPARE = {"Cloneable", "java.io.Closeable", "java.io.Flushable", "java.io.Serializable", "okio.Closeable"}
CLASS_PATH = re.compile(rf"(?:\w+\.)*[A-Z]\w*\.\w+|[\w.]{{{generic.TEXT}}}")  # a Java send's text: `p.FooKt.f`, a path cut
TYPED = {"user_type", "nullable_type", "function_type", "parenthesized_type", "non_nullable_type"}


class Function(NamedTuple):
    name: str
    kind: str | None  # its node's, `function`, `method`, `abstract`; None: it has no node (a local one, an `external`)
    node: str  # its node's name, `C.f`, `Receiver.f`, `f`
    modifiers: frozenset
    generics: tuple  # its type parameters: (name, bound)
    receiver: tuple | None  # an extension's
    parameters: tuple  # (name, type, has a default, `vararg`, its default's expression)
    result: tuple | None  # the type as written
    body: tuple | None
    expression: bool  # `fun f() = body`


class Property(NamedTuple):
    name: str
    modifiers: frozenset
    generics: tuple
    receiver: tuple | None
    type: tuple | None
    value: tuple | None
    delegate: tuple | None
    accessors: tuple  # each (getter or setter, its body, whether an expression, the setter's parameter)


class Type(NamedTuple):
    """A class, an interface, an object, an anonymous object or a companion."""
    name: str
    whole: str  # `Outer.Inner`, as the generic reader names it; a companion's its class's
    kind: str  # class, interface, object, enum, companion, anonymous (`object : T`), bare (`object { }`), entry
    modifiers: frozenset
    generics: tuple
    supertypes: tuple  # (type, its constructor's arguments or None, `by`'s expression, its site)
    constructors: tuple  # each one's parameters; none written, one without
    functions: tuple
    properties: tuple
    initial: tuple  # (parameters, body) of its `init` blocks, without parameters, and its secondary constructors
    nested: tuple
    companion: tuple | None
    entries: tuple  # an enum's: (name, arguments, its body's `Type` or None)


class File(NamedTuple):
    """What a Kotlin file tells, its bodies as expressions (tuples, the kind first), its types as written: ("type",
    `a.b.C`, arguments) or ("function", receiver, parameters, result), None when unread."""
    package: str
    imports: dict[str, list[str]]  # a name -> the paths it imports
    stars: list[str]
    aliases: dict[str, tuple]  # a `typealias`'s name -> (its type parameters, its type)
    classes: tuple
    functions: tuple
    properties: tuple


def _text(node) -> str:
    return node.text.decode("utf-8", "replace")


def _operand(n):
    """What `x.f()`, `f()` and `x[i]` are of, in `!x.f()`: the grammar reads `(!x).f()`. The sign is dropped, the type
    is the same."""
    return n.named_children[0] if n.type == "unary_expression" and not n.children[0].is_named else n


class _Pieces(NamedTuple):
    """Nodes side by side, read as one's children."""
    type: str
    children: list

    @property
    def named_children(self) -> list:
        return [c for c in self.children if c.is_named]


class _Reader:
    """One file's tree read into a `File`."""

    def __init__(self, source: bytes) -> None:
        self.source = source
        self.enclosing: list[str] = []  # the open classes' whole names

    def file(self, root) -> File:
        package, imports, stars, aliases, members = "", {}, [], {}, []
        lost = [root.children] if root.type == "ERROR" else []
        for n in root.named_children:
            if n.type == "package_header":
                package = re.sub(r"[\s`]+", "", _text(n.named_children[-1]))
            elif n.type == "import":
                path = next((re.sub(r"[\s`]+", "", _text(c)) for c in n.named_children
                             if c.type == "qualified_identifier"), None)
                if path is None:
                    continue
                if n.children[-1].type == "*":
                    stars.append(path)
                else:
                    last = n.named_children[-1]
                    alias = _text(last) if last.type == "identifier" else path.rsplit(".", 1)[-1]
                    imports.setdefault(alias.strip("`"), []).append(path)
            elif n.type == "type_alias":
                name = n.child_by_field_name("type")
                target = next((c for c in reversed(n.named_children) if c.type in TYPED), None)
                if name is not None and target is not None:
                    aliases[_text(name)] = (self.generics(n), self.type(target))
            elif n.type == "ERROR":
                lost.append(n.children)
            elif root.type != "ERROR":
                members.append(n)
        classes, functions, properties = self.members(members, "file")[:3]
        return File(package, imports, stars, aliases, classes + tuple(c for nodes in lost if (c := self.broken(nodes))),
                    functions, properties)

    def broken(self, nodes: list) -> Type | None:
        """The first class of an error, whose pieces are side by side: it holds what follows its name (ktor's
        `HttpServerCommonTestSuite`, moshi's `JsonReader`). Its file has no node, but what extends it, or is one,
        is known."""
        at = next((i for i, c in enumerate(nodes) if c.type in ("class", "interface", "object")), len(nodes))
        if at + 1 >= len(nodes) or nodes[at + 1].type != "identifier":
            return None
        name = _text(nodes[at + 1])
        declaration = _Pieces("class_declaration", nodes[max(at - 1, 0):at] + nodes[at + 1:])
        self.enclosing.append(name)
        primary = next((c for c in declaration.named_children if c.type == "primary_constructor"), None)
        parameters, fields = self.constructor(primary) if primary is not None else (None, ())
        whole = self.type_of_body(name, name, "interface" if nodes[at].type == "interface" else "class", [
            c for c in declaration.named_children if c.type in (
                "function_declaration", "property_declaration", "companion_object", "class_declaration",
                "object_declaration", "secondary_constructor")],
            self.modifiers(declaration), self.generics(declaration), self.supertypes(declaration), parameters, fields)
        self.enclosing.pop()
        return whole

    # The declarations

    def members(self, nodes, owner: str) -> tuple:
        """The classes, functions, properties, `init`s and secondary constructors' parameters among a body's nodes."""
        classes, functions, properties, initial, constructors, companion, entries = [], [], [], [], [], None, []
        for n in nodes:
            t = n.type
            if t in ("class_declaration", "object_declaration"):
                classes.append(self.declared(n))
            elif t == "companion_object" and self.enclosing:  # else a piece of a file that does not parse
                companion = self.companion(n)
            elif t == "function_declaration":
                functions.append(self.function(n, owner))
            elif t == "property_declaration":
                properties += self.property(n)
            elif t == "anonymous_initializer":
                initial += [((), self.expression(c)) for c in n.named_children]
            elif t == "secondary_constructor":
                parameters = self.parameters(n)
                constructors.append(parameters)
                body = [c for c in n.named_children if c.type not in ("modifiers", "function_value_parameters")]
                initial.append((parameters, ("block", self.statements(body))))
            elif t == "enum_entry" and self.enclosing:
                name = next((_text(c) for c in n.named_children if c.type == "identifier"), None)
                body = next((c for c in n.named_children if c.type == "class_body"), None)
                arguments = next((c for c in n.named_children if c.type == "value_arguments"), None)
                entries.append((name, self.arguments(arguments), body and self.type_of_body(
                    name, self.enclosing[-1], "entry", body.named_children)))
            elif t not in ("line_comment", "block_comment", "multiline_comment", "import", "package_header"):
                initial.append(((), self.expression(n)))  # a piece of an unread declaration
        return tuple(classes), tuple(functions), tuple(properties), tuple(initial), tuple(constructors), companion, \
            tuple(entries)

    def type_of_body(self, name, whole, kind, nodes, modifiers=frozenset(), generics=(), supertypes=(), primary=None,
                     fields=()) -> Type:
        classes, functions, properties, initial, constructors, companion, entries = self.members(nodes, kind)
        if primary is not None or not constructors:
            constructors = (primary or (), *constructors)
        return Type(name, whole, kind, modifiers, generics, supertypes, constructors, functions,
                    (*fields, *properties), initial, classes, companion, entries)

    def declared(self, n) -> Type:
        named = n.child_by_field_name("name")
        name = _text(named).strip("`") if named is not None else "_"
        whole = f"{self.enclosing[-1]}.{_text(named) if named is not None else name}" if self.enclosing else \
            _text(named) if named is not None else name
        modifiers = self.modifiers(n)
        tokens = {c.type for c in n.children if not c.is_named}
        kind = "object" if n.type == "object_declaration" else "interface" if "interface" in tokens else \
            "enum" if "enum" in modifiers else "class"
        if "fun" in tokens:
            modifiers |= {"fun"}
        self.enclosing.append(whole)
        try:
            body = next((c for c in n.named_children if c.type in ("class_body", "enum_class_body")), None)
            primary = next((c for c in n.named_children if c.type == "primary_constructor"), None)
            parameters, fields = self.constructor(primary) if primary is not None else (None, ())
            if n.next_sibling is not None and n.next_sibling.type == "ERROR" and body is None:
                modifiers |= {"unread"}  # `actual constructor(` on its own line: the grammar loses what follows
            return self.type_of_body(name, whole, kind, body.named_children if body is not None else (), modifiers,
                                     self.generics(n), self.supertypes(n), parameters, fields)
        finally:
            self.enclosing.pop()

    def companion(self, n) -> Type:
        name = n.child_by_field_name("name")
        body = next((c for c in n.named_children if c.type == "class_body"), None)
        return self.type_of_body(_text(name) if name is not None else "Companion", self.enclosing[-1], "companion",
                                 body.named_children if body is not None else (), supertypes=self.supertypes(n))

    def anonymous(self, n) -> Type:
        """`object : T { .. }`, a class named by its first supertype in its enclosing class (T-0103)."""
        supertypes = self.supertypes(n)
        body = next((c for c in n.named_children if c.type == "class_body"), None)
        first = supertypes[0][0] if supertypes else None
        named = first is not None and first[0] == "type" and body is not None
        name = first[1].rsplit(".", 1)[-1] if named else ""
        if named:
            self.enclosing.append(f"{self.enclosing[-1]}.{name}" if self.enclosing else name)
        try:
            return self.type_of_body(name, self.enclosing[-1] if named else "", "anonymous" if named else "bare",
                                     body.named_children if body is not None else (), supertypes=supertypes)
        finally:
            if named:
                self.enclosing.pop()

    def constructor(self, n) -> tuple[tuple, tuple]:
        """A primary constructor's parameters, and its `val`s and `var`s as properties."""
        parameters, fields = [], []
        found = next((c for c in n.named_children if c.type == "class_parameters"), None)
        for c in found.children if found is not None else ():
            if c.type == "class_parameter":
                name = next((_text(x).strip("`") for x in c.named_children if x.type == "identifier"), "_")
                written = self.written(c)
                at = next((i for i, x in enumerate(c.children) if x.type == "="), None)
                default = self.expression(c.children[at + 1]) if at is not None and at + 1 < len(c.children) else None
                modifiers = self.modifiers(c)
                parameters.append((name, written, at is not None, "vararg" in modifiers, default))
                if any(x.type in ("val", "var") for x in c.children):
                    fields.append(Property(name, modifiers, (), None, written, None, None, ()))
        return tuple(parameters), tuple(fields)

    def supertypes(self, n) -> tuple:
        found = next((c for c in n.named_children if c.type == "delegation_specifiers"), None)
        supertypes = []
        for c in found.named_children if found is not None else ():
            if c.type != "delegation_specifier" or not c.named_children:
                continue
            inner, arguments, delegate = c.named_children[-1], None, None
            if inner.type == "constructor_invocation":
                arguments = self.arguments(next((x for x in inner.named_children if x.type == "value_arguments"), None))
                inner = inner.named_children[0]
            elif inner.type == "explicit_delegation":
                delegate = self.expression(inner.named_children[-1])
                inner = inner.named_children[0]
            names = [x for x in inner.named_children if x.type == "identifier"] if inner.type == "user_type" else []
            supertypes.append((self.type(inner), arguments, delegate, self.site(c, names[-1]) if names else None))
        return tuple(supertypes)

    def modifiers(self, n) -> frozenset:
        found = next((c for c in n.named_children if c.type in ("modifiers", "parameter_modifiers")), None)
        return frozenset(_text(c) for c in found.named_children if "annotation" not in c.type) if found is not None \
            else frozenset()

    def generics(self, n) -> tuple:
        found = next((c for c in n.named_children if c.type == "type_parameters"), None)
        bounds = {}
        for c in found.named_children if found is not None else ():
            if c.type == "type_parameter":
                name = next((_text(x) for x in c.named_children if x.type == "identifier"), None)
                bounds[name] = self.written(c)
        where = next((c for c in n.named_children if c.type == "type_constraints"), None)
        for c in where.named_children if bounds and where is not None else ():
            name = next((_text(x) for x in c.named_children if x.type == "identifier"), None)
            if name in bounds and bounds[name] is None:
                bounds[name] = self.written(c)
        return tuple(bounds.items())

    def written(self, n) -> tuple | None:
        return self.type(next((c for c in n.named_children if c.type in TYPED), None))

    def type(self, n) -> tuple | None:
        if n is None:
            return None
        if n.type == "user_type":
            names, arguments = [], ()
            for c in n.named_children:
                if c.type == "identifier":
                    names.append(_text(c).strip("`"))
                elif c.type == "type_arguments":
                    arguments = tuple(self.written(p) for p in c.named_children)
            return ("type", ".".join(names), arguments) if names else None
        if n.type == "function_type":
            receiver, parameters, result, before = None, (), None, True
            for c in n.named_children:
                if c.type == "function_type_parameters":
                    before = False
                    parameters = tuple(self.written(p) if p.type == "parameter" else self.type(p)
                                       for p in c.named_children if p.type == "parameter" or p.type in TYPED)
                elif c.type in TYPED:
                    if before:
                        receiver = self.type(c)
                    else:
                        result = self.type(c)
            return "function", receiver, parameters, result
        return self.written(n) if n.type in TYPED else None

    def parameters(self, n) -> tuple:
        found = next((c for c in n.named_children if c.type == "function_value_parameters"), None)
        parameters, variadic = [], False
        children = found.children if found is not None else []
        for i, c in enumerate(children):
            if c.type == "parameter_modifiers":
                variadic = "vararg" in _text(c)
            elif c.type == "parameter":
                name = next((_text(x).strip("`") for x in c.named_children if x.type == "identifier"), "_")
                default = i + 2 < len(children) and children[i + 1].type == "="
                parameters.append((name, self.written(c), default, variadic,
                                   self.expression(children[i + 2]) if default else None))
                variadic = False
        return tuple(parameters)

    def function(self, n, owner: str) -> Function:
        named = n.child_by_field_name("name")
        raw = _text(named) if named is not None else "_"
        modifiers = self.modifiers(n)
        receiver = result = body = last = None
        dotted = seen = False
        expression = False
        for c in n.children:
            if c.type in TYPED and not seen:
                receiver, last = self.type(c), c
            elif c.type == ".":
                dotted = True
            elif named is not None and c.start_byte == named.start_byte:
                seen = True
            elif c.type in TYPED:
                result = self.type(c)
            elif c.type == "function_body":
                expression = c.children[0].type == "="
                body = self.expression(c.named_children[-1]) if c.named_children else None
        receiver = receiver if dotted else None
        while last is not None and last.type in ("nullable_type", "parenthesized_type"):
            last = next((c for c in last.named_children if c.type in TYPED), None)
        kind, node = None, raw
        written = any(c.type == "function_body" for c in n.children)
        if dotted:  # a method of its receiver's last name, wherever it is written, in a body too
            if last is not None and last.type == "user_type" and (written or "external" not in modifiers):
                kind = "method" if written or owner == "file" else "abstract"
                node = f"{[_text(c) for c in last.named_children if c.type == 'identifier'][-1]}.{raw}"
        elif owner == "file":
            kind = "function"
        elif owner not in ("local", "entry", "bare"):
            kind, node = "method" if written else "abstract", f"{self.enclosing[-1]}.{raw}"
        if not written and "external" in modifiers:
            kind = None
        return Function(raw.strip("`"), kind, node, modifiers, self.generics(n), receiver, self.parameters(n), result,
                        body, expression)

    def property(self, n) -> list[Property]:
        receiver = value = delegate = variable = None
        accessors, dotted, assigned = [], False, False
        for c in n.children:
            if c.type in TYPED:
                receiver = self.type(c)
            elif c.type == ".":
                dotted = True
            elif c.type in ("variable_declaration", "multi_variable_declaration"):
                variable = c
            elif c.type == "=":
                assigned = True
            elif c.type == "property_delegate":
                delegate = self.expression(c.named_children[-1]) if c.named_children else None
            elif c.type in ("getter", "setter"):
                body = next((b for b in c.named_children if b.type == "function_body"), None)
                if body is not None and body.named_children:
                    parameter = next((_text(x) for x in c.named_children if x.type in ("identifier", "parameter")), None)
                    accessors.append((c.type, self.expression(body.named_children[-1]), body.children[0].type == "=",
                                      parameter))
            elif assigned and c.is_named and value is None and "comment" not in c.type:
                value = self.expression(c)
        if variable is None or variable.type != "variable_declaration":
            return [Property("_", frozenset(), (), None, None, value, None, ())] if value is not None else []
        name, written = self.variable(variable)
        accessors.sort()  # the getter first
        return [Property(name, self.modifiers(n), self.generics(n), receiver if dotted else None, written, value, delegate,
                         tuple(accessors))]

    def variable(self, n) -> tuple:
        """A declared name and its type; a destructuring's, a tuple of them after None."""
        if n.type == "multi_variable_declaration":
            return None, tuple(self.variable(c) for c in n.named_children if c.type == "variable_declaration")
        return next((_text(c).strip("`") for c in n.named_children if c.type == "identifier"), "_"), self.written(n)

    # The expressions

    def site(self, node, name) -> tuple:
        """A call's or a supertype's key, as its `generic.Use` tells it: its line, its name, its text."""
        text = re.sub(r"\s+", "", self.source[node.start_byte:name.end_byte].decode("utf-8", "replace"))
        return name.start_point[0] + 1, _text(name), text

    def expression(self, n) -> tuple | None:
        read = getattr(self, f"x_{n.type}", None)
        if read is not None:
            return read(n)
        children = tuple(e for c in n.named_children if c.type not in TYPED if (e := self.expression(c)) is not None)
        return ("each", children) if children else None  # an expression of no type we read: what it holds

    def rest(self, n) -> tuple | None:
        """The one expression a node wraps."""
        found = [c for c in n.named_children if "comment" not in c.type and c.type not in ("label", "annotation")]
        return self.expression(found[-1]) if found else None

    x_parenthesized_expression = x_annotated_expression = rest

    def x_labeled_expression(self, n) -> tuple | None:
        return self.rest(n) if not _text(n).startswith(("break", "continue")) else ("jump", None)

    def x_identifier(self, n) -> tuple:
        name = _text(n).strip("`")
        if name in ("true", "false"):
            return "literal", "Boolean"
        return ("jump", None) if name in ("break", "continue") else ("null",) if name == "null" else ("name", name)

    def x_number_literal(self, n) -> tuple:
        text = _text(n).lower()
        return "literal", "U" * ("u" in text) + ("Long" if text.endswith("l") else "Int")

    def x_float_literal(self, n) -> tuple:
        return "literal", "Float" if _text(n).lower().endswith("f") else "Double"

    x_real_literal = x_float_literal

    def x_character_literal(self, n) -> tuple:
        return "literal", "Char"

    def x_string_literal(self, n) -> tuple:
        held = tuple(e for c in n.named_children if c.type == "interpolation" if (e := self.rest(c)) is not None)
        return "literal", "String", held

    x_multiline_string_literal = x_string_literal

    def x_this_expression(self, n) -> tuple:
        label = next((_text(c) for c in n.named_children if c.type == "identifier"), None)
        return "this", label

    def x_super_expression(self, n) -> tuple:
        return "super", self.written(n)

    def x_navigation_expression(self, n) -> tuple | None:
        on, name = n.children[0], n.children[-1]
        if any(c.type == "::" for c in n.children):
            return "reference", self.expression(on), _text(name)
        if name.type != "identifier":
            return "each", tuple(e for c in n.named_children if (e := self.expression(c)) is not None)
        return "get", self.expression(_operand(on)), _text(name).strip("`")

    def x_callable_reference(self, n) -> tuple:
        return "reference", None, _text(n.named_children[-1]) if n.named_children else ""

    def x_call_expression(self, n) -> tuple | None:
        callee, *rest = [c for c in n.named_children if "comment" not in c.type]
        callee = _operand(callee)
        if callee.type == "call_expression" and [r.type for r in rest] == ["annotated_lambda"] and not any(
                c.type == "annotated_lambda" for c in callee.named_children):
            inner = self.x_call_expression(callee)  # `f(x) { .. }`: its lambda is the inner call's last argument
            return (*inner[:3], (*inner[3], ("{}", self.labelled(self.expression(rest[0]), inner[4] and inner[4][1]),
                                              False)), inner[4]) if inner[0] == "call" else inner
        arguments, generics = (), ()
        for r in rest:
            if r.type == "value_arguments":
                arguments += self.arguments(r)
            elif r.type == "annotated_lambda":
                arguments += (("{}", self.expression(r), False),)
            elif r.type == "type_arguments":
                generics = tuple(self.written(p) for p in r.named_children)
        name = callee if callee.type == "identifier" else callee.children[-1] \
            if callee.type == "navigation_expression" and callee.children[-1].type == "identifier" else None
        if name is None:
            return "call", self.expression(callee), generics, arguments, None
        return "call", self.expression(callee), generics, tuple(
            (as_, self.labelled(e, _text(name)), spread) for as_, e, spread in arguments), self.site(n, name)

    @staticmethod
    def labelled(e: tuple | None, name: str | None) -> tuple | None:
        """A lambda given to `f` bears its name, `this@f`, but one with its own label."""
        return (*e[:3], e[3] or name) if e is not None and e[0] == "lambda" else e

    def arguments(self, n) -> tuple:
        """A call's arguments: (its name, `{}` for a trailing lambda, or None; its expression; whether spread)."""
        given = []
        for a in n.named_children if n is not None else ():
            if a.type != "value_argument" or not a.named_children:
                continue
            named = len(a.children) > 2 and any(c.type == "=" for c in a.children[1:2])
            value = a.named_children[-1]
            spread = value.type == "spread_expression" or any(c.type == "*" for c in a.children)
            given.append((_text(a.named_children[0]).strip("`") if named else None,
                          self.rest(value) if value.type == "spread_expression" else self.expression(value), spread))
        return tuple(given)

    def x_annotated_lambda(self, n) -> tuple | None:
        found = next((c for c in n.named_children if c.type == "lambda_literal"), None)
        label = next((_text(c).rstrip("@") for c in n.named_children if c.type == "label"), None)
        return (*self.x_lambda_literal(found)[:3], label) if found is not None else None

    def x_lambda_literal(self, n) -> tuple:
        parameters, body = None, []
        for c in n.named_children:
            if c.type == "lambda_parameters":
                parameters = tuple(self.variable(p) for p in c.named_children
                                   if p.type in ("variable_declaration", "multi_variable_declaration"))
            elif "comment" not in c.type:
                body.append(c)
        if parameters is None and any(c.type == "->" for c in n.children):
            parameters = ()
        return "lambda", parameters, self.statements(body), None

    def x_anonymous_function(self, n) -> tuple:
        return "function", self.function(n, "local")

    def x_function_declaration(self, n) -> tuple:
        return "local", self.function(n, "local")

    def x_class_declaration(self, n) -> tuple:
        return "class", self.declared(n)

    x_object_declaration = x_class_declaration

    def x_object_literal(self, n) -> tuple:
        return "object", self.anonymous(n)

    def x_index_expression(self, n) -> tuple:
        on, *indexes = n.named_children
        return "index", self.expression(_operand(on)), tuple(self.expression(i) for i in indexes)

    def x_as_expression(self, n) -> tuple:
        safe = any(c.type == "as?" for c in n.children)
        return "as", self.expression(n.children[0]), self.type(n.named_children[-1]), safe

    def x_is_expression(self, n) -> tuple:
        negated = any(c.type == "!is" for c in n.children)
        return "is", self.expression(n.children[0]), self.type(n.named_children[-1]), negated

    def x_binary_expression(self, n) -> tuple:
        operator = _text(n.child_by_field_name("operator"))
        left, right = n.child_by_field_name("left"), n.child_by_field_name("right")
        if operator == ">" and left.type == "binary_expression":  # `f<T>(x)`, for the grammar `(f < T) > (x)`
            called, less, given = left.child_by_field_name("left"), left.child_by_field_name("operator"), \
                left.child_by_field_name("right")
            if _text(less) == "<" and right.type in ("parenthesized_expression", "lambda_literal") and \
                    {given.type, called.type} <= {"identifier", "navigation_expression"}:
                value = ("{}", self.expression(right), False) if right.type == "lambda_literal" else \
                    (None, self.expression(right), False)
                return "call", self.expression(called), (("type", _text(given), ()),), (value,), None
        if operator == "+":  # a long concatenation is a list, not a depth
            operands = [right]
            while left.type == "binary_expression" and _text(left.child_by_field_name("operator")) == "+":
                operands.append(left.child_by_field_name("right"))
                left = left.child_by_field_name("left")
            return "sum", tuple(self.expression(o) for o in (left, *reversed(operands)))
        return "binary", operator, self.expression(left), self.expression(right)

    def x_unary_expression(self, n) -> tuple:
        operator = n.child_by_field_name("operator")
        return "unary", _text(operator) if operator is not None else "", self.expression(n.child_by_field_name("argument"))

    def x_infix_expression(self, n) -> tuple | None:
        parts = [c for c in n.named_children if "comment" not in c.type]
        if len(parts) != 3:
            return "each", tuple(self.expression(c) for c in parts)
        return "call", ("get", self.expression(parts[0]), _text(parts[1])), (), ((None, self.expression(parts[2]), False),), \
            None

    def x_range_expression(self, n) -> tuple:
        return "range", tuple(self.expression(c) for c in n.named_children)

    def x_in_expression(self, n) -> tuple:
        return "binary", "in", self.expression(n.named_children[0]), self.expression(n.named_children[-1])

    def x_if_expression(self, n) -> tuple:
        condition = n.child_by_field_name("condition")
        branches, current = {")": None, "else": None}, None
        for c in n.children:
            if c.type == ")" and current is None:
                current = ")"
            elif c.type == "else":
                current = "else"
            elif c.is_named and current is not None and "comment" not in c.type:
                branches[current] = self.expression(c)
        return "if", self.expression(condition) if condition is not None else None, branches[")"], branches["else"]

    def x_while_statement(self, n) -> tuple:
        return self.x_if_expression(n)  # its calls and its casts are those of an `if` without `else`

    def x_when_expression(self, n) -> tuple:
        subject, named, entries = None, None, []
        for c in n.named_children:
            if c.type == "when_subject":
                declared = next((v for v in c.named_children if v.type == "variable_declaration"), None)
                named = self.variable(declared) if declared is not None else None
                subject = self.expression(c.named_children[-1]) if c.named_children else None
            elif c.type == "when_entry":
                conditions = tuple(self.condition(x) for x in c.children_by_field_name("condition"))
                body = [x for x in c.named_children if "comment" not in x.type]
                entries.append((conditions, self.expression(body[-1]) if body else None))
        return "when", named, subject, tuple(entries)

    def condition(self, n) -> tuple | None:
        if n.type == "type_test":
            return "test", self.type(n.named_children[-1]) if n.named_children else None, \
                any(c.type == "!is" for c in n.children)
        return self.expression(n)

    def x_try_expression(self, n) -> tuple:
        body, catches, last = None, [], None
        for c in n.named_children:
            if c.type == "block":
                body = self.expression(c)
            elif c.type == "catch_block":
                name = next((_text(x) for x in c.named_children if x.type == "identifier"), "_")
                block = next((x for x in c.named_children if x.type == "block"), None)
                catches.append((name, self.written(c), self.expression(block) if block is not None else None))
            elif c.type == "finally_block":
                last = self.rest(c)
        return "try", body, tuple(catches), last

    def statements(self, nodes) -> tuple:
        return tuple(e for c in nodes if (e := self.expression(c)) is not None)

    def x_block(self, n) -> tuple:
        return "block", self.statements(c for c in n.named_children if "comment" not in c.type)

    def x_property_declaration(self, n) -> tuple | None:
        several = next((c for c in n.named_children if c.type == "multi_variable_declaration"), None)
        if several is not None:
            return "several", self.variable(several)[1], self.rest(n)
        found = self.property(n)
        return ("value", found[0]) if found else None

    def x_assignment(self, n) -> tuple:
        return "assign", self.expression(n.child_by_field_name("left")), self.expression(n.child_by_field_name("right"))

    def x_for_statement(self, n) -> tuple:
        named = [c for c in n.named_children if "comment" not in c.type]
        variable = next((c for c in named if c.type in ("variable_declaration", "multi_variable_declaration")), None)
        others = [c for c in named if c != variable and c.type not in ("label", "annotation")]
        return "for", self.variable(variable) if variable is not None else None, \
            self.expression(others[0]) if others else None, self.expression(others[1]) if len(others) > 1 else None

    def x_return_expression(self, n) -> tuple:
        label = next((c for c in n.named_children if c.type == "label"), None)
        found = [c for c in n.named_children if c.type != "label" and "comment" not in c.type]
        if not label and _text(n).startswith("return@") and found:  # its label an identifier
            found = found[1:]
        return "jump", self.expression(found[-1]) if found else None

    def x_throw_expression(self, n) -> tuple:
        return "jump", self.rest(n)


def _nothing(n) -> None:
    return None


for _ignored in ("line_comment", "block_comment", "multiline_comment", "label", "annotation", "modifiers"):
    setattr(_Reader, f"x_{_ignored}", staticmethod(_nothing))


def _read(source: bytes) -> File:
    source, root = generic.parsed(PARSER, generic.KOTLIN.erased.sub(lambda m: b" " * len(m[0]), source))
    return _Reader(source).file(root)


DEEP = 20_000  # the recursion limit: a body's expressions are read, then run, one in another


def _read_file(root, rel: str) -> File:
    sys.setrecursionlimit(max(sys.getrecursionlimit(), DEEP))  # a worker process has its own
    return _read((root / rel).read_bytes())


# The resolution. A type is ("class", a `Class`, arguments), ("static", a `Class`) a class's name, ("outside", its name)
# one of no declaration we read, ("package", path), ("variable", name, its owner), ("function", receiver, parameters,
# result), ("both", a, b) a value tested to be another type too, ("local", a `Callable`), or None (unknown).
DEFAULTS = ("kotlin", "kotlin.collections", "kotlin.text", "kotlin.sequences", "kotlin.io", "kotlin.ranges",
            "kotlin.comparisons", "kotlin.annotation", "kotlin.jvm", "java.lang")
AWAY = ("outside", "")
NUMBERS = {"Int", "Long", "Short", "Byte", "Double", "Float", "Number"}
UNSIGNED = {"UInt", "ULong", "UShort", "UByte"}
# Classes nothing extends, and what the library's text leaves out of theirs: any other library type refuses them.
FINAL = re.compile(r"kotlin\.(?:String|Boolean|Char|U?(?:Int|Long|Short|Byte)|Double|Float|\w*Array)")
LEFT_OUT = {"Any", "Object", "Serializable", "Cloneable", "Comparable", "CharSequence", "Number", "Constable"}
UNREAD = ("unread",)  # a function type's receiver whose type is unknown: there is one
# A multiplatform source set's name, `src/jvmMain` or `jvm/src`, and the platforms its words name. In Gradle's layout for
# one platform, `web/src/main`, the folder is a module's name, no platform's.
SOURCE_SETS = re.compile(r"(?:^|/)src/(\w+?)(?:Main|Test)/"), re.compile(r"(?:^|/)(\w+)/(?:src|test)/")
ONE_PLATFORM = re.compile(r"(?:^|/)src/(?:main|test)/")
WORDS = re.compile(r"[A-Z]?[a-z]+")
FAMILIES = {"jvm": {"jvm", "android"}, "js": {"js", "wasm", "web"}, "native": {
    "native", "posix", "unix", "nix", "linux", "macos", "ios", "darwin", "apple", "mingw", "windows", "tvos", "watchos"}}
EVERY = frozenset(FAMILIES)
MAYBE = None  # a parameter whose type, or its argument's, is unknown: neither yes nor no


class Source:
    """A file. A declaration is seen from a source set when each platform of that set is one of its own: a common one
    from everywhere, `jvm`'s from `jvm` only."""
    __slots__ = ("rel", "file", "library", "env", "platform", "folders", "declares", "sees")

    def __init__(self, rel: str, file: File, library: bool = False) -> None:
        self.rel, self.file, self.library = rel, file, library
        self.env = Env(None, "file", self)
        named, folder = (r.search(rel) for r in SOURCE_SETS)
        name = named[1] if named else folder[1] if folder and not ONE_PLATFORM.search(rel) else ""
        self.platform = name.lower()
        words = {f for f, names in FAMILIES.items() if names & {w.lower() for w in WORDS.findall(name)}}
        self.declares = EVERY - words if self.platform in ("nonjvm", "nonjs", "nonweb", "nonnative") else \
            EVERY if self.platform.startswith("non") else frozenset(words) or EVERY
        self.sees = self.declares if words or named or self.platform == "common" else frozenset({"jvm"})
        self.folders = rel.split("/")[:-1]


class Env:
    """A scope, inside `parent`: `file` (a `Source`), `class` (a class's own type, its members bare), `static` (a class
    whose instance is not at hand), `this` (a receiver), `variables` and `narrow` (names -> types), `generics` (type
    parameters), `unknown` (a lambda of a function not settled: it may have a receiver), `outside` (of a library's)."""
    __slots__ = ("parent", "kind", "data", "label", "types")

    def __init__(self, parent: Env | None, kind: str, data=None, label: str | None = None) -> None:
        self.parent, self.kind, self.data, self.label, self.types = parent, kind, data, label, {}

    def up(self):
        env = self
        while env is not None:
            yield env
            env = env.parent


def _generic(env: Env | None, names, owner) -> Env | None:
    """A scope in which an owner's type parameters are seen."""
    return Env(env, "generics", {g: ("variable", g, owner) for g in names}) if names else env


class Class:
    __slots__ = ("type", "source", "whole", "path", "id", "parent", "java", "nested", "functions", "properties",
                 "companion", "entries", "bounds", "own", "above", "climbing", "constructors")

    def __init__(self, type: Type | None, source: Source, path: str, id: str | None, parent: Env) -> None:
        self.type, self.source, self.path, self.id, self.parent = type, source, path, id, parent
        self.whole = type.whole if type else ""
        self.java = None
        self.nested: dict[str, Class] = {}
        self.functions: dict[str, list[Callable]] = {}
        self.properties: dict[str, Value] = {}
        self.companion: Class | None = None
        self.entries: set[str] = set()
        self.bounds = dict(type.generics) if type else {}
        self.own = ("class", self, tuple(("variable", g, self) for g in self.bounds))
        self.above = None
        self.climbing = False
        self.constructors: list[Callable] | None = None

    @property
    def kind(self) -> str:
        return self.type.kind if self.type else "java"


class Callable:
    """A function, a constructor (`cls` built, `function` None) or a Java method (`function` None, its `java` result)."""
    __slots__ = ("function", "name", "source", "cls", "id", "env", "bounds", "types", "outcome", "running", "java",
                 "built")

    def __init__(self, function: Function | None, name: str, source: Source, cls: Class | None, id: str | None,
                 env: Env | None) -> None:
        self.function, self.name, self.source, self.cls, self.id = function, name, source, cls, id
        self.bounds = dict(function.generics) if function else {}
        self.env = _generic(env, self.bounds, self)
        self.types = self.outcome = self.java = None
        self.running = False
        self.built = False


class Value:
    """A property."""
    __slots__ = ("property", "source", "cls", "env", "bounds", "outcome", "running")

    def __init__(self, property: Property, source: Source, env: Env, cls: Class | None = None) -> None:
        self.property, self.source, self.cls = property, source, cls
        self.bounds = dict(property.generics)
        self.env = _generic(env, self.bounds, self)
        self.outcome, self.running = None, False


class Applied(NamedTuple):
    """A callable a call may reach, given its arguments."""
    callable: Callable
    fits: bool | None  # True, or MAYBE when a type is unknown
    receiver: bool | None  # the same, of its receiver
    bound: dict  # its type parameters' types
    parameters: tuple  # each argument's parameter's type


class Outcome(NamedTuple):
    """What a call reaches."""
    targets: list[str]
    verdict: str
    pool: list = []  # the callables chosen, `Applied`, of one node when it is settled
    value: tuple | None = None  # its result, when a value of a function type is called
    parameters: tuple = ()  # that function type's


class Resolver:
    def __init__(self, project, files: list, tables: java.Tables | None) -> None:
        self.tables = tables
        self.classes: dict[str, list[Class]] = {}  # a path -> its declarations
        self.functions: dict[tuple[str, str], list[Callable]] = {}  # (package, name) -> its top-level functions
        self.properties: dict[tuple[str, str], list[Value]] = {}
        self.aliases: dict[str, tuple[tuple, Source]] = {}
        self.members: dict[str, list[Callable]] = {}  # a name -> the host's methods that bear it, no extension
        self.inner: set[str] = set()  # the names of the extensions a class or a body declares
        self.packages: set[str] = {""}
        self.sites: dict[str, dict[tuple, tuple]] = {}
        self.ids = {(rel, d.kind, d.name): i for rel, _, held, _ in files for d, i in held.items()}
        self.levels = functools.cache(self._levels)
        self.chains: dict[tuple, tuple] = {}  # (a class, what a file sees) -> its supertypes (`climb`)
        self.climbing = 0  # the classes whose supertypes are being resolved: what is found meanwhile may be partial
        self.sees = EVERY  # what the file whose body is run sees
        self.doubt = False  # whether the receiver being read lies past a lambda's own receiver, unread
        self.host = [Source(rel, file) for rel, file in self.read(project).items()]
        self.stems = {s.rel.rsplit("/", 1)[-1].split(".", 1)[0] for s in self.host}
        library = [Source("", _read(f"package {part}".encode()), True) for part in LIBRARY.split("package ")[1:]]
        self.bodies: list = []  # what the host's files hold to run, in their order
        for source in library + self.host:
            package = source.file.package
            self.packages.add(package)
            for name, alias in source.file.aliases.items():
                self.aliases[f"{package}.{name}" if package else name] = (alias, source)
            for c in source.file.classes:
                self.declare(c, source, None, source.env, package)
            for f in source.file.functions:
                self.functions.setdefault((package, f.name), []).append(self.callable(f, source, None, source.env))
            for p in source.file.properties:
                v = Value(p, source, source.env)
                self.properties.setdefault((package, p.name), []).append(v)
                self.bodies.append(v)
        self.java_classes: dict = {}
        for rel, _, held, uses in files if tables else ():
            if rel.endswith(".java"):
                source = Source(rel, File("", {}, [], {}, (), (), ()))
                package = next((u.text for u in uses if u.kind == "package"), "")
                self.packages.add(package)
                for d, i in held.items():
                    if d.kind == "class" and not d.outside:
                        c = Class(None, source, f"{package}.{d.name}" if package else d.name, i, source.env)
                        c.whole, c.java = d.name, tables.classes[rel, d.name]
                        self.java_classes[rel, d.name] = c
                        self.classes.setdefault(c.path, []).append(c)
        for of, own in tables.methods.items() if tables else ():
            if (c := self.java_classes.get(of)) is not None:
                for name, group in own.items():
                    for i, _ in group:
                        m = Callable(None, name, c.source, c, i, None)
                        c.functions.setdefault(name, []).append(m)
                        self.members.setdefault(name, []).append(m)
        for (_, whole), c in self.java_classes.items():
            if "." in whole and (outer := self.java_classes.get((c.source.rel, whole.rsplit(".", 1)[0]))):
                outer.nested[whole.rsplit(".", 1)[1]] = c
        self.top = {name for _, name in (*self.functions, *self.properties)} | {
            path.rpartition(".")[2] for path in (*self.classes, *self.aliases)}  # what a package may declare
        self.prefixes = {".".join(p.split(".")[:i]) for p in self.packages for i in range(1, p.count(".") + 2)}

    @staticmethod
    def read(project) -> dict[str, File]:
        """The host's Kotlin files, one that does not parse too: its types serve the others."""
        paths = project.files(".kt")
        rels = [p.relative_to(project.root).as_posix() for p in paths]
        if sum(p.stat().st_size for p in paths) >= generic.SPLIT_BYTES:
            with ProcessPoolExecutor(min(generic.SPLIT_WORKERS, os.cpu_count() or 1)) as pool:
                return dict(zip(rels, pool.map(_read_file, [project.root] * len(rels), rels, chunksize=32), strict=True))
        return {rel: _read_file(project.root, rel) for rel in rels}

    # The declarations

    def declare(self, type: Type, source: Source, outer: Class | None, parent: Env, package: str = "") -> Class:
        path = f"{outer.path}.{type.name}" if outer else f"{package}.{type.name}" if package else type.name
        c = Class(type, source, path, self.ids.get((source.rel, "class", type.whole)), parent)
        if type.kind not in ("anonymous", "bare", "entry") and parent.kind in ("file", "static", "class"):
            self.classes.setdefault(path, []).append(c)
        env = self.inside(c)
        for f in type.functions:
            m = self.callable(f, source, c, env)
            c.functions.setdefault(f.name, []).append(m)
            if f.receiver is not None:
                self.inner.add(f.name)
            elif not source.library:
                self.members.setdefault(f.name, []).append(m)
        for p in type.properties:
            c.properties[p.name] = v = Value(p, source, env, c)
            self.bodies.append(v)
        static = Env(parent, "static", c)
        if type.companion is not None:
            c.companion = self.declare(type.companion, source, c, static)
            c.companion.id = c.id
        for n in type.nested:
            c.nested[n.name] = self.declare(n, source, c, env if "inner" in n.modifiers else static)
        c.entries = {name for name, *_ in type.entries}
        self.bodies.append(c)
        for _, _, body in type.entries:
            if body is not None:
                entry = self.declare(body, source, c, env)
                entry.above = [("class", c, ())]
        return c

    def callable(self, f: Function, source: Source, cls: Class | None, env: Env) -> Callable:
        c = Callable(f, f.name, source, cls, self.ids.get((source.rel, f.kind, f.node)) if f.kind else None, env)
        self.bodies.append(c)
        return c

    def inside(self, c: Class) -> Env:
        return Env(_generic(c.parent, c.bounds, c), "class", c.own, c.type.name if c.type else None)

    def built(self, c: Class) -> list[Callable]:
        """A class's constructors, each a callable whose result is the class."""
        if c.constructors is None:
            c.constructors = []
            if c.java is not None or "unread" in c.type.modifiers or c.kind == "interface" and "fun" in c.type.modifiers:
                c.constructors.append(Callable(None, c.whole, c.source, c, c.id, None))
            elif c.kind in ("class", "enum"):
                for parameters in c.type.constructors:
                    f = Function(c.type.name, "class", c.whole, frozenset(), (), None, parameters, None, None, False)
                    c.constructors.append(Callable(f, c.whole, c.source, c, c.id, self.inside(c)))
            for m in c.constructors:
                m.built, m.bounds, m.outcome = True, c.bounds, c.own
        return c.constructors

    # The types

    def type(self, written: tuple | None, env: Env) -> tuple | None:
        """A type as written, in a scope."""
        if written is None:
            return None
        if written[0] == "function":
            receiver = (self.type(written[1], env) or UNREAD) if written[1] else None
            return "function", receiver, tuple(self.type(p, env) for p in written[2]), \
                self.type(written[3], env)
        _, text, arguments = written
        found = self.named(text, env)
        if isinstance(found, Class):
            return "class", found, tuple(self.type(a, env) for a in arguments)
        if found is not None and found[0] == "alias":
            return self.unaliased(found[1], [self.type(a, env) for a in arguments])
        return found

    def unaliased(self, alias: tuple, arguments: list) -> tuple | None:
        """The type a `typealias` (its entry in `aliases`) names, given its arguments."""
        (generics, target), source = alias
        if target is None:
            return None
        scope = Env(source.env, "generics", {g: ("variable", g, id(alias)) for g, _ in generics})
        given = {("variable", g, id(alias)): a for (g, _), a in zip(generics, arguments, strict=False)}
        return self.put(self.type(target, scope), given)

    def named(self, text: str, env: Env):
        """What a type's name is in a scope: a `Class`, a type parameter, ("alias", ..), or ("outside", name)."""
        first, *rest = text.split(".")
        anchor = None
        for e in env.up():
            if e.kind == "variables" and first in e.data and (t := e.data[first]) and t[0] == "static":
                return self.nested(t[1], rest, text)
            if e.kind in ("generics", "class", "static", "file"):
                anchor = e
                break
        if anchor is None:
            return "outside", text
        if text in anchor.types:
            return anchor.types[text]
        found = self._named(text, first, rest, anchor)
        if not self.climbing:
            anchor.types[text] = found
        return found

    def nested(self, c: Class, rest: list[str], text: str):
        for name in rest:
            c = self.member_class(c, name)
            if c is None:
                return "outside", text
        return c

    def member_class(self, c: Class, name: str) -> Class | None:
        for d in self.lineage(c):
            if name in d.nested:
                return d.nested[name]
            if d.companion is not None and (name in d.companion.nested or name == d.companion.type.name):
                return d.companion.nested.get(name, d.companion)
        return None

    def _named(self, text: str, first: str, rest: list[str], anchor: Env):
        source = None
        for e in anchor.up():
            if e.kind == "generics" and not rest and first in e.data:
                return e.data[first]
            if e.kind == "variables" and first in e.data and (t := e.data[first]) and t[0] == "static":
                return self.nested(t[1], rest, text)
            if e.kind in ("class", "static"):
                c = e.data[1] if e.kind == "class" else e.data
                if (found := self.member_class(c, first)) is not None:
                    return self.nested(found, rest, text)
                if c.type is not None and c.type.name == first and c.kind not in ("anonymous", "bare", "entry"):
                    return self.nested(c, rest, text)
            if e.kind == "file":
                source = e.data
        file = source.file
        paths = [*file.imports.get(first, ()), f"{file.package}.{first}" if file.package else first,
                 *(f"{p}.{first}" for p in file.stars), *(f"{p}.{first}" for p in DEFAULTS)]
        for path in paths:
            found = self.at(path, source)
            if found is not None:
                if not isinstance(found, Class) or not rest:
                    return found
                return self.nested(found, rest, text)
            if path in file.imports.get(first, ()):
                return ("outside", ".".join([path, *rest])) if path.rpartition(".")[0] not in self.packages else None
        parts = [first, *rest]
        for i in range(len(parts), 1, -1):  # a whole path
            found = self.at(".".join(parts[:i]), source)
            if isinstance(found, Class):
                return self.nested(found, parts[i:], text)
            if found is not None and i == len(parts):
                return found
        return ("outside", text) if first not in self.stems else None  # a class of a file misread: unknown

    def at(self, path: str, source: Source):
        if path in self.classes:
            return self.nearest(self.classes[path], source)
        return ("alias", self.aliases[path]) if path in self.aliases else None

    @staticmethod
    def nearest(declared: list, source: Source):
        """One of several declarations of a path (`expect` and `actual`s, two modules' namesakes) a file sees: its own,
        its platform's, the `expect`, else the one that shares the longest folder with it."""
        declared = [c for c in declared if source.sees <= c.source.declares] or declared
        if len(declared) == 1:
            return declared[0]

        def far(c) -> tuple:
            modifiers = (c.type.modifiers if c.type else ()) if isinstance(c, Class) else \
                c.function.modifiers if c.function else ()
            shared = len(os.path.commonprefix([source.folders, c.source.folders]))
            return c.source is not source, c.source.platform != source.platform, "expect" not in modifiers, -shared

        return min(declared, key=far)

    def put(self, t: tuple | None, given: dict) -> tuple | None:
        """A type, its type parameters given theirs."""
        if t is None or not given:
            return t
        if t[0] == "variable":
            return given.get(t, t)
        if t[0] == "class" and t[2]:
            return "class", t[1], tuple(self.put(a, given) for a in t[2])
        if t[0] == "function":
            return "function", t[1] and (self.put(t[1], given) or UNREAD), tuple(self.put(p, given) for p in t[2]), \
                self.put(t[3], given)
        return t

    def supertypes(self, c: Class) -> list:
        """A class's supertypes, resolved in the scope it is declared in; [] in a cycle."""
        if c.above is None:
            if c.climbing:
                return []
            c.climbing = True
            self.climbing += 1
            try:
                if c.java is not None:
                    above = [self.of_java(s) for level in self.tables.supertypes((c.java.rel, c.java.whole)) for s in level]
                else:
                    env = _generic(c.parent, c.bounds, c)
                    above = [self.type(s[0], env) for s in c.type.supertypes]
            finally:
                c.climbing = False
                self.climbing -= 1
            c.above = above
        return c.above

    def of_java(self, found) -> tuple | None:
        """A Java reader's class (`java.Class`, OUTSIDE or None) as a type."""
        if found is None or found == java.OUTSIDE:
            return AWAY if found else None
        c = self.java_classes.get((found.rel, found.whole))
        if c is None:
            c = next((k for k in self.classes.get(f"{found.package}.{found.whole}" if found.package else found.whole, ())
                      if k.source.rel == found.rel), None)
        return ("class", c, ()) if c is not None else None

    def climb(self, t: tuple) -> tuple[list[tuple], list[tuple | None]]:
        """A class type and its supertypes, the nearest first, their type arguments given; and those that are no class we
        read (a library's, a function type, an unknown one). An `expect` class is its `actual` first, when the file
        whose body is run sees one."""
        key = t[1], self.sees
        chain = self.chains.get(key)
        if chain is None:
            chain = self._above(*key)
            if not self.climbing:  # `object Send : Hook<Send.Sender>`: Send's own chain is not known yet
                self.chains[key] = chain
        found, others = chain
        if not t[2]:
            return found, others
        given = dict(zip(t[1].own[2], t[2], strict=False))
        return [self.put(one, given) for one in found], [self.put(one, given) for one in others]

    def _above(self, c: Class, sees: frozenset) -> tuple[list[tuple], list[tuple | None]]:
        t = c.own
        found, others, seen, level = [], [], set(), [t]
        while level:
            below = []
            for one in level:
                if one is None or one[0] != "class":
                    others.append(one)
                elif one[1].path not in seen or one[1].kind in ("bare", "anonymous", "entry"):
                    if one[1].path in seen and one is not t:
                        continue
                    if one[1].kind not in ("bare", "anonymous", "entry"):  # `object : T` bears its supertype's path
                        seen.add(one[1].path)
                    twins = sorted((k for k in self.classes.get(one[1].path, ()) if k.type is not None and
                                    "actual" in k.type.modifiers and sees <= k.source.declares),
                                   key=lambda k: len(k.source.declares))[:1] \
                        if one[1].type is not None and "expect" in one[1].type.modifiers else []
                    for k in (*twins, one[1]):
                        found.append(("class", k, one[2]))
                        given = dict(zip(k.own[2], one[2], strict=False))
                        below += [self.put(s, given) for s in self.supertypes(k)]
            level = below
        return found, others

    def lineage(self, c: Class) -> list[Class]:
        return [t[1] for t in self.climb(c.own)[0]]

    def value(self, t: tuple | None) -> tuple | None:
        """What a class's name is as a value: its object or its companion."""
        if t is not None and t[0] == "static":
            c = t[1]
            return c.own if c.kind in ("object", "companion") else c.companion.own if c.companion else None
        return None if t is not None and t[0] in ("package", "local", "unread") else t

    def bound(self, t: tuple) -> tuple | None:
        """A type parameter's bound."""
        _, name, owner = t
        if isinstance(owner, int) or owner.bounds.get(name) is None:
            return None
        env = owner.env if not isinstance(owner, Class) else self.inside(owner)
        return self.type(owner.bounds[name], env)

    def fits(self, wanted: tuple | None, given: tuple | None, bound: dict, owner=None, depth: int = 0) -> bool | None:
        """Whether a value of a type may be given for a type, MAYBE when unknown; `owner`'s type parameters are bound."""
        if wanted is None or depth > 8:
            return MAYBE
        if wanted[0] == "variable":
            if wanted[2] is not owner:
                return True if wanted == given else MAYBE
            limit = self.bound(wanted)
            fit = True if limit is None or limit == wanted else self.fits(limit, given, bound, owner, depth + 1)
            if fit is not False and given is not None and bound.get(wanted) is None:
                bound[wanted] = self.value(given)
            return fit if given is not None else MAYBE
        given = self.value(given)
        if given is None:
            return MAYBE
        if wanted[0] == "class" and wanted[1].path == "kotlin.Any":
            return True
        if given[0] == "both":
            fits = [self.fits(wanted, g, bound, owner, depth + 1) for g in given[1:]]
            return True if True in fits else MAYBE if MAYBE in fits else False
        if given[0] == "variable":
            if given == wanted:
                return True
            limit = self.bound(given)
            return self.fits(wanted, limit, bound, owner, depth + 1) if limit else \
                False if wanted[0] == "class" and not wanted[1].source.library else MAYBE
        if wanted[0] == "function":
            if given[0] == "function":
                ours, theirs = [([t[1]] if t[1] else []) + [*t[2]] for t in (wanted, given)]
                if len(ours) != len(theirs):
                    return False
                fits = [self.fits(a, b, bound, owner, depth + 1) for a, b in zip(ours, theirs, strict=True)]
                self.fits(wanted[3], given[3], bound, owner, depth + 1)
                return True if all(fits) else MAYBE
            if given[0] == "class" and not any(t is None or t[0] != "outside" for t in self.climb(given)[1]):
                return False
            return MAYBE
        if wanted[0] == "class":
            c = wanted[1]
            if c.type is not None and "expect" in c.type.modifiers and c.path in self.aliases:  # an `actual typealias`
                (_, target), source = self.aliases[c.path]
                if self.fits(self.type(target, source.env), given, bound, owner, depth + 1):
                    return True
            if given[0] == "function":
                return MAYBE if c.java or c.kind == "interface" and "fun" in c.type.modifiers else False
            if given[0] == "outside":
                return False if not c.source.library else True if self.last(given) == c.path.rsplit(".", 1)[-1] else MAYBE
            if given[0] != "class":
                return MAYBE
            found, others = self.climb(given)
            for t in found:
                if t[1].path == c.path:
                    for a, b in zip(wanted[2], t[2], strict=False):
                        if self.fits(a, b, bound, owner, depth + 1) is False and \
                                self.fits(b, a, {}, None, depth + 1) is False:
                            return False
                    return True
            if c.source.library and given[1].source.library:
                names = {c.type.name, given[1].type.name}
                return MAYBE if names <= NUMBERS or names <= UNSIGNED else False
            if FINAL.fullmatch(c.path):
                return False
            if None in others:
                return MAYBE
            return MAYBE if others and c.source.library else False
        if wanted[0] == "outside":
            name = self.last(wanted)
            if not name or given == AWAY:
                return MAYBE
            if given[0] == "class":
                found, others = self.climb(given)
                if any(t[1].path.rsplit(".", 1)[-1] == name for t in found if t[1].source.library) or \
                        any(t is not None and t[0] == "outside" and self.last(t) == name for t in others):
                    return True
                if FINAL.fullmatch(given[1].path) and name not in LEFT_OUT and self.sees != {"native"}:
                    return False  # on native, a C header's name may be a number's alias
                return MAYBE if others or given[1].source.library else False
            return True if given[0] == "outside" and self.last(given) == name else MAYBE
        return MAYBE

    @staticmethod
    def last(t: tuple) -> str:
        return t[1].rsplit(".", 1)[-1]

    # The callables

    def signature(self, m: Callable) -> tuple:
        """A callable's receiver's and parameters' types."""
        if m.types is None:
            f = m.function
            m.types = (self.type(f.receiver, m.env), tuple(self.type(p[1], m.env) for p in f.parameters)) if f else \
                (None, None)
        return m.types

    def result(self, m: Callable) -> tuple | None:
        if m.outcome is not None:
            return m.outcome
        if m.function is None:
            if m.java is None and m.cls is not None and m.cls.java is not None:
                m.java = True
                types = self.tables.returned.get(m.id, ())
                found = self.tables.evaluate(next(iter(types))) if len(types) == 1 else None
                m.outcome = self.of_java(found[1]) if found is not None and found[0] == "instance" else None
            return m.outcome
        if m.function.result is not None:
            m.outcome = self.type(m.function.result, m.env)
        elif m.function.expression:
            self.run(m)
        else:
            m.outcome = self.type(("type", "kotlin.Unit", ()), m.source.env)
        return m.outcome

    def of(self, v: Value) -> tuple | None:
        """A property's type."""
        if v.outcome is None:
            if v.property.type is not None:
                v.outcome = self.type(v.property.type, v.env)
            else:
                self.run_value(v)
        return v.outcome

    def apply(self, m: Callable, on: tuple | None, given: dict, arguments: list, explicit: tuple = ()) -> Applied | None:
        """A callable given a receiver (an extension's) and arguments, None when they cannot be its."""
        bound = dict(given)
        receiver = True
        wanted, types = self.signature(m)
        if m.function is None:
            return Applied(m, True, True, bound, (None,) * len(arguments))
        owner = m.cls if m.built else m
        for g, t in zip(owner.bounds, explicit, strict=False):
            bound["variable", g, owner] = t
        if m.function.receiver is not None:
            receiver = self.fits(wanted, on, bound, owner)
            if receiver is False:
                return None
        parameters = m.function.parameters
        if len(arguments) > len(parameters) and not any(p[3] for p in parameters):
            return None
        taken, at, places = set(), 0, []
        for name, _, _ in arguments:
            if name == "{}":
                i = len(parameters) - 1
            elif name is not None:
                i = next((i for i, p in enumerate(parameters) if p[0] == name), -1)
            else:
                while at < len(parameters) and at in taken and not parameters[at][3]:
                    at += 1
                i = at if at < len(parameters) else -1
            if i < 0 or i in taken and not parameters[i][3]:
                return None
            taken.add(i)
            places.append(i)
        missing = [i for i, p in enumerate(parameters) if i not in taken and not p[2] and not p[3]]
        if missing and not self.defaulted(m, missing):
            return None
        fits = True
        for i, (_, expression, t) in zip(places, arguments, strict=True):
            fit = self.shape(types[i], expression, owner) if expression is not None and expression[0] == "lambda" else \
                self.fits(types[i], t, bound, owner)
            if fit is False:
                return None
            fits = fits and fit
        return Applied(m, True if fits else MAYBE, True if receiver else MAYBE, bound, tuple(types[i] for i in places))

    def defaulted(self, m: Callable, missing: list[int]) -> bool:
        """Whether parameters given nothing have their default on another declaration, where Kotlin writes it: an
        `override`'s on what it overrides, an `actual`'s on its `expect`."""
        if not m.function.modifiers & {"override", "actual"}:
            return False
        if m.cls is None:
            declared = self.functions.get((m.source.file.package, m.name), ())
        else:
            declared = [o for c in self.lineage(m.cls) for k in self.classes.get(c.path, (c,)) for o in
                        k.functions.get(m.name, ())]
        return any(len(o.function.parameters) == len(m.function.parameters) and all(
            o.function.parameters[i][2] for i in missing) for o in declared if o.function is not None)

    def shape(self, wanted: tuple | None, expression: tuple, owner) -> bool | None:
        """Whether a lambda may be given for a type, by its parameters' count."""
        if wanted is None or wanted[0] in ("outside", "variable"):
            return MAYBE
        if wanted[0] == "function":
            declared = expression[1]
            return len(wanted[2]) <= 1 if declared is None else len(wanted[2]) == len(declared)
        if wanted[0] != "class":
            return MAYBE
        c = wanted[1]
        return True if c.path == "kotlin.Any" else MAYBE if c.java or c.kind == "interface" and "fun" in c.type.modifiers \
            else False

    def choose(self, applied: list[Applied], source: Source) -> tuple[list[Applied], bool]:
        """The callables a call reaches among those of one level: one node's when it is settled, and whether for sure."""
        certain = [a for a in applied if a.fits and a.receiver]
        pool = certain or applied
        kept = {}
        for a in pool:  # an `expect` and its `actual`s, two modules' namesakes: the nearest
            m = a.callable
            kept.setdefault((m.cls.path if m.cls else m.source.file.package, m.name, m.function and (
                m.function.receiver, *(p[1] for p in m.function.parameters))), []).append(a)
        pool = []
        for same in kept.values():
            files = {id(a.callable.source): a.callable for a in same}
            if len(files) > 1:
                one = self.nearest(list(files.values()), source)
                same = [a for a in same if a.callable.source is one.source]
            pool += same
        if len(pool) > 1:  # of one node too, each its own result
            best = [a for a in pool if all(a is b or self.narrower(a, b) for b in pool)]
            pool = best[:1] or pool
        sure = len(self.nodes(pool)) == 1 and all(a.receiver for a in pool) and (
            bool(certain) and len(applied) == len(certain) or len(self.nodes(applied)) == 1)
        return pool, sure

    @staticmethod
    def nodes(pool: list[Applied]) -> set:
        return {a.callable.id or id(a.callable) for a in pool}

    def narrower(self, a: Applied, b: Applied) -> bool:
        """Whether a callable is more specific than another: what it takes, the other takes too, not the reverse; when
        they take the same, the one with no `vararg`, then with fewer defaults used."""
        ours = [self.signature(a.callable)[0], *a.parameters]
        theirs = [self.signature(b.callable)[0], *b.parameters]
        if (ours[0] is None) != (theirs[0] is None):
            ours[0] = theirs[0] = None
        pairs = [(x, y) for x, y in zip(ours, theirs, strict=False) if x != y]
        if not pairs and a.callable.function and b.callable.function:
            ours, theirs = (m.callable.function.parameters for m in (a, b))
            return (any(p[3] for p in ours), len(ours)) < (any(p[3] for p in theirs), len(theirs))

        def loose(m: Callable):
            return m.cls if m.built else m

        return bool(pairs) and all(self.fits(y, x, {}, loose(b.callable)) for x, y in pairs) and not all(
            self.fits(x, y, {}, loose(a.callable)) for x, y in pairs)

    def visible(self, m: Callable, source: Source) -> bool:
        return m.function is None or "private" not in m.function.modifiers or m.source is source

    # What a name reaches

    def _levels(self, name: str, source: Source) -> list[list]:
        """What a bare name is at a file's top level, by order: what it imports by name, its package's, its star
        imports', the default ones. Each a `Callable`, a `Class`, a `Value`, or AWAY, a library's it imports."""
        file = source.file
        named = [x for path in file.imports.get(name, ()) for x in self.import_of(path, source) or [AWAY]]
        own = self.in_package(file.package, name, source)
        stars = [x for p in file.stars for x in self.import_of(f"{p}.{name}", source)]
        defaults = [x for p in DEFAULTS if p not in file.stars for x in self.in_package(p, name, source)]
        theirs = [x for x in stars if (x[1] if isinstance(x, tuple) else x).source.library]
        return [named, own, [x for x in stars if x not in theirs], theirs, defaults]

    def in_package(self, package: str, name: str, source: Source) -> list:
        if name not in self.top:
            return []
        found = [m for m in self.functions.get((package, name), ()) if self.visible(m, source)
                 and source.sees <= m.source.declares]
        path = f"{package}.{name}" if package else name
        if path in self.classes:
            found.append(self.nearest(self.classes[path], source))
        elif path in self.aliases:
            t = self.unaliased(self.aliases[path], [])
            if t is not None and t[0] == "class":
                found.append(t[1])
        return found + [v for v in self.properties.get((package, name), ()) if
                        "private" not in v.property.modifiers or v.source is source]

    def import_of(self, path: str, source: Source) -> list:
        package, _, name = path.rpartition(".")
        if found := self.in_package(package, name, source):
            return found
        if package not in self.classes:
            return []
        c = self.nearest(self.classes[package], source)  # an object's or a companion's member, an enum's entry
        return self.statics(c, name)

    def statics(self, c: Class, name: str) -> list:
        """What `C.name` may be: a member of the object or of the companion, a nested class, an enum's entry, a Java
        class's method. One a nearer class overrides or hides is left out."""
        found, written = [], set()
        for d in self.lineage(c):
            holders = [d] if d.java or d.kind in ("object", "companion") else [d.companion] if d.companion else []
            for h in holders:
                for t in self.climb(h.own)[0] if not h.java else [h.own]:
                    nearer = set(written)
                    for m in t[1].functions.get(name, ()):
                        # shortcut: a Java method hides every farther one of its name, its parameters unread here; to
                        # read them if a host's Kotlin calls to Java overloads suffer
                        as_written = m.function and (m.function.receiver, *(p[1] for p in m.function.parameters))
                        if as_written not in nearer:
                            found.append(m)
                            written.add(as_written)
                    if name in t[1].properties:
                        found.append(t[1].properties[name])
            if name in d.nested:
                found.append(d.nested[name])
            elif d.companion and name in d.companion.nested:
                found.append(d.companion.nested[name])
            if name in d.entries:
                found.append(("class", d, ()))  # a value, its type
        return found

    def methods(self, t: tuple, name: str) -> list[list[tuple[Callable, dict]]]:
        """The methods of a name on a type, no extension, the nearest class's first."""
        if t[0] == "both":
            return [level for one in t[1:] if one is not None for level in self.methods(one, name)]
        if t[0] == "variable":
            limit = self.bound(t)
            return self.methods(limit, name) if limit is not None and limit[0] != "variable" else []
        if t[0] != "class":
            return []
        levels = []
        for one in self.climb(t)[0]:
            own = [m for m in one[1].functions.get(name, ()) if m.function is None or m.function.receiver is None]
            if own:
                given = dict(zip(one[1].own[2], one[2], strict=False))
                levels.append([(m, given) for m in own])
        return levels

    def member_value(self, t: tuple | None, name: str) -> tuple[bool, tuple | None]:
        """A property of a type: (whether it has it, its type)."""
        if t is None:
            return False, None
        if t[0] == "both":
            return next((r for one in t[1:] if (r := self.member_value(one, name))[0]), (False, None))
        if t[0] == "variable":
            limit = self.bound(t)
            return self.member_value(limit, name) if limit is not None and limit[0] != "variable" else (False, None)
        if t[0] != "class":
            return False, None
        for one in self.climb(t)[0]:
            c = one[1]
            if name in c.properties and c.properties[name].property.receiver is None:
                return True, self.put(self.of(c.properties[name]), dict(zip(c.own[2], one[2], strict=False)))
            if c.java is not None:
                for getter in (f"get{name[:1].upper()}{name[1:]}", name):
                    if getter in c.functions:
                        return True, self.result(c.functions[getter][0])
        return False, None

    def callee(self, x) -> list[Callable]:
        """What a call to a class or a function reaches: its constructors, itself."""
        return self.built(x) if isinstance(x, Class) else [x] if isinstance(x, Callable) else []

    def invoked(self, t: tuple | None, arguments: list, source: Source):
        """A value called: `invoke` on its type (settled as `settled`), its result when it is a function."""
        if t is None:
            return None
        if t[0] == "function":
            taken = [*t[2]] if len(arguments) == len(t[2]) else [t[1], *t[2]] if t[1] else []
            if len(taken) != len(arguments) or any(
                    (self.shape(p, e, None) if e is not None and e[0] == "lambda" else self.fits(p, a, {})) is False
                    for p, (_, e, a) in zip(taken, arguments, strict=True)):
                return None  # `config { .. }`, whose property `config` takes no lambda: an extension of that name
            return Outcome([], "external", [], t[3], t[2])
        applied = self.inherited(t, "invoke", arguments, (), source)
        return self.settled(applied, source) if applied else None

    def inherited(self, t: tuple | None, name: str, arguments: list, explicit: tuple, source: Source) -> list[Applied]:
        """The methods of a name a call on a type may reach, its supertypes' too: Kotlin picks the most specific of them
        all. One a nearer class overrides is left out."""
        applied: list[Applied] = []
        for level in self.methods(t, name) if t is not None else ():
            nearer = [*applied]
            applied += [a for m, g in level if self.visible(m, source)
                        and (a := self.apply(m, None, g, arguments, explicit)) is not None
                        and not any(self.hides(n, a) for n in nearer)]
        return applied

    def hides(self, near: Applied, far: Applied) -> bool:
        """Whether a method overrides a farther class's: it takes the same. A Java one's parameters are unread: it hides
        any, any hides it."""
        a, b = near.callable, far.callable
        if a.function is None or b.function is None:
            return True
        ours, theirs = ([self.put(t, {v: g for v, g in one.bound.items() if isinstance(v[2], Class)})
                         for t in self.signature(one.callable)[1]] for one in (near, far))
        return len(ours) == len(theirs) and len(a.bounds) == len(b.bounds) and all(
            self.fits(x, y, {}) is not False and self.fits(y, x, {}) is not False
            for x, y in zip(ours, theirs, strict=True))

    def settled(self, applied: list[Applied], source: Source, sure: bool = True) -> Outcome:
        pool, certain = self.choose(applied, source)
        one = pool[0].callable.id
        verdict = "external" if not any(a.callable.id for a in pool) else "ambiguous" if len(self.nodes(pool)) > 1 else \
            "ours" if sure and certain else "ours?"
        return Outcome([one] if verdict.startswith("ours") else [], verdict, pool)

    def sent(self, t: tuple | None, name: str, arguments: list, explicit: tuple, env: Env, source: Source):
        """`x.f(..)`, `x` a value of a known type: its member, else an extension the scope sees; None if none."""
        if applied := self.inherited(t, name, arguments, explicit, source):
            return self.settled(applied, source)
        if name == "copy" and t is not None and t[0] == "class" and self.data(t[1]):
            return Outcome([], "external", [], t)
        has, held = self.member_value(t, name)
        if has and (found := self.invoked(held, arguments, source)) is not None:
            return found
        for level in self.extensions(name, env, source):
            applied = [a for m, g in level if m is not AWAY and
                       (a := self.apply(m, t, g, arguments, explicit)) is not None]
            if AWAY in [m for m, _ in level] and not any(a.receiver for a in applied):
                return Outcome([], "external")
            if applied:
                _, value = self.scoped(name, env)  # `module: App.() -> Unit`, called `app.module()`
                if value is not None and value[0] == "function" and value[1] and len(value[2]) == len(arguments) and \
                        self.fits(value[1], t, {}) is not False:
                    return Outcome([], "external", [], value[3], value[2])
                return self.settled(applied, source, not has or held is not None)  # a property we cannot type may take it
        return None

    def scoped(self, name: str, env: Env) -> tuple[bool, tuple | None]:
        """A value a scope inside the file's top level declares: (whether one does, its type)."""
        for one in env.up():
            if one.kind == "variables" and name in one.data:
                return True, one.data[name]
        for one in env.up():
            found, t = self.member_value(one.data, name) if one.kind in ("class", "this") else (False, None)
            if not found and one.kind in ("class", "static"):
                found, t = self.static_value(one.data[1] if one.kind == "class" else one.data, name)
            if found:
                return True, t
        return False, None

    def untyped(self, level: list) -> bool:
        """Whether a name is, at one level, a property whose type is unknown: a call of it may be its `invoke`."""
        return any(isinstance(x, Value) and x.property.receiver is None and self.of(x) is None for x in level)

    def extensions(self, name: str, env: Env, source: Source):
        """The extension functions of a name a scope sees, by order: its classes', local ones, the file's top level's."""
        if name in self.inner:
            for e in env.up():
                if e.kind == "variables" and (t := e.data.get(name)) and t[0] == "local" and t[1].function.receiver:
                    yield [(t[1], {})]
                elif e.kind in ("class", "this", "static"):
                    t = e.data.own if e.kind == "static" and e.data.kind == "object" else \
                        e.data.companion.own if e.kind == "static" and e.data.companion else \
                        e.data if e.kind != "static" else None
                    held = [t, t[1].companion.own] if e.kind == "class" and t[1].companion else [t]
                    for one in held:
                        for k in self.climb(one)[0] if one is not None and one[0] == "class" else ():
                            own = [m for m in k[1].functions.get(name, ()) if m.function and m.function.receiver]
                            if own:
                                given = dict(zip(k[1].own[2], k[2], strict=False))
                                yield [(m, given) for m in own]
        for level in self.levels(name, source):
            found = [(x, {}) for x in level if x is AWAY or isinstance(x, Callable) and x.function
                     and x.function.receiver]
            if found:
                yield found

    # The bodies

    def resolve(self) -> None:
        """Every body of the host's files run once: its calls settled in `sites`."""
        for one in self.bodies:
            if one.source.library:
                continue
            if isinstance(one, Class):
                self.run_class(one)
            elif isinstance(one, Value):
                self.run_value(one)
            else:
                self.run(one)

    def run(self, m: Callable) -> None:
        if m.running or m.function.body is None and not any(p[4] for p in m.function.parameters):
            return
        m.running = True  # once: a call to it from its own body gets no type
        kept, self.sees = self.sees, m.source.sees
        f = m.function
        wanted, types = self.signature(m)
        env = Env(m.env, "this", wanted, m.name) if f.receiver is not None else m.env
        names = {}
        env = Env(env, "variables", names)
        for p, t in zip(f.parameters, types, strict=True):
            names[p[0]] = self.array(t) if p[3] else t
            if p[4] is not None:
                self.expression(p[4], env, t)
        found = self.expression(f.body, env, self.type(f.result, m.env)) if f.body is not None else None
        if f.expression and f.result is None and m.outcome is None:
            m.outcome = self.value(found)
        self.sees = kept

    def array(self, t: tuple | None) -> tuple | None:
        return ("class", self.classes["kotlin.Array"][0], (t,))

    def parameters(self, parameters: tuple, env: Env) -> dict:
        """The types of a constructor's parameters by their names."""
        return {p[0]: self.array(self.type(p[1], env)) if p[3] else self.type(p[1], env) for p in parameters}

    def run_value(self, v: Value) -> None:
        if v.running:
            return
        v.running = True  # once: read by its own value, it has no type
        kept, self.sees = self.sees, v.source.sees
        p = v.property
        written = self.type(p.type, v.env)
        env = Env(v.env, "this", self.type(p.receiver, v.env)) if p.receiver is not None else v.env
        within = env
        if v.cls is not None and (given := v.cls.type.constructors[0]) and all(given != q for q, _ in v.cls.type.initial):
            within = Env(env, "variables", self.parameters(given, v.env))  # a secondary constructor's are its own
        found = self.value(self.expression(p.value, within, written)) if p.value is not None else None
        if p.delegate is not None:
            found = self.delegated(self.value(self.expression(p.delegate, within)))
        v.outcome = v.outcome or written or found  # an accessor may read it
        for kind, body, expression, parameter in p.accessors:
            names = {"field": v.outcome} | ({parameter: v.outcome} if parameter else {})
            got = self.expression(body, Env(env, "variables", names), written if kind == "getter" else None)
            if kind == "getter" and expression and v.outcome is None:
                v.outcome = self.value(got)
        self.sees = kept

    def delegated(self, t: tuple | None) -> tuple | None:
        """The type of a property `by` a value: a `Lazy`'s, or its `getValue`'s result."""
        if t is None or t[0] != "class":
            return None
        for one in self.climb(t)[0]:
            if one[1].path == "kotlin.Lazy":
                return one[2][0] if one[2] else None
        found = next((m for level in self.methods(t, "getValue") for m, _ in level), None)
        return self.result(found) if found is not None else None

    def run_class(self, c: Class) -> None:
        """What a class holds beside its functions and properties: its supertypes, its `init`s, its entries."""
        t, inside = c.type, self.inside(c)
        self.sees = c.source.sees
        env = Env(inside, "variables", self.parameters(t.constructors[0], inside))
        for _, written, _, _, default in t.constructors[0]:
            if default is not None:
                self.expression(default, env, self.type(written, inside))
        for (_, arguments, delegate, site), above in zip(t.supertypes, self.supertypes(c), strict=False):
            if site is not None and above is not None and above[0] in ("class", "outside"):
                target = above[1].id if above[0] == "class" else None
                self.settle(c.source, site, Outcome([target] if target else [], "ours" if target else "external"))
            if arguments is not None:
                self.called(self.built(above[1]) if above and above[0] == "class" else None, arguments, env, c.source)
            if delegate is not None:
                self.expression(delegate, env)
        for parameters, e in t.initial:
            self.expression(e, Env(inside, "variables", {p[0]: self.type(p[1], inside) for p in parameters})
                            if parameters else env)
        for _, arguments, _ in t.entries:
            self.called(self.built(c), arguments, env, c.source)

    def called(self, constructors: list | None, arguments: tuple, env: Env, source: Source) -> None:
        """The arguments of a constructor called by its class's place (a supertype's, an entry's)."""
        given = self.arguments(arguments, env)
        applied = [a for m in constructors or () if (a := self.apply(m, None, {}, given)) is not None]
        self.outcome(Outcome([], "external", self.choose(applied, source)[0] if applied else []), given, env,
                     not constructors)

    def settle(self, source: Source, site: tuple | None, found: Outcome) -> None:
        """A call's outcome at its site; two of one key that differ settle none."""
        if site is None:
            return
        line, name, text = site
        key = (line, name, text if "A" <= name[:1] <= "Z" else text[:generic.TEXT])
        sites = self.sites.setdefault(source.rel, {})
        new = (found.targets, found.verdict)
        sites[key] = new if sites.get(key, new) == new else ([], "ambiguous")

    # The expressions

    def expression(self, e: tuple | None, env: Env, wanted: tuple | None = None) -> tuple | None:
        """An expression's type, its calls settled on the way; `wanted`, the type its place declares (a lambda's)."""
        if e is None:
            return None
        return getattr(self, f"e_{e[0]}")(e, env, wanted)

    def e_each(self, e, env, wanted) -> None:
        for one in e[1]:
            self.expression(one, env)

    def e_jump(self, e, env, wanted) -> tuple:
        self.expression(e[1], env)
        return self.standard("Nothing")

    def e_literal(self, e, env, wanted) -> tuple:
        for one in e[2] if len(e) > 2 else ():
            self.expression(one, env)
        return self.standard(e[1])

    def e_null(self, e, env, wanted) -> None:
        return None

    def e_sum(self, e, env, wanted) -> tuple | None:
        return self.summed([self.value(self.expression(one, env)) for one in e[1]], "+")

    def summed(self, types: list, operator: str) -> tuple | None:
        """An arithmetic's type: its left side's when it is a library's (a `String`, a list); of numbers, the widest's,
        an `Int` for `c - '0'`. Unknown for a number and another type (`2 * duration`)."""
        first, *rest = types
        if first is None or first[0] != "class" or not first[1].source.library:
            return None
        name = first[1].type.name
        if name not in NUMBERS | UNSIGNED | {"Char"}:
            return first
        if None in rest:
            return first if operator in "+-" and name != "Char" else None
        names = {t[1].type.name if t[0] == "class" and t[1].source.library else None for t in types}
        if name == "Char":
            return first if names != {"Char"} else self.standard("Int") if operator == "-" else None
        if not names <= NUMBERS and not names <= UNSIGNED:
            return None
        return self.standard(next((n for n in ("Double", "Float", "Long", "ULong") if n in names),
                                  "UInt" if name in UNSIGNED else "Int"))

    def standard(self, name: str) -> tuple:
        return "class", self.classes[f"kotlin.{name}"][0], ()

    def e_range(self, e, env, wanted) -> tuple | None:
        found = [self.value(self.expression(one, env)) for one in e[1]]
        return "class", self.classes["kotlin.collections.Iterable"][0], (found[0],)

    def e_binary(self, e, env, wanted) -> tuple | None:
        _, operator, left, right = e
        if operator in ("&&", "||"):
            self.test(e, env)
        elif operator == "?:":
            first = self.expression(left, env, wanted)
            second = self.expression(right, env, wanted)
            return self.value(first) or (None if self.nothing(second) else self.value(second))
        else:
            types = [self.value(self.expression(one, env)) for one in (left, right)]
            if operator in ("-", "*", "/", "%"):
                return self.summed(types, operator)
        return self.standard("Boolean")

    @staticmethod
    def nothing(t: tuple | None) -> bool:
        return t is not None and t[0] == "class" and t[1].path == "kotlin.Nothing"

    def e_unary(self, e, env, wanted) -> tuple | None:
        if e[1] == "!":
            self.test(e[2], env)
            return self.standard("Boolean")
        return self.expression(e[2], env, wanted)

    def e_is(self, e, env, wanted) -> tuple:
        self.expression(e[1], env)
        return self.standard("Boolean")

    def e_as(self, e, env, wanted) -> tuple | None:
        self.expression(e[1], env)
        return self.type(e[2], env)

    def e_reference(self, e, env, wanted) -> tuple | None:
        if e[1] is not None:
            self.expression(e[1], env)
        return None if e[1] is None or e[2] != "class" else ("outside", "KClass")

    def test(self, e: tuple | None, env: Env, settled: bool = False) -> tuple[dict, dict]:
        """A condition's calls settled (unless they are already), and the types it gives what it tests, when it holds
        and when it does not."""
        if e is not None and e[0] == "binary" and e[1] in ("&&", "||"):
            first = self.test(e[2], env, settled)
            both = e[1] == "&&"
            known = first[0 if both else 1]
            second = self.test(e[3], Env(env, "narrow", known) if known else env, settled)
            return (first[0] | second[0], {}) if both else ({}, first[1] | second[1])
        if e is not None and e[0] == "unary" and e[1] == "!":
            return self.test(e[2], env, settled)[::-1]
        if not settled:
            self.expression(e, env)
        if e is not None and e[0] == "is" and (path := self.path(e[1])) and (t := self.type(e[2], env)) is not None:
            return ({}, {path: t}) if e[3] else ({path: t}, {})
        return {}, {}

    def path(self, e: tuple | None) -> str | None:
        """What a test may narrow: a name, `this`, a property of one."""
        if e is None or e[0] == "this" and e[1]:
            return None
        if e[0] in ("this", "name"):
            return "this" if e[0] == "this" else e[1]
        return f"{on}.{e[2]}" if e[0] == "get" and (on := self.path(e[1])) else None

    def narrowed(self, t: tuple | None, to: tuple) -> tuple | None:
        """A value's type once tested to be `to`."""
        t = self.value(t)
        if to[0] == "class" and not to[2] and (own := to[1].own[2]):  # `is Success`: its arguments are the value's
            bound = {}
            for one in self.climb(to)[0] if t is not None and t[0] == "class" else ():
                if one[1].path == t[1].path:
                    self.fits(one, t, bound, to[1])
            to = "class", to[1], tuple(bound.get(g) for g in own)
        if t is None or self.fits(t, to, {}):
            return to
        return t if self.fits(to, t, {}) else ("both", to, t)

    def e_if(self, e, env, wanted) -> tuple | None:
        true, false = self.test(e[1], env)
        first = self.expression(e[2], Env(env, "narrow", true) if true else env, wanted)
        second = self.expression(e[3], Env(env, "narrow", false) if false else env, wanted)
        return self.one([first, second]) if e[3] is not None else None

    def one(self, types: list) -> tuple | None:
        """The type of an expression of several branches: the first's all others fit."""
        found = [self.value(t) for t in types if not self.nothing(t)]
        if not found or found[0] is None:
            return next((t for t in found if t is not None), None) if len(found) > 1 else None
        return next((t for t in found if t is not None and all(o is None or self.fits(t, o, {}) for o in found)), None)

    def e_when(self, e, env, wanted) -> tuple | None:
        _, named, subject, entries = e
        t = self.expression(subject, env)
        path = named[0] if named else self.path(subject)
        if named:
            env = Env(env, "variables", {named[0]: self.type(named[1], env) or self.value(t)})
        results, otherwise = [], {}
        for conditions, body in entries:
            true, scope = {}, Env(env, "narrow", dict(otherwise)) if otherwise else env
            for c in conditions:
                if c is not None and c[0] == "test":
                    to = self.type(c[1], env)
                    if path and to is not None and len(conditions) == 1:
                        if c[2]:
                            otherwise[path] = to
                        else:
                            true = {path: to}
                elif subject is None:
                    true, false = self.test(c, scope)
                    true = true if len(conditions) == 1 else {}
                    otherwise |= false
                else:
                    self.expression(c, scope)
            results.append(self.expression(body, Env(scope, "narrow", true) if true else scope, wanted))
        return self.one(results)

    def e_try(self, e, env, wanted) -> tuple | None:
        results = [self.expression(e[1], env, wanted)]
        for name, written, body in e[2]:
            results.append(self.expression(body, Env(env, "variables", {name: self.type(written, env)}), wanted))
        self.expression(e[3], env)
        return self.one(results)

    def e_block(self, e, env, wanted) -> tuple | None:
        return self.statements(e[1], env, wanted)

    def statements(self, statements: tuple, env: Env, wanted: tuple | None = None) -> tuple | None:
        env = Env(env, "variables", {})
        last = None
        for i, s in enumerate(statements):
            last = self.expression(s, env, wanted if i == len(statements) - 1 else None)
            known = None
            if s[0] == "if" and s[3] is None and self.leaves(s[2]):  # `if (x !is T) return`: `x` is a `T` below
                known = self.test(s[1], env, settled=True)[1]
            elif s[0] == "as" and not s[3] and (path := self.path(s[1])) and last is not None:
                known = {path: last}
            elif s[0] == "call" and s[1] is not None and s[1][0] == "name" and s[3]:  # what their contracts tell
                if s[1][1] in ("require", "check", "assertTrue"):
                    known = self.test(s[3][0][1], env, settled=True)[0]
                elif s[1][1] == "assertIs" and s[2] and (path := self.path(s[3][0][1])) and (
                        t := self.type(s[2][0], env)) is not None:
                    known = {path: t}
            if s[0] == "class":
                env = self.local_class(s[1], env)
            if known:
                env = Env(Env(env, "narrow", known), "variables", {})
        return last

    def leaves(self, e: tuple | None) -> bool:
        if e is not None and e[0] == "block":
            return bool(e[1]) and self.leaves(e[1][-1])
        return e is not None and (e[0] == "jump" or e[0] == "call" and e[1] == ("name", "error"))

    def e_class(self, e, env, wanted) -> None:
        return None  # declared by `statements`, whose scope it enters

    def local_class(self, type: Type, env: Env) -> Env:
        names = {}
        env = Env(env, "variables", names)
        source = self.source(env)
        names[type.name] = ("static", self.local(type, source, env))
        return env

    def local(self, type: Type, source: Source, env: Env) -> Class:
        """A class declared in a body, its own bodies run there."""
        kept, self.bodies = self.bodies, []
        c = self.declare(type, source, None, env)
        inner, self.bodies = self.bodies, kept
        self.bodies += inner  # run after: its functions may call one another
        return c

    @staticmethod
    def source(env: Env) -> Source:
        *_, last = env.up()
        return last.data

    def e_object(self, e, env, wanted) -> tuple | None:
        c = self.local(e[1], self.source(env), env)
        return c.own

    def e_local(self, e, env, wanted) -> None:
        f = e[1]
        source = self.source(env)
        m = Callable(f, f.name, source, None, self.ids.get((source.rel, f.kind, f.node)) if f.kind else None, env)
        names = env.data if env.kind == "variables" else {}
        names[f.name] = ("local", m)
        if f.receiver is not None:
            self.inner.add(f.name)
        self.run(m)

    def e_function(self, e, env, wanted) -> tuple:
        m = Callable(e[1], e[1].name, self.source(env), None, None, env)
        self.run(m)
        wanted, types = self.signature(m)
        return "function", wanted, types, self.result(m)

    def e_value(self, e, env, wanted) -> None:
        """A local property."""
        p = e[1]
        written = self.type(p.type, env)
        found = self.value(self.expression(p.value, env, written)) if p.value is not None else None
        if p.delegate is not None:
            found = self.delegated(self.value(self.expression(p.delegate, env)))
        for _, body, _, _ in p.accessors:
            self.expression(body, env)
        if env.kind == "variables":
            env.data[p.name] = written or found

    def e_several(self, e, env, wanted) -> None:
        t = self.value(self.expression(e[2], env))
        if env.kind == "variables":
            self.several(e[1], t, env.data, env)

    @staticmethod
    def data(c: Class) -> bool:
        return c.type is not None and "data" in c.type.modifiers and bool(c.type.constructors)

    def several(self, names: tuple, t: tuple | None, into: dict, env: Env) -> None:
        """`(a, b)` of a value: a data class's constructor's, a pair's, a map entry's, a list's."""
        parts = ()
        if t is not None and t[0] == "class":
            c = t[1]
            given = dict(zip(c.own[2], t[2], strict=False))
            if c.path == "kotlin.collections.Map.Entry":
                parts = t[2]
            elif self.data(c):
                parts = [self.put(self.type(p[1], self.inside(c)), given) for p in c.type.constructors[0]]
            elif (element := self.element(t)) is not None:
                parts = [element] * len(names)
            else:
                parts = [self.result(m) if m is not None else None for m in (
                    next((m for level in self.methods(t, f"component{i + 1}") for m, _ in level), None)
                    for i in range(len(names)))]
        for i, (name, written) in enumerate(names):
            into[name] = self.type(written, env) or (parts[i] if i < len(parts) else None)

    def element(self, t: tuple | None) -> tuple | None:
        """What a `for` over a value gives."""
        for one in self.climb(t)[0] if t is not None and t[0] == "class" else ():
            c = one[1]
            if c.path in ("kotlin.collections.Iterable", "kotlin.Array", "kotlin.sequences.Sequence") and one[2]:
                return one[2][0]
            if c.path == "kotlin.collections.Map" and len(one[2]) == 2:
                return "class", c.nested["Entry"], one[2]
        return None

    def e_assign(self, e, env, wanted) -> None:
        self.expression(e[2], env, self.expression(e[1], env))
        path = self.path(e[1])
        for one in env.up():  # what a test told of it holds no more
            if one.kind == "narrow" and path in one.data:
                one.data[path] = None

    def e_for(self, e, env, wanted) -> None:
        t = self.element(self.value(self.expression(e[2], env)))
        names = {}
        if e[1] is not None and e[1][0] is None:
            self.several(e[1][1], t, names, env)
        elif e[1] is not None:
            names[e[1][0]] = self.type(e[1][1], env) or t
        self.expression(e[3], Env(env, "variables", names))

    def e_this(self, e, env, wanted) -> tuple | None:
        for t, label in self.receivers(env):
            if e[1] is None or e[1] == label:
                self.doubt = self.doubt or e[1] is None and next(
                    one.kind for one in env.up() if one.kind in ("class", "this", "unknown", "outside")) in (
                        "unknown", "outside")
                return t
        return None

    def receivers(self, env: Env):
        """The implicit receivers of a scope, the innermost first: (type, label); a None type is unknown."""
        tested = None
        for one in env.up():
            if one.kind == "narrow":
                tested = tested or one.data.get("this")
            elif one.kind in ("class", "this"):
                yield self.narrowed(one.data, tested) if tested else one.data, one.label
                tested = None

    def e_super(self, e, env, wanted) -> tuple | None:
        t = next((one.data for one in env.up() if one.kind == "class"), None)
        if t is None:
            return None
        if e[1] is not None:
            return self.type(e[1], env)
        above = [s for s in self.supertypes(t[1]) if s is not None]
        return above[0] if len(above) == 1 else ("both", *above) if above else None

    def e_index(self, e, env, wanted) -> tuple | None:
        t = self.value(self.expression(e[1], env))
        given = [(None, i, self.value(self.expression(i, env))) for i in e[2]]
        found = self.sent(t, "get", given, (), env, self.source(env)) if t is not None else None
        return self.outcome(found, [], env, True) if found is not None else None

    def e_name(self, e, env, wanted) -> tuple | None:
        name, tested = e[1], None
        for one in env.up():  # a local first, whatever receivers are nearer
            if one.kind == "variables" and name in one.data:
                t = one.data[name]
                return self.narrowed(t, tested) if tested else t
            if one.kind == "narrow":
                tested = tested or one.data.get(name)
        past = False
        for one in env.up():
            found, t = False, None
            if one.kind in ("unknown", "outside"):
                past = True
            elif one.kind in ("class", "this"):
                found, t = self.member_value(one.data, name)
                if not found and one.kind == "class":
                    found, t = self.static_value(one.data[1], name)
                if not found and (extended := self.extended(one.data, name, env)) is not None:
                    found, t = True, extended[0]
            elif one.kind == "static":
                found, t = self.static_value(one.data, name)
            elif one.kind == "file":
                source = one.data
            if found:
                self.doubt = self.doubt or past
                return self.narrowed(t, tested) if tested else t
        for level in self.levels(name, source):
            for x in level:
                if isinstance(x, Class):
                    return "static", x
                if isinstance(x, Value) and x.property.receiver is None:
                    t = self.of(x)
                    return self.narrowed(t, tested) if tested else t
                if isinstance(x, tuple):
                    return ("outside", source.file.imports[name][0]) if x is AWAY else x
        if name in self.prefixes:
            return "package", name
        return tested

    def static_value(self, c: Class, name: str) -> tuple[bool, tuple | None]:
        for x in self.statics(c, name):
            if isinstance(x, tuple):
                return True, x
            if isinstance(x, Class):
                return True, ("static", x)
            if isinstance(x, Value):
                return True, self.of(x)
        return False, None

    def extended(self, t: tuple | None, name: str, env: Env) -> tuple | None:
        """An extension property's type, in a tuple; None when the scope sees none of the name on the type."""
        for level in self.levels(name, self.source(env)):
            for x in level:
                if isinstance(x, Value) and x.property.receiver is not None:
                    bound = {}
                    if t is not None and self.fits(self.type(x.property.receiver, x.env), t, bound, x):
                        return (self.put(self.of(x), bound),)
        return None

    def e_get(self, e, env, wanted) -> tuple | None:
        t = self.expression(e[1], env)
        path = self.path(e)
        found = self.got(t, e[2], env)
        tested = next((one.data[path] for one in env.up() if one.kind == "narrow" and path in one.data), None) \
            if path else None
        return self.narrowed(found, tested) if tested else found

    def got(self, t: tuple | None, name: str, env: Env) -> tuple | None:
        if t is None:
            return None
        if t[0] == "package":
            path = f"{t[1]}.{name}"
            found = self.at(path, self.source(env))
            if isinstance(found, Class):
                return "static", found
            values = self.properties.get((t[1], name), ())
            return self.of(values[0]) if values else ("package", path) if path in self.prefixes else None
        if t[0] == "static":
            found, value = self.static_value(t[1], name)
            if found:
                return value
            t = self.value(t)
            if t is None:
                return None
        found, value = self.member_value(t, name)
        if found:
            return value
        extended = self.extended(t, name, env)
        return extended[0] if extended is not None else None

    def e_lambda(self, e, env, wanted) -> tuple | None:
        """A lambda whose place declares `wanted`, a function's type."""
        _, parameters, body, label = e
        names, types = {}, ()
        if wanted is not None and wanted[0] == "function":
            if wanted[1] is not None:
                env = Env(env, "this", self.value(wanted[1]), label)
            types = wanted[2]
        elif wanted is None or wanted[0] != "outside":
            env = Env(env, "unknown")
        else:
            env = Env(env, "outside")
        if parameters is None and len(types) == 1:
            names["it"] = types[0]
        elif parameters is None and not (wanted and wanted[0] == "function"):
            names["it"] = None
        for i, (name, written) in enumerate(parameters or ()):
            t = types[i] if i < len(types) else None
            if name is None:
                self.several(written, t, names, env)
            else:
                names[name] = self.type(written, env) or t
        if parameters and not types:
            types = tuple(names[name] if name is not None else None for name, _ in parameters)
        found = self.value(self.statements(body, Env(env, "variables", names)))
        return "function", wanted[1] if wanted is not None and wanted[0] == "function" else None, types, found

    # The calls

    def arguments(self, arguments: tuple, env: Env) -> list:
        """A call's arguments: (name, expression, type), a lambda's left for its parameter's type."""
        given = []
        for name, e, spread in arguments:
            t = None if e is None or e[0] == "lambda" else self.expression(e, env)
            given.append((name, e, self.element(self.value(t)) if spread else t))
        return given

    def outcome(self, found: Outcome, given: list, env: Env, away: bool = False) -> tuple | None:
        """A settled call's lambdas run, each with its parameter's type, and its result; `away`, a library's."""
        lambdas = [(i, e) for i, (_, e, _) in enumerate(given) if e is not None and e[0] == "lambda"]
        if not found.pool:
            for i, e in lambdas:
                self.expression(e, env, found.parameters[i] if i < len(found.parameters) else AWAY if away else None)
            return found.value
        first = found.pool[0]
        m = first.callable
        owner = m.cls if m.built else m
        bound = dict(first.bound)
        several = len(self.nodes(found.pool)) > 1
        for i, e in lambdas:
            wanted = first.parameters[i]
            if several and any(self.receiver(a.parameters[i]) != self.receiver(wanted) for a in found.pool[1:]):
                wanted = None
            place = self.closed(self.put(wanted, bound), owner)
            if m.function is None or wanted is not None and wanted[0] == "class":
                place = "function", None, (None,), None  # a Java method's, a `fun interface`: no receiver
                if e[1] is None or len(e[1]) != 1:
                    place = "function", None, (None,) * len(e[1] or ()), None
            elif wanted is not None and wanted[0] == "variable" and (place is None or place[0] != "function"):
                place = "function", None, (), None
            result = self.expression(e, env, place)
            if wanted is not None and result is not None:
                if wanted[0] == "function" and wanted[3] is not None and result[3] is not None:
                    self.fits(wanted[3], result[3], bound, owner)
                elif wanted[0] == "variable" and bound.get(wanted) is None:
                    bound[wanted] = result
        results = [self.put(self.result(a.callable), bound if a is first else a.bound) for a in found.pool]
        if any(r != results[0] for r in results[1:]) and several:
            return None
        return self.closed(results[0], owner)

    @staticmethod
    def receiver(t: tuple | None) -> tuple | None:
        return t[1] if t is not None and t[0] == "function" else None

    def closed(self, t: tuple | None, owner) -> tuple | None:
        """A result whose own type parameters nothing gave: unknown."""
        if t is None:
            return None
        if t[0] == "variable" and t[2] is owner:
            return None
        if t[0] == "class" and t[2]:
            return "class", t[1], tuple(self.closed(a, owner) for a in t[2])
        if t[0] == "function":
            return "function", t[1] and (self.closed(t[1], owner) or UNREAD), tuple(self.closed(p, owner) for p in t[2]), \
                self.closed(t[3], owner)
        return t

    def e_call(self, e, env, wanted) -> tuple | None:
        _, callee, generics, arguments, site = e
        source, doubt = self.source(env), False
        explicit = tuple(self.type(g, env) for g in generics)
        if callee is not None and callee[0] == "name":
            given = self.arguments(arguments, env)
            found, away = self.bare(callee[1], given, explicit, env, source), True
        elif callee is not None and callee[0] == "get":
            self.doubt = False
            t = self.expression(callee[1], env)
            doubt = self.doubt
            given = self.arguments(arguments, env)
            found, away = self.on(t, callee[1], callee[2], given, explicit, env, source), t is not None
            if doubt and found.verdict == "ours":
                found = found._replace(verdict="ours?")
        else:
            t = self.value(self.expression(callee, env))
            given = self.arguments(arguments, env)
            found, away = self.invoked(t, given, source) or Outcome([], "external"), False
        self.settle(source, site, found)
        result = self.outcome(found, given, env, away and found.verdict == "external")
        self.doubt = doubt  # its arguments' and its lambdas' are their own
        return result

    def on(self, t: tuple | None, receiver: tuple, name: str, given: list, explicit: tuple, env: Env,
           source: Source) -> Outcome:
        """`x.f(..)`, by what `x` is."""
        if t is None:
            if receiver[0] == "name" and receiver[1][:1].isupper() and not any(self.levels(receiver[1], source)) and (
                    self.type(("type", receiver[1], ()), env) or AWAY[1:])[0] == "outside" and \
                    not self.scoped(receiver[1], env)[0]:
                return Outcome([], "external")  # `Thread.sleep(..)`: a library's class nothing imports
            return self.guessed(name, given, explicit, env, source)
        if t[0] == "package":
            level = self.in_package(t[1], name, source)
            applied = [a for x in level for m in self.callee(x) if (a := self.apply(m, None, {}, given, explicit))]
            return self.settled(applied, source) if applied else Outcome([], "external")
        if t[0] == "static":
            found = self.constructed(self.statics(t[1], name), given, explicit, source)
            if found is not None:
                return found
            if name in ("valueOf", "values") and t[1].kind == "enum":
                return Outcome([], "external", [], t[1].own if name == "valueOf" else self.array(t[1].own))
            t = self.value(t)
            if t is None:
                return Outcome([], "external")
        if t[0] == "outside" and receiver[0] == "name" and receiver[1][:1].isupper():
            return Outcome([], "external")  # a library's class's own function
        return self.sent(t, name, given, explicit, env, source) or Outcome([], "external")

    def constructed(self, level: list, given: list, explicit: tuple, source: Source) -> Outcome | None:
        """What a call of a name reaches among what the name is at one level: a function, a class's constructor, else
        its companion's or its object's `invoke`, a value's."""
        applied = [a for x in level for m in self.callee(x)
                   if self.visible(m, source) and (m.function is None or m.function.receiver is None)
                   and (a := self.apply(m, None, {}, given, explicit)) is not None]
        if applied:
            return self.settled(applied, source)
        for x in level:
            t = self.value(("static", x)) if isinstance(x, Class) else self.of(x) if isinstance(x, Value) and \
                x.property.receiver is None else None
            if t is not None and (found := self.invoked(t, given, source)) is not None:
                return found
        return None

    def partly(self, t: tuple) -> bool:
        """Whether a type has members the reader does not read: a library's, or an heir of one."""
        if t[0] == "both":
            return any(self.partly(one) for one in t[1:] if one is not None)
        return t[0] == "outside" and t[1] not in SPARE or t[0] == "class" and any(
            one is None or one[0] == "outside" and one[1] not in SPARE for one in self.climb(t)[1])

    def bare(self, name: str, given: list, explicit: tuple, env: Env, source: Source) -> Outcome:
        """`f(..)`: a local, then a member of or an extension on each implicit receiver, the innermost first, then what
        the file sees."""
        unsure = unread = past = False
        tested = None

        def seen(found: Outcome) -> Outcome:
            return found._replace(verdict="ours?") if (unsure or past) and found.verdict == "ours" else found

        for one in env.up():  # a local first, whatever receivers are nearer
            if one.kind == "variables" and name in one.data:
                t, found = one.data[name], None
                if t is not None and t[0] == "local":
                    if t[1].function.receiver is None:
                        applied = self.apply(t[1], None, {}, given, explicit)
                        found = Outcome([], "external", [applied] if applied else [])
                elif t is not None and t[0] == "static":
                    found = self.constructed([t[1]], given, explicit, source)
                elif t is not None:
                    found = self.invoked(t, given, source)
                else:
                    unsure = True
                if found is not None:
                    return found
        for one in env.up():
            found = None
            if one.kind == "narrow":
                tested = tested or one.data.get("this")
            elif one.kind in ("class", "this"):
                t = self.narrowed(one.data, tested) if tested else one.data
                tested = None
                if t is None:
                    unsure = unread = True
                    continue
                found = self.sent(t, name, given, explicit, env, source)
                level = self.statics(one.data[1], name) if found is None and one.kind == "class" else []
                if level:
                    found = self.constructed(level, given, explicit, source)
                # a member of a library's type may take what lies farther, but a capitalised one: a class's
                past = past or found is None and (not name[:1].isupper() and self.partly(t) or self.untyped(level)
                                                  or self.member_value(t, name) == (True, None))
            elif one.kind == "static":
                level = self.statics(one.data, name)
                found = self.constructed(level, given, explicit, source)
                past = past or found is None and self.untyped(level)
            elif one.kind == "unknown":
                unsure = unread = True
            elif one.kind == "outside":
                unsure = True
            if found is not None:
                return seen(found)
        for level in self.levels(name, source):
            found = self.constructed([x for x in level if x is not AWAY and not isinstance(x, tuple)], given, explicit,
                                     source)
            if found is not None:
                return seen(found)
            past = past or self.untyped(level)
            if AWAY in level:
                path = source.file.imports[name][0]
                return Outcome([], "external", [], ("outside", path) if name[:1].isupper() else None)
        if name[:1].isupper() and (t := self.type(("type", name, ()), source.env)) is not None:  # a type alias
            found = self.constructed([t[1]], given, explicit, source) if t[0] == "class" else None
            return seen(found) if found is not None else Outcome([], "external", [], t)
        if unread:
            return self.guessed(name, given, explicit, env, source)
        if unsure:  # a library's lambda, whose receiver an extension of the host may take
            applied = [a for level in self.extensions(name, env, source) for m, g in level if m is not AWAY and
                       (a := self.apply(m, AWAY, g, given, explicit)) is not None]
            if applied:
                return self.settled(applied, source, False)
        return Outcome([], "external", [], ("outside", name) if name[:1].isupper() else None)

    def guessed(self, name: str, given: list, explicit: tuple, env: Env, source: Source) -> Outcome:
        """A name sent on a value of an unknown type: the one the file may see, by name."""
        if name[:1].isupper():
            return Outcome([], "external")
        applied, away = [], False
        for level in self.extensions(name, env, source):
            applied += [a for m, g in level if m is not AWAY and (a := self.apply(m, None, g, given, explicit)) is not None]
            away = away or any(m is AWAY for m, _ in level)
        host = [a for a in applied if not a.callable.source.library]
        if away and not host:
            return Outcome([], "external")
        members = [a for m in self.members.get(name, ()) if self.visible(m, source) and
                   source.sees <= m.source.declares and
                   (a := self.apply(m, None, {}, given, explicit)) is not None]
        if len(host) < len(applied) or name in generic.JVM.common and not host:
            return Outcome([], "common" if host or members else "external")
        tops = [m.callable.cls for m in members if m.callable.cls is not None]
        if len(members) > 1:  # a declaration the others override
            top = [c for c in tops if all(c.path in {k.path for k in self.lineage(o)} for o in tops)]
            members = [m for m in members if m.callable.cls in top] or members
        found = host + members
        return self.settled([a._replace(receiver=MAYBE) for a in found], source, False) if found else \
            Outcome([], "external")


def resolve(project, files: list) -> callable:
    """`generic.contribute`'s `resolve` for the JVM family: a Java file's calls by the Java reader, a Kotlin file's here."""
    tables = java.tables(project, files) if any(rel.endswith(".java") for rel, *_ in files) else None
    if not any(rel.endswith(".kt") for rel, *_ in files):
        return tables.settle if tables else None
    limit = sys.getrecursionlimit()
    sys.setrecursionlimit(max(limit, DEEP))
    try:
        resolver = Resolver(project, files, tables)
        resolver.resolve()
    finally:
        sys.setrecursionlimit(limit)

    # T-0139: the names only functions and extensions of a file bear, static methods of its class (`FooKt`) to Java
    static = {name for (_, name), group in resolver.functions.items() if any(not f.source.library for f in group)
              } - resolver.members.keys() - resolver.inner

    def settle(rel: str, u: generic.Use) -> tuple[list[str], str] | None:
        if not rel.endswith(".kt"):
            found = tables.settle(rel, u) if tables else None
            if found is None and u.kind == "send" and u.name in static and not CLASS_PATH.fullmatch(u.text):
                return [], "external"  # on a value, `x.getValue().f()`: never one of them
            return found
        return resolver.sites.get(rel, {}).get((u.line, u.name, u.text))

    return settle


contribute = functools.partial(generic.contribute, generic.JVM, resolve=resolve)

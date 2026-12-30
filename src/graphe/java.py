"""The Java reader (T-0180, ADR 0003's dedicated reader on guava's proof): the JVM family's nodes and links as the
generic reader makes them (`generic.JVM`, Java and Kotlin one entry, T-0042), and, before the name decides, a Java
call settled for sure by Java's own scopes (`tables`):

- a bare call `f()` or `this.f()` by the nearest class that has `f`: the enclosing class, up its chain of host classes
  (`extends`, then `implements`), then its outer classes, then the file's static imports (single, then on demand). A
  chain that reaches a class outside the host (junit's `TestCase`) before any `f`, and no host class has it after:
  `external`, never a namesake by name. `super.f()` from the superclass;
- `C.f()` by the class `C` names: the file's own classes and their nested ones, its single-type imports, its package's
  classes, its on-demand imports, a whole path (`a.b.C`); `f` on `C` or up its chain. A class outside the host (an
  import of a package the host does not declare, `java.lang`'s `Math`) is `external`;
- a class path declared in several files (guava's `android/` and root trees, T-0180) is the caller's nearest: the one
  that shares the longest folder with the caller's file, else the shortest source root (its folder less its package's
  folders); a tie settles nothing;
- a send on a value `x.f()` by its type (T-0181, `_read`): the declared type of a local (by its block), a parameter, a
  field (its class's or one up its chain of host classes, then an outer class's), `this.x`; a call's declared return
  type, chains of them, a builder's self type `B` (`B extends Builder<B>` in `Builder`) the receiver's; `new C()`, a
  cast, a string, a static field `C.X`; read from the tree over processes past the generic reader's threshold (ADR 0005).
  `f` on that type or up its chain, a Kotlin class's too (moshi's Java calls to its Kotlin); a host type without `f`
  (a Kotlin property's getter, `reader.getPath()`) or a type outside the host (the JDK's `String`, a library's) is
  `external`, never a namesake by name (T-0139).

Anything else (a name it cannot resolve: a Kotlin file's class `FooKt` or its `@file:JvmName`, a file that does not
parse; a value of a type parameter, of an implicit lambda parameter or of an enhanced `for`'s `var`, a method's result
from outside the host or of a type parameter) is left to the generic reader's name, as before. A class's member
classes it inherits from the host shadow the imports and the package, as Java's; a bare call to `Object`'s method
(`toString()`) no host class up the innermost class's chain declares is `external`, never an outer class's.
shortcut: an upper-case name without a lower-case letter that is no field the reader knows (`INSTANCE.f()`, `URL.f()`)
is taken for a variable of unknown type; a class's name (`Graph.f()`) for no field a library's class up the chain or a
static import may bring; a field a local or anonymous class inherits does not hide a local of the enclosing method; to
read the libraries' fields if a host's calls suffer.
shortcut: a value's type is its declared one, its generic arguments dropped: `list.get(0).f()` and a field of a type
parameter (`E value`) are left to the name, and an overloaded group whose declarations return different types gives no
type; a bare call's self type `B` is unread (its method may be an outer class's); to read the type arguments, the
overload's arguments and the class a bare call's method is found from if a host's chains suffer.
shortcut: a switch's pattern (`case Foo f ->`) and a record pattern bind nothing the reader reads, so a field of that
name may be taken for them; to read them if a host's calls suffer.
shortcut: the chain is walked by name, not by signature, so `f(int)` of a subclass hides `f()` of its base; and what the
generic reader keeps no node for is taken as absent (a `native` method, an enum's `name()`, a record's accessors), a
static method of an interface as inherited; to compare the arguments and read the modifiers if a host's calls up a
chain go to the wrong class.
shortcut: a name a file imports statically one by one wins over a class outside the host up the chain, which may declare
it too (guava's tests extend junit's `TestCase`); to read the JDK's and the libraries' members if a host's calls are
misled.
shortcut: a Kotlin class's static members (a companion's, `C.f()`) are left to the name, its methods' return types and
its fields unread (a chain through one left to the name), an extension in its file taken for a member, and a member
class inherited from outside the host is not looked for; to read them if a host's Java calls to its Kotlin suffer.
shortcut: a class generated at build time, absent from the repository (protobuf's test messages), is one outside the
host, so a send on it to a method it inherits from the host is `external` (19 on protobuf), and a chain through one is
left to the name (`container.getValue().f()`), but never to a function or an extension of a Kotlin file, a static
method to Java (T-0139, `kotlin.resolve`); to read the build's generated sources if a host's suffer.
shortcut: a Kotlin class whose file does not parse is taken for one outside the host (moshi's `JsonReader.kt`), so a
send on it is `external`; to add its file's name to the host's, as a Java file's, if a host's calls to it suffer.
shortcut: an anonymous class's type is its last name (`new Outer.Inner() {..}` resolved as `Inner`), and two anonymous
bodies of one type in a class are one (the generic reader's, T-0103), their methods shared; to number them if a host's
calls from one go to the other.
shortcut: the nearest of several declarations of a class path is a guess on the folders, so a host whose twins are not
flavours of one code (two unrelated `p.C` in two modules) may link to the wrong one; to read the build's modules if a
host's do.
shortcut: only calls are settled: the JVM data captures no method reference `C::f` nor a field `C.f`, so they stay
unlinked as before; to capture them if a host's callers miss them.
shortcut: the imports are read by a pattern before the file's first `{`, so a `{` in a leading comment hides them (the
names then left to the name or `external`); and a cycle of `extends`, which Java rejects, leaves its walks' results
cached half way; to read the imports from the tree if a host's are misread.
"""
from __future__ import annotations

import functools
import os
import re
from concurrent.futures import ProcessPoolExecutor
from typing import NamedTuple

import tree_sitter

from graphe import generic

OUTSIDE, NONE = "outside", "none"  # a walk's: maybe a class outside the host's; certainly no host class's
IMPORT = re.compile(rb"(?m)^\s*import\s+(static\s+)?([\w$.\s]+?)\s*(\.\s*\*)?\s*;")
QUALIFIER = re.compile(r"[A-Za-z_$][\w$]*(?:\.[A-Za-z_$][\w$]*)*")
CONSTANT = re.compile(r"[A-Z0-9_$]+")  # `INSTANCE`: a variable, by Java's naming
# `Object`'s methods: every class has them, so a bare call to one is its innermost class's
OBJECT = frozenset({"equals", "hashCode", "toString", "getClass", "notify", "notifyAll", "wait", "clone", "finalize"})
JVM_NAME = re.compile(rb"@file:JvmName\(\s*\"(\w+)\"\s*\)")


class Class(NamedTuple):
    rel: str
    whole: str  # `Outer.Inner`, as the generic reader names it
    package: str
    java: bool
    anonymous: bool  # Java's `new X() { .. }`, named `Enclosing.X` (T-0103)


class Imports(NamedTuple):
    single: dict[str, str]  # a name -> the path it imports
    demand: list[str]  # `a.b.*`'s `a.b`
    static: dict[str, list[str]]  # a member's name -> the class paths that import it
    static_demand: list[str]  # `import static a.b.C.*`'s `a.b.C`


def _imports(source: bytes) -> Imports:
    single, demand, static, static_demand = {}, [], {}, []
    for m in IMPORT.finditer(source.split(b"{", 1)[0]):  # before the first class's body
        path = re.sub(r"\s+", "", m[2].decode("utf-8", "replace"))
        if m[1] and m[3]:
            static_demand.append(path)
        elif m[1]:
            cls, _, member = path.rpartition(".")
            static.setdefault(member, []).append(cls)
        elif m[3]:
            demand.append(path)
        else:
            single[path.rsplit(".", 1)[-1]] = path
    return Imports(single, demand, static, static_demand)


PARSER = tree_sitter.Parser(generic.JAVA.grammars[".java"][0])
# the nodes `_read` looks at, the others never reached from Python: a class, a scope, a declaration, a send
EVENTS = tree_sitter.Query(generic.JAVA.grammars[".java"][0], """
[(class_declaration) (interface_declaration) (enum_declaration) (record_declaration) (local_variable_declaration)
 (resource) (catch_formal_parameter) (instanceof_expression) (block) (switch_block) (for_statement)
 (enhanced_for_statement) (catch_clause) (try_with_resources_statement) (lambda_expression) (method_declaration)
 (constructor_declaration) (compact_constructor_declaration)] @node
(object_creation_expression (class_body) @node)
(method_invocation object: (_)) @node
""")
TYPES = {"class_declaration", "interface_declaration", "enum_declaration", "record_declaration"}
SCOPED = {"block", "switch_block", "for_statement", "enhanced_for_statement", "catch_clause",
          "try_with_resources_statement", "lambda_expression", "method_declaration", "constructor_declaration",
          "compact_constructor_declaration"}
PRIMITIVE = {"array_type", "integral_type", "floating_point_type", "boolean_type", "void_type"}
LITERAL = {"string_literal", "text_block", "class_literal"}  # a `String`, a `Class`: outside the host
SELF = ("self",)  # a builder's self type `B` (`B extends Builder<B>`): the receiver's type


class Read(NamedTuple):
    """T-0181: what a Java file tells of its values' types, each an expression (`Expr`) evaluated once the host's
    classes are known: ("type", rel, class, text) a type as written in a class, ("class", rel, class), ("outside",),
    ("this", rel, class), ("name", rel, class, x) a name no local binds (a field, else a class), ("get", e, x) a field
    of `e`, ("call", rel, class, e or None, q, f) the result of `e.f()` (`q` the text of `e`) or of `f()`, SELF, or
    None (unknown)."""
    fields: dict[str, dict[str, tuple | None]]  # a class's whole name -> its fields' types
    returns: dict[tuple[str, str], list]  # (kind, `C.f`) -> each declaration's return type
    sends: dict[tuple[int, str, str], tuple | None]  # a send's (line, name, text, as a `Use`'s) -> its receiver


def _text(node) -> str:
    return node.text.decode("utf-8", "replace")


def _read(rel: str, source: bytes) -> Read:
    """T-0181: a Java file's fields, return types and the receiver of each send, its locals read by their block.
    Its classes are named as the generic reader names them: `Outer.Inner`, an anonymous one `Enclosing.X` (T-0103)."""
    fields, returns, sends = {}, {}, {}
    classes, scopes, parameters = [], [], []  # the open classes; locals (a dict) or a class (its name); type names

    def typed(node, returning: bool = False) -> tuple | None:
        """A declared type: a class's text, ("outside",) for a primitive or an array, None for a type parameter."""
        while node is not None and node.type in ("annotated_type", "generic_type"):
            node = node.named_children[-1 if node.type == "annotated_type" else 0]
        if node is None or node.type in PRIMITIVE:
            return ("outside",) if node is not None else None
        if node.type not in ("type_identifier", "scoped_type_identifier"):
            return None
        text = re.sub(r"\s+|@[\w.]+", "", _text(node))
        while "<" in text:
            text = re.sub(r"<[^<>]*>", "", text)
        first = text.split(".", 1)[0]
        for names, selves in reversed(parameters):
            if first in names:
                return SELF if returning and first in selves else None
        return None if text == "var" else ("type", rel, classes[-1], text)

    def lookup(name: str) -> tuple | None:
        for scope in reversed(scopes):
            if isinstance(scope, dict):
                if name in scope:
                    return scope[name]
            elif name in fields[scope]:  # a field the class inherits does not hide an enclosing local (below)
                return fields[scope][name]
        return ("name", rel, classes[-1], name)

    def value(node) -> tuple | None:
        """An expression's type, as an `Expr`."""
        t = node.type
        if t == "identifier":
            return lookup(_text(node))
        if t == "this":
            return ("this", rel, classes[-1])
        if t == "field_access":
            on = node.child_by_field_name("object")
            return None if on.type == "super" else ("get", value(on), _text(node.child_by_field_name("field")))
        if t == "method_invocation":
            on, name = node.child_by_field_name("object"), _text(node.child_by_field_name("name"))
            if on is None:
                return ("call", rel, classes[-1], None, None, name)
            return None if on.type == "super" else \
                ("call", rel, classes[-1], value(on), re.sub(r"\s+", "", _text(on)), name)
        if t in ("object_creation_expression", "cast_expression"):
            return typed(node.child_by_field_name("type"))
        if t == "parenthesized_expression" and node.named_children:
            return value(node.named_children[0])
        return ("outside",) if t in LITERAL else None

    def declare(name, type_node, initial=None) -> None:
        """A local: its declared type, `var`'s its initial value's."""
        scope = next((s for s in reversed(scopes) if isinstance(s, dict)), None)
        if scope is None or name is None:  # a pattern in a field's initializer: no local
            return
        var = type_node is not None and _text(type_node) == "var"
        scope[_text(name)] = (value(initial) if initial is not None else None) if var else typed(type_node)

    def own_parameters(node) -> tuple[set, set]:
        """A declaration's type parameters, and a class's self types: bound by the class itself, of themselves
        (`B extends Builder<B>` in `Builder`; not `T extends Comparable<? super T>`, a method's not at all)."""
        names, selves = set(), set()
        found = node.child_by_field_name("type_parameters") if node is not None else None
        owner = _text(node.child_by_field_name("name")) if node is not None and node.type in TYPES else None
        for p in found.named_children if found is not None else []:
            name = next((c for c in p.named_children if c.type in ("type_identifier", "identifier")), None)
            if name is not None:
                names.add(_text(name))
                bound = re.sub(r"\s+|@[\w.]+", "", _text(p)).partition("extends")[2]
                if owner and re.fullmatch(rf"(?:[\w$]+\.)*{re.escape(owner)}<(?:.*,)?{re.escape(_text(name))}(?:,.*)?>",
                                          bound.split("&", 1)[0]):
                    selves.add(_text(name))
        return names, selves

    def enter(whole: str, node, body) -> list:
        """A class entered: its fields read at once (a method may use one declared below it); its exits."""
        classes.append(whole)
        scopes.append(whole)
        parameters.append(own_parameters(node))
        own = fields.setdefault(whole, {})
        members = list(body.named_children) if body is not None else []
        members += [m for b in members if b.type == "enum_body_declarations" for m in b.named_children]
        for m in members:
            if m.type in ("field_declaration", "constant_declaration"):
                for d in m.children_by_field_name("declarator"):
                    own[_text(d.child_by_field_name("name"))] = typed(m.child_by_field_name("type"))
            elif m.type == "enum_constant":
                own[_text(m.child_by_field_name("name"))] = ("class", rel, whole)
        if node is not None and node.type == "record_declaration":
            for p in node.child_by_field_name("parameters").named_children:
                if p.type == "formal_parameter":
                    own[_text(p.child_by_field_name("name"))] = typed(p.child_by_field_name("type"))
        return [classes.pop, scopes.pop, parameters.pop]

    def parameters_of(node) -> None:
        found = node.child_by_field_name("parameters")
        if found is None:
            return
        if found.type == "identifier":  # `x -> ..`: its type unread
            scopes[-1][_text(found)] = None
        for p in found.named_children:
            if p.type == "identifier":  # `(x, y) -> ..`
                scopes[-1][_text(p)] = None
            elif p.type == "formal_parameter":
                declare(p.child_by_field_name("name"), p.child_by_field_name("type"))
            elif p.type == "spread_parameter":
                d = next((c for c in p.named_children if c.type == "variable_declarator"), None)
                if d is not None:
                    scopes[-1][_text(d.child_by_field_name("name"))] = ("outside",)  # an array

    source = generic.JAVA.erased.sub(lambda m: b" " * len(m[0]), source)
    found = tree_sitter.QueryCursor(EVENTS).captures(PARSER.parse(source).root_node).get("node", [])
    pending = []  # the exits of the nodes entered: (their end, an exit), the innermost last
    for node in sorted(found, key=lambda n: (n.start_byte, -n.end_byte)):  # an outer node before an inner one
        while pending and pending[-1][0] <= node.start_byte:
            pending.pop()[1]()
        t, exits = node.type, []
        if t in TYPES and node.child_by_field_name("name") is not None:
            name = _text(node.child_by_field_name("name"))
            exits += enter(f"{classes[-1]}.{name}" if classes else name, node, node.child_by_field_name("body"))
        elif t == "class_body" and node.parent.type == "object_creation_expression" and classes:
            written = _text(node.parent.child_by_field_name("type"))
            exits += enter(f"{classes[-1]}.{re.sub(r'<.*', '', written).rsplit('.', 1)[-1].strip()}", None, node)
        elif t in SCOPED:
            if t in ("method_declaration", "constructor_declaration", "compact_constructor_declaration"):
                parameters.append(own_parameters(node))
                exits.append(parameters.pop)
                if t == "method_declaration" and classes:
                    kind = "method" if node.child_by_field_name("body") is not None else "abstract"
                    returns.setdefault((kind, f"{classes[-1]}.{_text(node.child_by_field_name('name'))}"),
                                       []).append(typed(node.child_by_field_name("type"), returning=True))
            scopes.append({})
            exits.append(scopes.pop)
            if t in ("method_declaration", "constructor_declaration", "lambda_expression"):
                parameters_of(node)
        elif not classes:
            pass
        elif t == "local_variable_declaration":
            for d in node.children_by_field_name("declarator"):
                declare(d.child_by_field_name("name"), node.child_by_field_name("type"), d.child_by_field_name("value"))
        elif t == "resource" and node.child_by_field_name("name") is not None:
            declare(node.child_by_field_name("name"), node.child_by_field_name("type"), node.child_by_field_name("value"))
        elif t == "catch_formal_parameter":
            caught = next((c for c in node.named_children if c.type == "catch_type"), None)
            one = caught.named_children[0] if caught is not None and len(caught.named_children) == 1 else None
            declare(node.child_by_field_name("name"), one)
        elif t == "instanceof_expression" and node.child_by_field_name("name") is not None:
            declare(node.child_by_field_name("name"), node.child_by_field_name("right"))
        if t == "enhanced_for_statement" and classes:
            declare(node.child_by_field_name("name"), node.child_by_field_name("type"))
        if t == "method_invocation" and classes and (on := node.child_by_field_name("object")) is not None:
            name = node.child_by_field_name("name")
            key = (name.start_point[0] + 1, _text(name),
                   re.sub(r"\s+", "", source[node.start_byte:name.end_byte].decode("utf-8", "replace"))[:generic.TEXT])
            receiver = value(on)
            sends[key] = receiver if sends.get(key, receiver) == receiver else None  # two of one key: unknown
        pending += [(node.end_byte, e) for e in exits]
    return Read(fields, returns, sends)


def _read_file(root, rel: str) -> Read:
    return _read(rel, (root / rel).read_bytes())


@functools.cache
def _enclosing(whole: str) -> list[str]:
    """`A.B.C`, `A.B`, `A`: a class and its outer classes, innermost first."""
    parts = whole.split(".")
    return [".".join(parts[:i]) for i in range(len(parts), 0, -1)]


def _class_of(owner: generic.Definition | None) -> str | None:
    """The class a use is made in: a class's body, a method's or an overload's class; None at a file's top."""
    if owner is None:
        return None
    if owner.kind == "class":
        return owner.name
    if owner.kind in ("method", "abstract") or owner.kind == "overload" and owner.of in ("method", "abstract"):
        return generic._class_name(owner.name)
    return None


class Tables(NamedTuple):
    """What the Java reader knows of the family's files, and the Kotlin reader asks it (T-0141)."""
    settle: callable  # settles a Java call or send for sure, or leaves it (None)
    classes: dict[tuple[str, str], Class]  # (rel, `C`)
    methods: dict[tuple[str, str], dict[str, list[tuple[str, bool]]]]  # a class's methods by name: (id, abstract)
    returned: dict[str, set]  # a method's id -> its declarations' return types, each an `Expr`
    supertypes: callable  # (rel, `C`) -> its supertypes: (its `extends`, its `implements`)
    evaluate: callable  # an `Expr`'s type


def tables(project, files: list) -> Tables:
    """The tables of the family's files read, for `generic.contribute`'s `resolve` (the Kotlin reader's)."""
    classes: dict[tuple[str, str], Class] = {}
    by_path: dict[str, list[Class]] = {}
    methods: dict[tuple[str, str], dict[str, list[tuple[str, bool]]]] = {}  # its methods by name: (id, abstract)
    bases: dict[tuple[str, str], list[tuple[str, bool]]] = {}  # a class's supertypes as written: (text, `extends`)
    packages, imports = set(), {}
    ids: dict[tuple[str, str, str], str] = {}  # (rel, kind, `C.f`) -> a method's id
    rels = [rel for rel, *_ in files if rel.endswith(".java")]
    # T-0181: the receivers read over processes past the generic reader's threshold (ADR 0005), as it reads the files
    if sum((project.root / rel).stat().st_size for rel in rels) >= generic.SPLIT_BYTES:
        with ProcessPoolExecutor(min(generic.SPLIT_WORKERS, os.cpu_count() or 1)) as pool:
            reads = dict(zip(rels, pool.map(_read_file, [project.root] * len(rels), rels, chunksize=32), strict=True))
    else:
        reads = {rel: _read_file(project.root, rel) for rel in rels}
    for rel, _, held, uses in files:
        package = next((u.text for u in uses if u.kind == "package"), "")
        packages.add(package)
        java = rel.endswith(".java")
        if java:
            imports[rel] = _imports((project.root / rel).read_bytes())
        else:  # T-0181: a Kotlin class's supertypes, through its imports (the generic reader's, T-0140)
            imports[rel] = Imports({u.name: u.text for u in uses if u.kind == "import" and u.name != "*"},
                                   [u.text for u in uses if u.kind == "import" and u.name == "*"], {}, [])
            for u in uses:
                if u.kind == "reference" and u.heir:
                    bases.setdefault((rel, u.heir), []).append((u.text, True))
        for d, i in held.items():
            if d.kind == "class":
                c = Class(rel, d.name, package, java, d.outside)
                classes[rel, d.name] = c
                if not c.anonymous:
                    by_path.setdefault(f"{package}.{d.name}" if package else d.name, []).append(c)
                else:  # its type, named by its last name in its enclosing class
                    bases[rel, d.name] = [(d.name.rsplit(".", 1)[-1], True)]
            elif d.kind in ("method", "abstract") and not d.local:
                cls, name = d.name.rsplit(".", 1)
                methods.setdefault((rel, cls), {}).setdefault(name, []).append((i, d.kind == "abstract"))
                ids[rel, d.kind, d.name] = i
        for u in uses:
            if u.kind == "reference" and u.heir and (m := re.match(r"extends|implements", u.text)):
                written = re.search(r"[\w$.]*$", u.text[m.end():].rsplit(",", 1)[-1])[0]
                bases.setdefault((rel, u.heir), []).append((written, m[0] == "extends"))
    # the host's class names, no outside class's: a file's that does not parse too (guava's `Preconditions.java`, until
    # T-0195), and a Kotlin file's class renamed by `@file:JvmName` (moshi's `MoshiTesting`), its `FooKt` aside (`type_of`)
    named = {c.whole.rsplit(".", 1)[-1] for c in classes.values() if not c.anonymous} | \
        {p.stem for p in project.files(".java")} | \
        {m[1].decode() for rel, *_ in files if rel.endswith(".kt")
         for m in JVM_NAME.finditer((project.root / rel).read_bytes().split(b"\npackage", 1)[0])}
    roots = {p.split(".", 1)[0] for p in packages if p}  # a whole path's first name: `com` of `com.google`
    # T-0181: a class's fields, a method's return types (an overloaded group's, each declaration's), a send's receiver
    fields = {(rel, whole): own for rel, r in reads.items() for whole, own in r.fields.items()}
    returned: dict[str, set] = {}
    for rel, r in reads.items():
        for (kind, name), types in r.returns.items():
            if (i := ids.get((rel, kind, name))) is not None:
                returned.setdefault(i, set()).update(types)
    receivers = {(rel, *key): e for rel, r in reads.items() for key, e in r.sends.items()}

    def hosted(path: str) -> bool:
        """Whether a path is in a package of the host: a class of it the reader does not know is no outside one."""
        parts = path.split(".")
        return any(".".join(parts[:i]) in packages for i in range(1, len(parts)))

    def nearest(rel: str, candidates: list[Class]) -> Class | None:
        """A class path's declaration nearest the caller (above); None on a tie."""
        candidates = list(dict.fromkeys(candidates))
        if len(candidates) == 1:
            return candidates[0]
        folders = rel.split("/")[:-1]

        def shared(c: Class) -> int:  # the folders it shares with the caller's, from the root
            return len(os.path.commonprefix([folders, c.rel.split("/")[:-1]]))

        def root(c: Class) -> int:
            return len(c.rel.split("/")) - 1 - (len(c.package.split(".")) if c.package else 0)

        for key in (lambda c: -shared(c), root):
            best = min(map(key, candidates))
            candidates = [c for c in candidates if key(c) == best]
            if len(candidates) == 1:
                return candidates[0]
        return None

    resolving = set()  # the types being resolved: a cycle of nested supertypes stops

    def inherited(key: tuple[str, str], name: str, seen: set) -> Class | None:
        """A member class `name` a class inherits: one nested in a host class up its chain."""
        for c in (c for level in supertypes(key) for c in level if isinstance(c, Class) and c not in seen):
            seen.add(c)
            n = classes.get((c.rel, f"{c.whole}.{name}"))
            if n is None or n.anonymous:
                n = inherited((c.rel, c.whole), name, seen)
            if n is not None:
                return n
        return None

    # T-0181: what a cycle cut (`resolving`) returns depends on the type left half resolved, so neither a type nor a
    # class's supertypes computed under the cut are kept (guava's `ForwardingNavigableSet`, its `NavigableSet` lost
    # when a return type of that name was read first); a type's own cycle settles it
    cuts, known, known_above = [], {}, {}

    def type_of(rel: str, context: str, text: str) -> list[Class] | str | None:
        """The classes a type's text names in a file's class `context`, OUTSIDE, or None (unknown): by Java's scopes,
        each enclosing class's member classes (its own, then those it inherits from the host), the file's classes, its
        single-type imports, its package, its on-demand imports."""
        key = (rel, context, text)
        if key in known:
            return known[key]
        if key in resolving:
            cuts.append(key)
            return None
        resolving.add(key)
        start = len(cuts)
        try:
            found = located(rel, context, text)
        finally:
            resolving.discard(key)
        cuts[start:] = [c for c in cuts[start:] if c != key]
        if len(cuts) == start:
            known[key] = found
        return found

    def located(rel: str, context: str, text: str) -> list[Class] | str | None:
        first, *rest = text.split(".")
        base = None
        for scope in [*_enclosing(context), ""]:  # the file's own classes, nested ones from the innermost
            c = classes.get((rel, f"{scope}.{first}" if scope else first))
            if c is None and scope and (rel, scope) in classes:
                c = inherited((rel, scope), first, set())
            if c is not None and not c.anonymous:
                base = [c]
                break
        own = imports.get(rel, Imports({}, [], {}, []))
        package = classes[rel, context].package if (rel, context) in classes else ""
        if base is None and first in own.single:
            path = own.single[first]
            base = by_path.get(path) or (None if hosted(path) else OUTSIDE)
            if base is None:  # a host class the reader does not know (a file that does not parse): it shadows the rest
                return None
        if base is None:
            base = by_path.get(f"{package}.{first}" if package else first)
        if base is None:
            found = [by_path[f"{p}.{first}"] for p in own.demand if f"{p}.{first}" in by_path]
            base = found[0] if len(found) == 1 else None
            if len(found) > 1:
                return None
        if base is None and first[:1].islower():  # a whole path: its longest prefix that is a class of the host
            parts = [first, *rest]
            for i in range(len(parts), 1, -1):
                if (path := ".".join(parts[:i])) in by_path:
                    base, rest = by_path[path], parts[i:]
                    break
        if base is None:
            # `java.lang`'s, or an outside package's on demand: no class of the host bears the name
            return OUTSIDE if first not in named and not first.endswith("Kt") and not first[:1].islower() else None
        if base == OUTSIDE:
            return OUTSIDE
        for name in rest:
            base = [n for c in base if (n := classes.get((c.rel, f"{c.whole}.{name}"))) and not n.anonymous]
            if not base:
                return None
        return base

    def supertypes(key: tuple[str, str]) -> tuple[list, list]:
        """A class's supertypes, resolved: (its `extends`, its `implements`), each a Class, OUTSIDE or None."""
        if key in known_above:
            return known_above[key]
        rel, whole = key
        context = whole.rsplit(".", 1)[0] if "." in whole else ""
        levels, start = ([], []), len(cuts)
        for text, extends in bases.get(key, []):
            t = type_of(rel, context, text) if context else type_of(rel, whole, text)
            levels[0 if extends else 1].append(nearest(rel, t) if isinstance(t, list) else t)
        if len(cuts) == start:
            known_above[key] = levels
        return levels

    walking = set()

    @functools.cache
    def walk(key: tuple[str, str], name: str, field: bool = False) -> tuple | str | None:
        """`name` on a class or up its chain: ("found", id), OUTSIDE, NONE, or None (unknown: a supertype unresolved,
        several at one level); a field's (T-0181): ("found", its type), a Kotlin class's unknown."""
        if field:
            if not classes[key].java:
                return None
            if name in (own := fields.get(key, {})):
                return "found", own[name]
        elif own := methods.get(key, {}).get(name):
            ids = {i for i, abstract in own if not abstract} or {i for i, _ in own}
            return ("found", next(iter(ids))) if len(ids) == 1 else None
        if key in walking:  # a cycle (`class A extends A`)
            return NONE
        walking.add(key)
        try:
            unknown = outside = False
            for level in supertypes(key):
                results = [walk((c.rel, c.whole), name, field) if isinstance(c, Class) else c for c in level]
                found = {r[1] for r in results if isinstance(r, tuple)}
                if found:
                    return ("found", found.pop()) if len(found) == 1 and not (unknown or outside) and \
                        None not in results and OUTSIDE not in results else None
                unknown |= None in results
                outside |= OUTSIDE in results
            return None if unknown else OUTSIDE if outside else NONE
        finally:
            walking.discard(key)

    def verdict(r) -> tuple[list[str], str] | None:
        if isinstance(r, tuple):
            return [r[1]], "ours"
        return ([], "external") if r in (OUTSIDE, NONE) else None

    def statically(rel: str, name: str) -> tuple | str | None:
        """`name` through the file's static imports: single ones, then on demand."""
        own = imports[rel]
        if name in own.static:
            paths = own.static[name]
            if len(paths) > 1:
                return None
            cands = by_path.get(paths[0])
            if not cands:
                return None if hosted(paths[0]) else OUTSIDE
            c = nearest(rel, cands)
            r = walk((c.rel, c.whole), name) if c else None
            return r if isinstance(r, tuple) else None  # a host class without it: a field, a file unread
        results = []
        for path in own.static_demand:
            cands = by_path.get(path)
            c = nearest(rel, cands) if cands else None
            results.append(walk((c.rel, c.whole), name) if c else None if cands or hosted(path) else OUTSIDE)
        found = {r[1] for r in results if isinstance(r, tuple)}
        if found:
            return ("found", found.pop()) if len(found) == 1 and None not in results and OUTSIDE not in results \
                else None
        return None if None in results else OUTSIDE if OUTSIDE in results else NONE

    @functools.cache
    def bare(rel: str, context: str, name: str) -> tuple[list[str], str] | None:
        """`f()`: the innermost class that has `f`, up its chain, then the static imports (above)."""
        unknown = outside = False
        for whole in _enclosing(context):
            if (rel, whole) not in classes:
                return None
            r = walk((rel, whole), name)
            if isinstance(r, tuple):
                return None if unknown or outside else verdict(r)
            if name in OBJECT and whole == context and r is not None:  # `toString()` in an inner class: its own
                return [], "external"
            unknown |= r is None
            outside |= r == OUTSIDE
        r = statically(rel, name)
        if isinstance(r, tuple):
            # shortcut: a name imported statically one by one beats a class outside the host up the chain, which may
            # declare it too (Java's member would win, the import then unused: guava's tests extend junit's
            # `TestCase`); to read the JDK's and the libraries' members if a host's calls are misled.
            return None if unknown or outside and name not in imports[rel].static else verdict(r)
        return None if unknown or r is None else ([], "external")

    def settle(rel: str, u: generic.Use) -> tuple[list[str], str] | None:
        if u.kind == "reference" or not rel.endswith(".java") or (context := _class_of(u.owner)) is None or (rel, context) not in classes:
            return None
        if u.kind == "call":
            return bare(rel, context, u.name)
        # a site's text is cut at 60 characters: a long chain's receiver is known by its type only
        q = u.text[:-len(u.name) - 1] if u.text.endswith(f".{u.name}") else None
        if q == "this":
            return verdict(walk((rel, context), u.name))
        if q == "super":
            above = supertypes((rel, context))[0]
            if len(above) != 1 or above[0] is None:
                return None
            return verdict(above[0] if above[0] == OUTSIDE else walk((above[0].rel, above[0].whole), u.name))
        t = received((rel, u.line, u.name, u.text))
        if t is not None and t[0] == "instance":  # T-0181: a value of a known type
            return ([], "external") if t[1] == OUTSIDE else verdict(walk((t[1].rel, t[1].whole), u.name))
        if q is None or not QUALIFIER.fullmatch(q):  # a class's name or path, else left to the name
            return None
        first = q.split(".", 1)[0]
        if first[:1].islower() and first not in roots or CONSTANT.fullmatch(first):
            return None
        return sent(rel, context, q, u.name)

    def received(key: tuple) -> tuple | None:
        """A send's receiver's type: ("instance", a Class or OUTSIDE), ("static", a Class), or None (unknown)."""
        return evaluate(receivers.get(key))

    @functools.cache
    def evaluate(e: tuple | None) -> tuple | None:
        """An `Expr`'s type (`Read`), as `received`'s."""
        if e is None or e == SELF:
            return None
        if e[0] == "outside":
            return "instance", OUTSIDE
        if e[0] in ("class", "this"):
            return ("instance", classes[e[1], e[2]]) if (e[1], e[2]) in classes else None
        if e[0] == "type":
            t = type_of(*e[1:])
            c = t if t == OUTSIDE else nearest(e[1], t) if t else None
            return ("instance", c) if c is not None else None
        if e[0] == "name":
            _, rel, context, name = e
            # a class's name by Java's naming (`Graph`), a variable's else: `INSTANCE`, `com` of a package's path
            variable = not name[:1].isupper() or CONSTANT.fullmatch(name)
            for whole in _enclosing(context):  # a field of the class or up its chain, then of an outer class
                if (rel, whole) not in classes:
                    return None
                r = walk((rel, whole), name, True)
                if isinstance(r, tuple):
                    return evaluate(r[1])
                if r is not NONE and variable:  # maybe a field of a class outside the host
                    return None
            # shortcut: a class's name is no field a class outside the host up the chain declares, nor one a static
            # import brings; to read the libraries' fields if a host's are named like classes.
            if variable:
                return None
            t = type_of(rel, context, name)
            c = nearest(rel, t) if isinstance(t, list) else None
            return ("static", c) if c is not None else None
        if e[0] == "get":  # `e.x`: a field of a value, a static field or a nested class of a class
            on = evaluate(e[1])
            if on is None or on[1] == OUTSIDE:
                return None
            r = walk((on[1].rel, on[1].whole), e[2], True)
            if isinstance(r, tuple):
                return evaluate(r[1])
            nested = classes.get((on[1].rel, f"{on[1].whole}.{e[2]}"))
            return ("static", nested) if on[0] == "static" and r is NONE and nested else None
        _, rel, context, on, q, name = e  # a call: its target's return type
        if on is None:
            # shortcut: a bare call's self type is unread (its method may be an outer class's, a static import's);
            # to give it the class the method was found from if a host's builders are called so.
            settled, receiver = bare(rel, context, name), None
        else:
            receiver = evaluate(on)
            if receiver is None or receiver[1] == OUTSIDE:  # a method outside the host: its type unread
                return None
            settled = sent(rel, context, q, name) if receiver[0] == "static" else \
                verdict(walk((receiver[1].rel, receiver[1].whole), name))
            receiver = receiver[1] if receiver[0] == "instance" else None
        if settled is None or settled[1] != "ours" or len(types := returned.get(settled[0][0], ())) != 1:
            return None
        t = next(iter(types))
        return ("instance", receiver) if t == SELF and receiver is not None else evaluate(t)

    @functools.cache
    def sent(rel: str, context: str, q: str, name: str) -> tuple[list[str], str] | None:
        """`C.f()`: `f` on the class `C` names, or up its chain."""
        t = type_of(rel, context, q)
        if t == OUTSIDE:
            return [], "external"
        c = nearest(rel, t) if t else None
        r = walk((c.rel, c.whole), name) if c else None
        # a Kotlin class's static method is its companion's (`@JvmStatic`), which the walk does not read: by name
        return verdict(r) if c and (c.java or isinstance(r, tuple)) else None

    return Tables(settle, classes, methods, returned, supertypes, evaluate)

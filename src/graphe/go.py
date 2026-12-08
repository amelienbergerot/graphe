"""The Go reader (T-0118, ADR 0003's dedicated reader on gitea's proof): tree-sitter-go, its nodes of interest
selected by one query and read in order, with the scopes the generic reader's captures could not carry.

Its nodes are the generic reader's for Go (T-0031): a function `f`, a method `T.m` by its receiver's type, a class
per `type` declaration, one node per kind and name in a file; an interface's method spec is an `abstract` `I.m`
(T-0128, Java's T-0081), which a method of each type that implements the interface (its method set, by name)
`overrides`. Its links are resolved by Go's own scopes:
- a bare call `F()` by the file's package (its folder and its `package` clause), `EXTRACTED`; one it does not define
  (a builtin: `len`, `string(b)`) is `external`;
- `pkg.F()` and `pkg.T{}` by the file's imports: a host package by its folder (the import path less the module's,
  `go.mod`), `EXTRACTED`; a package outside the host is `external`, never linked by name;
- a local name (a parameter, its receiver, `:=`, `var`, `range`), where its block sees it (T-0119), is a variable, no
  package;
- a send `x.m()` by its receiver's type (T-0119): declared (a parameter, a receiver, `var x T`, `T{}`), a call's
  result, a field, a package variable, and their chains; `m` on that type or promoted from an embedded field,
  `EXTRACTED`; a type outside the host (`t.Run()` on a `testing.T`, `err.Error()`) is `external`; a field of function
  type called (`s.handler()`) is `local`; a slice's, a map's or a channel's element, by an index, a `range` or a type
  assertion (`xs[i]`, `for _, r := range repos`, `x.(*T)`, T-0129); on an interface, its spec (T-0128);
- any other send (a receiver of unknown type) by the name alone over the host's functions and methods (`INFERRED`),
  as the generic reader did.

Grammar 0.25.0 knows neither Go 1.26's `new(expr)` nor generic methods: 47 of gitea's 3199 files, read all the same
(T-0039). shortcut: a generic method is lost in its error node, its calls its file's; to upgrade the grammar when one
knows them. shortcut: a Go file that does not parse is not named on stderr; to name it if a host's garbage shows.
"""
from __future__ import annotations

import functools
import os
import re
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from typing import NamedTuple

import tree_sitter
import tree_sitter_go

from graphe.generic import SPLIT_BYTES, SPLIT_WORKERS, _id, _marked

GRAMMAR = tree_sitter.Language(tree_sitter_go.language())

# The common names: the standard library's (and xorm's `And`, `Exec`) that one method of gitea would collect from every
# `cond.And`, `w.Write` on a receiver of unknown type (T-0031, `check`'s most frequent sends linked by name), and the
# methods of Go's common interfaces. A package's function is no longer one of them (`filepath.Join` is `external` by
# its import, T-0118). shortcut: a hand-kept list; to extend when `check` shows a standard name among the most frequent
# sends linked by name (`ours?`) on a host.
COMMON = frozenset({
    "String", "Error", "Close", "Len", "Less", "Swap", "Read", "Write", "Get", "Set", "Add", "Delete", "Load",
    "Store", "Lock", "Unlock", "Wait", "Done", "Run", "Do", "Next", "Reset", "Flush", "Sort", "Join", "Split",
    "NewReader", "HasPrefix", "HasSuffix", "TrimPrefix", "TrimSuffix", "Cut", "Contains", "Replace", "ToUpper",
    "ToLower", "Count", "Bytes", "Strings", "Fatal", "Printf", "Errorf", "MustCompile", "Compile", "QuoteMeta",
    "Getenv", "ReadFile", "WriteFile", "MkdirAll", "Open", "OpenFile", "Create", "Remove", "Stat", "Symlink", "Base",
    "Clean", "Parse", "ParseBool", "Format", "Marshal", "Unmarshal", "MarshalIndent", "WithTimeout", "WithCancel",
    "WithContext", "Must", "Equal", "Skip", "Stack", "Exec", "And", "Or", "Where", "Find", "Insert", "Update"})
# The nodes that declare a function's local names, and the field that holds them.
DECLARING = {"parameter_declaration": "name", "variadic_parameter_declaration": "name", "short_var_declaration": "left",
             "var_spec": "name", "const_spec": "name", "range_clause": "left", "type_switch_statement": "alias",
             "receive_statement": "left"}
PARAMETERS = {"parameter_declaration", "variadic_parameter_declaration"}
# T-0119: the types the resolver tells apart from a host's (`contribute`'s `typed`)
OUTSIDE, FUNC = ("outside",), ("func",)
BUILTIN_TYPES = frozenset({
    "error", "any", "comparable", "bool", "byte", "rune", "string", "int", "int8", "int16", "int32", "int64", "uint",
    "uint8", "uint16", "uint32", "uint64", "uintptr", "float32", "float64", "complex64", "complex128"})
# T-0129: the types that hold elements, and what each is
CONTAINERS = {"slice_type": "slice", "array_type": "slice", "map_type": "map", "channel_type": "chan"}
# The nodes a local name's scope ends with (T-0119): a block, a statement whose header declares (`if x := ..`), a case,
# a function; a function type's parameters (`cb func(user U)`) declare nothing the body sees.
SCOPES = {"source_file", "function_declaration", "method_declaration", "func_literal", "function_type", "block",
          "if_statement", "for_statement", "expression_switch_statement", "type_switch_statement", "select_statement",
          "expression_case", "type_case", "default_case", "communication_case", "method_elem"}
READ = ("package_clause", "import_spec", "type_alias", "function_declaration", "method_declaration", "type_spec",
        "call_expression", "type_conversion_expression", "composite_literal", "field_declaration", "type_elem",
        *DECLARING)
QUERY = tree_sitter.Query(GRAMMAR, "[" + " ".join(f"({t})" for t in READ) + "] @node")


class Definition(NamedTuple):
    kind: str  # function, method, class
    name: str  # `f`, `T.m`, `T`
    line: int


class Use(NamedTuple):
    kind: str  # call (`F()`), send (`x.F()`), reference (`T{}`, an embedded field or interface)
    name: str
    line: int
    owner: Definition | None  # None: the file
    text: str  # what is used, up to its name (`pkg.F`)
    on: str | None = None  # the name it is sent on (`x` of `x.F()`, `pkg` of `pkg.T{}`), unless a local variable's
    local: bool = False  # a bare call to a local variable (`fn()`)
    receiver: tuple | None = None  # a send's receiver as an expression (`_expression`), None if unknown


class Interface(NamedTuple):
    """A host interface's method set (T-0150: `contribute`'s `interface`)."""
    names: dict[str, list[tuple[str, str, str]]]  # a method's name -> the host interfaces that declare it
    outside: bool  # an interface outside the host is embedded: its names unread
    unknown: bool  # an embedded type is unknown, or no interface (a constraint's)


class Depth(NamedTuple):
    """One depth of Go's selector rule over a type's embedded fields (T-0150: `contribute`'s `embedding`)."""
    types: dict[tuple[str, str, str], bool]  # its host types -> reached by several paths (their names ambiguous there)
    outside: bool  # a type outside the host is at this depth: it may hold any name


# T-0119: a type as a file writes it: (`pkg` or None, `T`) for `T`, `*pkg.T`, `T[K]`; ("func",) for a function type;
# ("of", "slice" | "map" | "chan", key or None, element) for `[]T`, `[n]T`, `map[K]T`, `chan T` (T-0129).
# An expression, from a worker to the parent (no tree node pickles, ADR 0005): ("type", type) for `T{}`, a declared
# variable, a conversion or a type assertion; ("name", x) for a name its function does not declare (a package, a
# package variable, a function); ("field", expression, f) for `e.f`; ("call", callee, i) for the i-th result of a call
# to `F` (a name) or to `e.m` (a field); ("index", expression) for `e[k]`; ("range", expression, i) for the i-th name
# a `range e` declares.
class File(NamedTuple):
    definitions: list[Definition]
    uses: list[Use]
    generated: bool
    package: str  # its `package` clause
    imports: dict[str, str | None]  # an import's path -> its alias (`_` and `.` included), None without one
    aliases: dict[str, tuple[str | None, str]]  # a type alias `A = pkg.B` -> (`pkg`, or None in its package, `B`)
    kinds: dict[str, str]  # a declared type -> what it is: struct, interface, func, other
    fields: dict[str, dict[str, tuple | None]]  # a struct -> its fields' types, an embedded one's by its type's name
    embedded: dict[str, list[tuple]]  # a struct -> its embedded fields' types
    results: dict[str, list[tuple | None]]  # a function `F` or a method `T.m` -> its results' types
    variables: dict[str, tuple | None]  # a package variable -> its expression (its type, or its value's)
    underlying: dict[str, tuple]  # a declared slice, map or channel type (`type Repos []*Repo`) -> its container type


def _text(node: tree_sitter.Node) -> str:
    return node.text.decode("utf-8", "replace")


def _receiver(method: tree_sitter.Node) -> str | None:
    """A method's receiver type: `T`, `*T`, `T[K]`, `*T[K]`; None for another (an error)."""
    receiver = method.child_by_field_name("receiver")
    for parameter in receiver.named_children if receiver is not None else ():
        if parameter.type != "parameter_declaration" or (t := parameter.child_by_field_name("type")) is None:
            continue
        if t.type == "pointer_type":
            t = t.named_children[0] if t.named_children else t
        if t.type == "generic_type":
            t = t.child_by_field_name("type")
        if t is not None and t.type == "type_identifier":
            return _text(t)
    return None


def _type_name(t: tree_sitter.Node | None) -> tuple[str | None, tree_sitter.Node | None]:
    """A used type's package (`pkg` of `pkg.T`, else None) and its name node: `T`, `T[K]`, `pkg.T`. shortcut: not
    `pkg.T[K]`, which the generic reader did not capture either; to read it if a host's generic types lose references."""
    if t is not None and t.type == "generic_type":
        t = t.child_by_field_name("type")
        return None, t if t is not None and t.type == "type_identifier" else None
    if t is not None and t.type == "qualified_type":
        package = t.child_by_field_name("package")
        return (_text(package) if package is not None else None), t.child_by_field_name("name")
    return None, t if t is not None and t.type == "type_identifier" else None


def _embedded(t: tree_sitter.Node | None) -> tuple | None:
    """An embedded field's or interface's type as a `reference` use: `T`, `*T`, `pkg.T`; None for a generic one."""
    if t is not None and t.type == "pointer_type":
        t = t.named_children[0] if t.named_children else None
    on, t = _type_name(t) if t is not None and t.type != "generic_type" else (None, None)
    return ("reference", t, on) if t is not None else None


def _type(t: tree_sitter.Node | None) -> tuple | None:
    """A type as a file writes it (above); None for another (an interface literal, a struct literal)."""
    while t is not None and t.type in ("pointer_type", "parenthesized_type"):
        t = t.named_children[0] if t.named_children else None
    if t is not None and t.type == "function_type":
        return FUNC
    if t is not None and (of := CONTAINERS.get(t.type)):
        return ("of", of, _type(t.child_by_field_name("key")) if of == "map" else None,
                _type(t.child_by_field_name("element" if of == "slice" else "value")))
    if t is not None and t.type == "generic_type":
        t = t.child_by_field_name("type")
    if t is not None and t.type == "qualified_type":
        package, name = t.child_by_field_name("package"), t.child_by_field_name("name")
        return (_text(package), _text(name)) if package is not None and name is not None else None
    return (None, _text(t)) if t is not None and t.type == "type_identifier" else None


def _results(function: tree_sitter.Node) -> list[tuple | None]:
    """A function's results' types, one per result (`(a, b T, err error)` is three)."""
    result = function.child_by_field_name("result")
    if result is None:
        return []
    if result.type != "parameter_list":
        return [_type(result)]
    return [_type(p.child_by_field_name("type")) for p in result.named_children if "parameter" in p.type
            for _ in (p.children_by_field_name("name") or [None])]


def read(file: str, source: bytes) -> File:
    """A file's definitions and uses, each use with its owner, as the generic reader found them for Go."""
    root = tree_sitter.Parser(GRAMMAR).parse(source).root_node
    package, imports, aliases = "", {}, {}
    definitions: dict[tuple[str, str], Definition] = {}
    uses: list[tuple[Use, int]] = []  # each with the position of its name, or of the name it is sent on
    # The local names (a receiver, parameters, `:=`, `var`, `range`), each where it is seen (T-0119): from its
    # declaration, or its function's start for a parameter, to its scope's end. Its uses are checked once all are known.
    # Each with what it declares: ("type", type node), ("value", value node, the result's index), or None (`range`).
    names: dict[str, list[tuple[int, int, tuple | None]]] = defaultdict(list)
    kinds, fields, embedded, results, underlying = {}, defaultdict(dict), defaultdict(list), {}, {}
    sends: list[tuple[int, tree_sitter.Node]] = []  # a send's index in `uses`, its receiver's node
    package_variables: list[tuple[str, tuple | None]] = []
    # The nodes the reader reads, selected by the query (in C: a walk of every node in Python took twice the generic
    # reader's time), by position, an outer node before the inner one it starts with (`f(g())`). The open definitions:
    # (their end, them).
    stack: list[tuple[int, Definition]] = []
    for node in sorted(tree_sitter.QueryCursor(QUERY).captures(root).get("node", []),
                       key=lambda n: (n.start_byte, -n.end_byte)):
        while stack and stack[-1][0] <= node.start_byte:
            stack.pop()
        owner = stack[-1][1] if stack else None
        kind = node.type
        if kind == "package_clause" and node.named_children:
            package = _text(node.named_children[-1])
        elif kind == "import_spec" and (path := node.child_by_field_name("path")) is not None:
            alias = node.child_by_field_name("name")
            imports[_text(path).strip('"`')] = _text(alias) if alias is not None else None
        elif kind == "type_alias" and (name := node.child_by_field_name("name")) is not None:
            on, t = _type_name(node.child_by_field_name("type"))
            if t is not None:
                aliases[_text(name)] = (on, _text(t))
        name, defined = None, None
        if kind == "function_declaration":
            name, defined = node.child_by_field_name("name"), "function"
        elif kind == "method_declaration" and (receiver := _receiver(node)):
            name, defined = node.child_by_field_name("name"), "method"
        elif kind == "type_spec":
            name, defined = node.child_by_field_name("name"), "class"
        if defined and name is not None and not name.is_missing:
            whole = f"{receiver}.{_text(name)}" if defined == "method" else _text(name)
            owner = definitions.setdefault((defined, whole), Definition(defined, whole, name.start_point[0] + 1))
            stack.append((node.end_byte, owner))
            if defined != "class":
                results[whole] = _results(node)
            else:  # T-0119: what the type is, and a struct's fields
                t = node.child_by_field_name("type")
                kinds[whole] = {"struct_type": "struct", "interface_type": "interface", "function_type": "func"}.get(
                    t.type if t is not None else "", "other")
                if (u := _type(t)) and u[0] == "of":
                    underlying[whole] = u
                for f in (c for part in (t.named_children if kinds[whole] == "struct" else ())
                          for c in part.named_children if c.type == "field_declaration"):
                    typed, named = _type(f.child_by_field_name("type")), f.children_by_field_name("name")
                    for n in named:
                        fields[whole][_text(n)] = typed
                    if not named and typed is not None and len(typed) == 2:  # embedded: its methods promoted
                        embedded[whole].append(typed)
                        fields[whole][typed[1]] = typed
                # T-0128: an interface's method specs are `abstract` nodes (Java's, T-0081), an embedded interface its
                # methods' (a type constraint's union is none)
                for m in (t.named_children if kinds[whole] == "interface" else ()):
                    if m.type == "method_elem" and (n := m.child_by_field_name("name")) is not None and not n.is_missing:
                        spec = Definition("abstract", f"{whole}.{_text(n)}", n.start_point[0] + 1)
                        definitions.setdefault((spec.kind, spec.name), spec)
                        results[spec.name] = _results(m)
                    elif m.type == "type_elem" and len(m.named_children) == 1 and \
                            (e := _type(m.named_children[0])) is not None and len(e) == 2:
                        embedded[whole].append(e)
        field = DECLARING.get(kind)
        scope = node if kind == "type_switch_statement" else node.parent if field else None
        while scope is not None and scope.type not in SCOPES:
            scope = scope.parent
        if scope is not None:
            declared = [n for named in node.children_by_field_name(field)
                        for n in ([named] if named.type == "identifier" else named.named_children) if n.type == "identifier"]
            values = node.child_by_field_name("right" if kind == "short_var_declaration" else "value") \
                if kind in ("short_var_declaration", "var_spec") else None
            values = values.named_children if values is not None else []
            typed = node.child_by_field_name("type") if kind in ("parameter_declaration", "var_spec") else None
            for i, n in enumerate(declared):
                # a variable takes its declared type, else its value: its own, or the i-th result of the one call
                what = ("type", typed) if typed is not None else ("value", values[i], 0) if len(values) == len(declared) \
                    else ("value", values[0], i) if len(values) == 1 else \
                    ("range", node.child_by_field_name("right"), i) if kind == "range_clause" else None
                if scope.type == "source_file":  # a package's own names are no local ones, its variables are typed
                    if kind == "var_spec":
                        package_variables.append((_text(n), what))
                    continue
                seen = scope.start_byte if kind in PARAMETERS else \
                    n.end_byte if kind == "type_switch_statement" else node.end_byte
                names[_text(n)].append((seen, scope.end_byte, what))
        used = None  # (kind, name node, the name it is on)
        if kind == "call_expression" and (called := node.child_by_field_name("function")) is not None:
            if called.type == "identifier":
                used = ("call", called, None)
            elif called.type == "selector_expression" and \
                    (selected := called.child_by_field_name("field")) is not None and selected.type == "field_identifier":
                operand = called.child_by_field_name("operand")
                used = ("send", selected, _text(operand) if operand is not None and operand.type == "identifier" else None)
                sends.append((len(uses), operand))
        elif kind == "type_conversion_expression":  # `g[int](1)`: a generic function's call
            t = node.child_by_field_name("type")
            if t is not None and t.type == "generic_type" and (g := t.child_by_field_name("type")) is not None \
                    and g.type == "type_identifier":
                used = ("call", g, None)
        elif kind == "composite_literal":
            on, t = _type_name(node.child_by_field_name("type"))
            used = ("reference", t, on) if t is not None else None
        elif kind == "field_declaration" and node.child_by_field_name("name") is None:  # an embedded field
            used = _embedded(node.child_by_field_name("type"))
        elif kind == "type_elem" and node.parent.type == "interface_type" and len(node.named_children) == 1:
            # an embedded interface (T-0149; a type argument `[int]` is a `type_elem` too)
            used = _embedded(node.named_children[0])
        if used and used[1] is not None and not used[1].is_missing:
            role, name_node, on = used
            text = re.sub(r"\s+", "", source[node.start_byte:name_node.end_byte].decode("utf-8", "replace"))[:60]
            uses.append((Use(role, _text(name_node), name_node.start_point[0] + 1, owner, text, on), node.start_byte))

    def visible(name: str | None, at: int) -> tuple[int, tuple | None] | None:
        """The local declaration of `name` seen at `at`, the innermost: (where it is seen from, what it declares)."""
        seen = [(s, what) for s, end, what in names.get(name, ()) if s <= at < end]
        return max(seen, key=lambda sw: sw[0]) if seen else None

    def declared(what: tuple | None, depth: int) -> tuple | None:
        if what is None:
            return None
        if what[0] == "type":
            return ("type", t) if (t := _type(what[1])) is not None else None
        e = expression(what[1], depth + 1)
        if what[0] == "range":
            return ("range", e, what[2]) if e is not None else None
        return e if not what[2] else ("call", e[1], what[2]) if e is not None and e[0] == "call" else None

    def expression(node: tree_sitter.Node | None, depth: int = 0) -> tuple | None:
        """T-0119: an expression's form (above), whose type the parent tells; None for another (`<-ch`).
        shortcut: a channel's receive `<-ch` and a type switch's case are untyped; to read them if a host's sends
        suffer."""
        if node is None or depth > 12:  # shortcut: a chain of more than 12 steps is unknown; to raise if one is
            return None
        kind = node.type
        if kind == "identifier":
            own = visible(_text(node), node.start_byte)
            return ("name", _text(node)) if own is None else declared(own[1], depth)
        if kind == "selector_expression":
            base = expression(node.child_by_field_name("operand"), depth + 1)
            selected = node.child_by_field_name("field")
            return ("field", base, _text(selected)) if base is not None and selected is not None else None
        if kind == "call_expression":
            # a local variable's call is its value's (`fn := pkg.F; fn()`), when that is a name or a field
            called = expression(node.child_by_field_name("function"), depth + 1)
            return ("call", called, 0) if called is not None and called[0] in ("name", "field") else None
        if kind in ("composite_literal", "type_conversion_expression", "type_assertion_expression"):
            return ("type", t) if (t := _type(node.child_by_field_name("type"))) is not None else None
        if kind == "index_expression":  # T-0129
            return ("index", e) if (e := expression(node.child_by_field_name("operand"), depth + 1)) else None
        if kind == "slice_expression":  # `xs[1:]` is of `xs`'s type
            return expression(node.child_by_field_name("operand"), depth + 1)
        if kind == "unary_expression" and _text(node.child_by_field_name("operator")) in ("&", "*"):
            return expression(node.child_by_field_name("operand"), depth + 1)
        if kind == "parenthesized_expression" and node.named_children:
            return expression(node.named_children[0], depth + 1)
        return None

    for i, operand in sends:
        uses[i] = (uses[i][0]._replace(receiver=expression(operand)), uses[i][1])
    variables = {name: declared(what, 0) for name, what in package_variables}

    def local(name: str | None, at: int) -> bool:
        return visible(name, at) is not None

    # a send on a local name is on a variable, no package; a bare call to one calls a variable
    scoped = [u._replace(on=None) if u.kind == "send" and local(u.on, at) else
              u._replace(local=True) if u.kind == "call" and local(u.name, at) else u for u, at in uses]
    return File(list(definitions.values()), scoped, _marked(root, source), package, imports, aliases, kinds,
                dict(fields), dict(embedded), results, variables, underlying)


def _read_file(root: Path, rel: str) -> File:
    return read(rel, (root / rel).read_bytes())


def _folder(rel: str) -> str:
    return rel.rsplit("/", 1)[0] if "/" in rel else ""


def _guessed(path: str) -> str:
    """An outside package's name, from its path: its last element, less a version (`/v5`, `yaml.v3`) and a `go-`.
    shortcut: a package named otherwise (`github.com/x/go-y` declaring `package z`) is not known as `z`, so its
    `z.F()` is sent by name; to read the module cache if a host's calls to one suffer."""
    parts = [p for p in path.split("/") if not re.fullmatch(r"v\d+", p)] or [path]
    return re.sub(r"\.v\d+$", "", parts[-1]).removeprefix("go-").removesuffix("-go").replace("-", "_")


def contribute(project) -> dict:
    """The Go contribution (docs/contribution.md): nodes as the generic reader's, links by Go's scopes."""
    paths = project.files(".go")
    if not paths:
        return {}
    rels = [p.relative_to(project.root).as_posix() for p in paths]
    # T-0092 (ADR 0005): the files parsed over processes from SPLIT_BYTES, resolved here on their results
    if sum(p.stat().st_size for p in paths) >= SPLIT_BYTES:
        with ProcessPoolExecutor(min(SPLIT_WORKERS, os.cpu_count() or 1)) as pool:
            results = list(pool.map(functools.partial(_read_file, project.root), rels))
    else:
        results = [_read_file(project.root, rel) for rel in rels]
    # The host's modules: a `go.mod`'s folder and its module path, the longest first (a sub-module before its parent)
    modules = sorted(((_folder(p.relative_to(project.root).as_posix()), m[1]) for p in project.files("go.mod")
                      if p.name == "go.mod" and (m := re.search(r"(?m)^module\s+(\S+)", p.read_text("utf-8", "replace")))),
                     key=lambda fm: -len(fm[1]))
    nodes, links, sites, ids = [], [], [], set()

    def node(nid: str, label: str, kind: str, rel: str, line: int, name: str) -> str:
        base, n = nid, 2  # made unique (`Get` and `get`, two `init`): an id taken would merge them
        while nid in ids:
            nid, n = f"{base}_{n}", n + 1
        ids.add(nid)
        nodes.append({"id": nid, "label": label, "kind": kind, "source_file": rel, "source_location": f"L{line}",
                      "name": name})
        return nid

    def link(source: str, target: str, relation: str, rel: str, line: int, sure: bool) -> None:
        links.append({"source": source, "target": target, "relation": relation,
                      "confidence": "EXTRACTED" if sure else "INFERRED", "source_file": rel,
                      "source_location": f"L{line}", "context": ""})

    functions: dict[tuple[str, str, str], list[str]] = defaultdict(list)  # (folder, package, name) -> ids
    classes: dict[tuple[str, str, str], list[str]] = defaultdict(list)
    # a bare name -> function and method ids: the generic reader's candidates of a send. Methods alone would make
    # xorm's `sess.Update()` a sure-looking `ours?` to gitea's one `Hook.Update`, where `Update` functions kept it ambiguous
    callables: dict[str, list[str]] = defaultdict(list)
    packages: dict[str, set[str]] = defaultdict(set)  # a folder -> its package clauses
    files = []
    elsewhere = []  # the methods whose type is in another file: (folder, clause, type, id, file, line)
    for rel, f in zip(rels, results, strict=True):
        fid = node(_id(rel), rel.rsplit("/", 1)[-1], "file", rel, 1, rel)
        held = {d: node(f"{fid}_abstract_{_id(d.name)}" if d.kind == "abstract" else f"{fid}_{_id(d.name)}",
                        d.name if d.kind == "class" else f"{d.name}()", d.kind, rel, d.line, d.name)
                for d in f.definitions}
        in_file = {d.name: i for d, i in held.items() if d.kind == "class"}
        folder = _folder(rel)
        packages[folder].add(f.package)
        for d, i in held.items():
            cls = d.name.rsplit(".", 1)[0] if d.kind in ("method", "abstract") else None
            # a method's class holds it when it is defined in the same file; else its file, and its package's type
            # once all are known (T-0121: Go's type is often in another file, always in its method's package)
            link(in_file.get(cls, fid), i, "contains", rel, d.line, True)
            if cls and cls not in in_file:
                elsewhere.append((folder, f.package, cls, i, rel, d.line))
            # a spec is no candidate by name: it would make its implementations' name ambiguous (T-0031)
            if d.kind in ("function", "method"):
                callables[d.name.rsplit(".", 1)[-1]].append(i)
            if d.kind in ("function", "class"):
                (classes if d.kind == "class" else functions)[folder, f.package, d.name].append(i)
        files.append((rel, fid, f, held))
    for folder, clause, cls, i, rel, line in elsewhere:
        if len(types := classes[folder, clause, cls]) == 1:
            link(types[0], i, "contains", rel, line, True)
    marked = [rel for rel, _, f, _ in files if f.generated]

    def imported(path: str) -> tuple[str, str] | None:
        """A host package's (folder, clause) by its import path: in the longest module that holds it."""
        for folder, module in modules:
            if path == module or path.startswith(module + "/"):
                target = "/".join(p for p in (folder, path[len(module) + 1:]) if p)
                # shortcut: a folder's first clause but `_test`, by name, so a `package main` generator beside
                # `package x` may win; to skip `//go:build ignore` files if a host has some.
                clauses = sorted(packages.get(target, ()), key=lambda c: (c.endswith("_test"), c))
                return (target, clauses[0]) if clauses else None
        return None

    def scope_of(f: File) -> dict[str, tuple[str, str] | None]:
        """A file's package names -> a host package's (folder, clause), or None outside the host."""
        scope = {}
        for path, alias in f.imports.items():
            if alias in ("_", "."):  # shortcut: a dot import's names are not looked for; to add if a host has some
                continue
            target = imported(path)
            scope[alias or (target[1] if target else _guessed(path))] = target
        return scope

    scopes = [scope_of(f) for _, _, f, _ in files]
    # A type alias (`type A = pkg.B`: gitea's `middleware.FormDefaultValidator`, 81 references) is no node, as it was
    # none of the generic reader's: a reference to it goes to its type.
    aliased: dict[tuple[str, str, str], tuple[str, str, str]] = {}
    for (rel, _, f, _), scope in zip(files, scopes, strict=True):
        for name, (on, target) in f.aliases.items():
            package = (_folder(rel), f.package) if on is None else scope.get(on)
            if package:
                aliased[_folder(rel), f.package, name] = (*package, target)

    # T-0119: a receiver's type. A type is ("host", folder, clause, name), OUTSIDE (a package outside the host, a
    # built-in type: `error`), FUNC, ("of", ..) with its key and element so known (T-0129), or None (unknown: a type
    # parameter, an interface literal); a name may be ("package", folder and
    # clause, or None outside). Each file's own types are read against its imports, by its index in `files`.
    contexts = [(_folder(rel), f.package, scope) for (rel, _, f, _), scope in zip(files, scopes, strict=True)]
    kinds: dict[tuple[str, str, str], str] = {}
    fields: dict[tuple[str, str, str], tuple[int, dict]] = {}
    embedded: dict[tuple[str, str, str], tuple[int, list]] = {}
    results: dict[tuple[str, str, str], tuple[int, list]] = {}  # (folder, clause, `F` or `T.m`) -> its results
    variables: dict[tuple[str, str, str], tuple[int, tuple | None]] = {}
    underlying: dict[tuple[str, str, str], tuple[int, tuple]] = {}
    methods: dict[tuple[str, str, str], list[str]] = defaultdict(list)  # (folder, clause, `T.m`) -> ids
    # T-0128: (folder, clause, `T`) -> its methods' or its specs' ids by name; a method's id -> its file and line
    declared_methods: dict[tuple[str, str, str], dict[str, list[str]]] = defaultdict(lambda: defaultdict(list))
    specs: dict[tuple[str, str, str], dict[str, list[str]]] = defaultdict(lambda: defaultdict(list))
    method_place: dict[str, tuple[str, int]] = {}
    for fi, ((rel, _, f, held), (folder, clause, _)) in enumerate(zip(files, contexts, strict=True)):
        for name, kind in f.kinds.items():
            kinds[folder, clause, name] = kind
            fields[folder, clause, name] = (fi, f.fields.get(name, {}))
            embedded[folder, clause, name] = (fi, f.embedded.get(name, []))
            if name in f.underlying:
                underlying[folder, clause, name] = (fi, f.underlying[name])
        results.update({(folder, clause, name): (fi, types) for name, types in f.results.items()})
        variables.update({(folder, clause, name): (fi, e) for name, e in f.variables.items()})
        for d, i in held.items():
            if d.kind in ("method", "abstract"):  # a send on an interface goes to its spec (T-0128)
                methods[folder, clause, d.name].append(i)
                cls, name = d.name.rsplit(".", 1)
                (declared_methods if d.kind == "method" else specs)[folder, clause, cls][name].append(i)
                method_place[i] = (rel, d.line)

    def alias_end(key: tuple[str, str, str]) -> tuple[str, str, str]:
        """The type an alias names: an alias of an alias followed; a cycle stops.
        shortcut: a chain longer than 8 is not followed; to raise if a host has one."""
        for _ in range(8):
            if key not in aliased or key in kinds:
                return key
            key = aliased[key]
        return key

    def classes_of(key: tuple[str, str, str]) -> list[str]:
        return classes.get(alias_end(key), [])

    def typed(t: tuple | None, fi: int) -> tuple | None:
        """A type as file `fi` writes it, as the host knows it."""
        if t is None or t == FUNC:
            return t
        if t[0] == "of":
            return ("of", t[1], typed(t[2], fi), typed(t[3], fi))
        folder, clause, scope = contexts[fi]
        on, name = t
        # shortcut: a type parameter named as one of its package's types (`T`) is taken for it, and a type outside
        # the host is OUTSIDE whole, its generic arguments too (`atomic.Pointer[T].Load().m()` is `external`); to
        # read the type parameters, and an outside type's arguments, if a host's sends suffer.
        if on is None:
            key = alias_end((folder, clause, name))
            return ("host", *key) if key in kinds else OUTSIDE if name in BUILTIN_TYPES else None
        if on not in scope:
            return None
        key = alias_end((*scope[on], name)) if scope[on] else None
        return OUTSIDE if key is None else ("host", *key) if key in kinds else None

    @functools.cache
    def interface(key: tuple[str, str, str]) -> Interface:
        """An interface's method set, its embedded interfaces' included: a union, all at its depth as Go's."""
        names, outside, unknown, closure = defaultdict(list), False, False, [key]
        for k in closure:  # breadth first, each interface once
            for name in specs.get(k, ()):
                names[name].append(k)
            fi, bases = embedded.get(k, (0, []))
            for b in (typed(b, fi) for b in bases):
                if b == OUTSIDE:
                    outside = True
                elif not b or b[0] != "host" or kinds.get(b[1:]) != "interface":
                    unknown = True
                elif b[1:] not in closure:
                    closure.append(b[1:])
        return Interface(names, outside, unknown)

    def embedding(key: tuple[str, str, str]):
        """T-0150: the one walk of Go's selector rule over a host type's embedded fields, level by level from the type
        itself (a `Depth` each). A type reached at a shallower depth is not walked again (its names are shadowed); an
        interface not at all: its embedded interfaces' methods are its own, at its depth (`interface`)."""
        level, outside, seen = {key: False}, False, {key}
        while level or outside:
            for k in level:
                outside |= kinds.get(k) == "interface" and interface(k).outside
            yield Depth(level, outside)
            deeper, outside = {}, False
            for k, several in level.items():
                fi, bases = embedded.get(k, (0, [])) if kinds.get(k) != "interface" else (0, [])
                for b in (typed(b, fi) for b in bases):
                    if b == OUTSIDE:
                        outside = True
                    elif b and b[0] == "host" and b[1:] not in seen:
                        deeper[b[1:]] = several or b[1:] in deeper
            seen.update(deeper)
            level = deeper

    def own(key: tuple[str, str, str], name: str) -> tuple | None:
        """What `name` is on the host type `key` itself, nothing promoted: ("method", ids, results), an interface's
        spec too, its embedded interfaces' included (T-0128), or ("field", type); or None."""
        declaring = interface(key).names.get(name, []) if kinds.get(key) == "interface" else [key]
        if ids := [i for folder, clause, cls in declaring for i in methods.get((folder, clause, f"{cls}.{name}"), [])]:
            folder, clause, cls = declaring[0]
            return "method", ids, results.get((folder, clause, f"{cls}.{name}"))
        fi, names = fields.get(key, (0, {}))
        return ("field", typed(names[name], fi)) if name in names else None

    def member(t: tuple, name: str) -> tuple | None:
        """What `name` is on the host type `t` (`own`), or promoted from an embedded field, the shallowest as Go's
        (`embedding`); OUTSIDE when only a type outside the host may promote it; or None (several at one depth, or
        none)."""
        for depth in embedding(t[1:]):
            found = [(what, several) for key, several in depth.types.items() if (what := own(key, name))]
            if found:
                (what, several), *others = found
                return None if others or several else what
            if depth.outside:  # a type outside the host at this depth may have it
                return OUTSIDE
        return None

    memo: dict[tuple[int, tuple], tuple | None] = {}

    def type_of(e: tuple | None, fi: int, depth: int = 0) -> tuple | None:
        """The type of expression `e` of file `fi` (`File`'s forms), or ("package", ..) for a package's name."""
        # shortcut: 16 steps, and an expression cut there is unknown for the rest of the build (`memo`); to raise if
        # a host's chains are longer.
        if e is None or depth > 16:
            return None
        if (fi, e) in memo:
            return memo[fi, e]
        memo[fi, e] = None  # a package variable's value naming itself stops
        folder, clause, scope = contexts[fi]
        t, returned = None, None  # its type; or a call's callee's results: (their file, their types)
        if e[0] == "type":
            t = typed(e[1], fi)
        elif e[0] == "name":
            if e[1] in scope:
                t = ("package", scope[e[1]])
            elif (folder, clause, e[1]) in variables:
                t = type_of(variables[folder, clause, e[1]][1], variables[folder, clause, e[1]][0], depth + 1)
        elif e[0] == "field":
            base = type_of(e[1], fi, depth + 1)
            if base and base[0] == "package":
                key = (*base[1], e[2]) if base[1] else None
                t = OUTSIDE if key is None else type_of(variables[key][1], variables[key][0], depth + 1) \
                    if key in variables else None
            elif base == OUTSIDE:
                t = OUTSIDE
            elif base and base[0] == "host":
                found = member(base, e[2])
                t = found[1] if found and found[0] == "field" else OUTSIDE if found == OUTSIDE else None
        elif e[0] == "call":
            callee, i = e[1], e[2]
            if callee[0] == "name":
                returned = results.get((folder, clause, callee[1]))
                t = None if returned else typed((None, callee[1]), fi)  # a conversion `T(x)`
            else:
                base = type_of(callee[1], fi, depth + 1)
                if base and base[0] == "package":
                    key = (*base[1], callee[2]) if base[1] else None
                    returned = results.get(key) if key else None
                    t = OUTSIDE if key is None else None if returned else \
                        ("host", *alias_end(key)) if alias_end(key) in kinds else None  # `pkg.T(x)`
                elif base == OUTSIDE:
                    t = OUTSIDE
                elif base and base[0] == "host":
                    found = member(base, callee[2])
                    returned = found[2] if found and found[0] == "method" else None
                    t = OUTSIDE if found == OUTSIDE else None
            if returned:
                t = typed(returned[1][i], returned[0]) if i < len(returned[1]) else None
        elif e[0] in ("index", "range"):  # T-0129: an element, or a map's key (`for k := range m`)
            base = type_of(e[1], fi, depth + 1)
            if base and base[0] == "host" and base[1:] in underlying:  # `type Repos []*Repo`
                base = typed(underlying[base[1:]][1], underlying[base[1:]][0])
            if base and base[0] == "of":
                of, key, element = base[1:]
                t = element if e[0] == "index" or of == "chan" or e[2] == 1 else key if of == "map" else None
        memo[fi, e] = t
        return t

    def method_set(key: tuple[str, str, str]) -> set[str] | None:
        """An interface's method names, its embedded host interfaces' included (`interface`); None when one embedded is
        unknown.
        shortcut: an embedded interface outside the host (`error`, `io.Closer`, `context.Context`) is left out, its
        names unread, so a type with the host's names alone implements it; to read the module cache if a host's
        `overrides` mislead."""
        names, _, unknown = interface(key)
        return None if unknown else set(names)

    def implementing(key: tuple[str, str, str]) -> dict[str, list[str]]:
        """A type's methods by name, pointer or value receiver alike: its own, and those promoted from its embedded host
        types by Go's selector rule (`embedding`: the shallowest wins, two at one depth leave the name out, a field
        hides a method); an embedded host interface's by name, no method of ours (no id: a spec overrides nothing).
        Nothing deeper than a type outside the host, which may hold any name, as `member`'s. shortcut: a host method at
        its depth is kept, though the outside type may hold its name too (Go's: ambiguous); to read the module cache if
        a host's `overrides` mislead."""
        found: dict[str, list[str] | None] = {}  # None: a field, or several at one depth
        for depth in embedding(key):
            here: dict[str, list[tuple[list[str] | None, bool]]] = defaultdict(list)  # (its ids, several paths)
            for k, several in depth.types.items():
                for name, ids in declared_methods.get(k, {}).items():
                    here[name].append((ids, several))
                for name in interface(k).names if kinds.get(k) == "interface" else ():
                    here[name].append(([], several))
                for name in fields.get(k, (0, {}))[1]:
                    here[name].append((None, several))
            for name, candidates in here.items():
                (ids, several), *others = candidates
                found.setdefault(name, None if others or several else ids)
            if depth.outside:
                break
        return {name: ids for name, ids in found.items() if ids is not None}

    # T-0128: a type implements an interface when its methods hold the interface's method set (Go's are implicit), and
    # each of them `overrides` the interface's own spec of its name, by name (INFERRED), as T-0081's.
    # shortcut: by the names, not the signatures; to compare them if a host's `overrides` mislead.
    types = {key: implementing(key) for key in sorted(kinds) if kinds[key] != "interface"}
    typed_by: dict[str, set[tuple[str, str, str]]] = defaultdict(set)  # a method's name -> the types that have one
    for key, by_name in types.items():
        for name in by_name:
            typed_by[name].add(key)
    overridden = set()
    for key in sorted(specs):
        if kinds.get(key) != "interface" or not (names := method_set(key)):
            continue
        for t in sorted(set.intersection(*(typed_by.get(n, set()) for n in names))):
            for name, targets in sorted(specs[key].items()):
                for i in types[t][name] if len(targets) == 1 else ():
                    if (i, targets[0]) not in overridden:  # a promoted method, once for all its types
                        overridden.add((i, targets[0]))
                        link(i, targets[0], "overrides", *method_place[i], False)

    for fi, ((rel, fid, f, held), scope) in enumerate(zip(files, scopes, strict=True)):
        folder = _folder(rel)
        for u in f.uses:
            owner = held[u.owner] if u.owner else fid
            if u.kind == "reference":
                if u.on is None:
                    targets = classes_of((folder, f.package, u.name))
                elif u.on in scope and scope[u.on]:
                    targets = classes_of((*scope[u.on], u.name))
                else:
                    targets = []
                if len(targets) == 1 and targets[0] != owner:
                    link(owner, targets[0], "references", rel, u.line, True)
                continue
            sure = True
            if u.kind == "call":
                targets = [] if u.local else functions.get((folder, f.package, u.name), [])
                # a package variable called holds a function (`var Hook = func() {..}`): `local`, as a local one
                verdict = "local" if u.local or not targets and (folder, f.package, u.name) in variables else \
                    "external" if not targets else None
            elif u.on in scope:  # `pkg.F()`
                targets = functions.get((*scope[u.on], u.name), []) if scope[u.on] else []
                verdict = "local" if not targets and scope[u.on] and (*scope[u.on], u.name) in variables else \
                    "external" if not targets else None
            else:  # a send on a variable or a value: by its receiver's type (T-0119), else by the name alone
                t = type_of(u.receiver, fi)
                found = member(t, u.name) if t and t[0] == "host" else None
                if t == OUTSIDE or found == OUTSIDE:  # `t.Run()` on a `testing.T`, a method promoted from one
                    targets, verdict = [], "external"
                elif found and found[0] == "method":
                    targets, verdict = found[1], None
                elif found and found[0] == "field" and (found[1] == FUNC or found[1] and found[1][0] == "host" and
                                                        kinds.get(found[1][1:]) == "func"):
                    targets, verdict = [], "local"  # a call through a field of function type: `s.handler()`
                else:
                    # shortcut: a spec settles no tie here, where T-0081's does (several candidates that all override
                    # it); to add if a host's sends by name on an interface's names stay ambiguous.
                    targets, sure = callables.get(u.name, []), False
                    verdict = "external" if not targets else "common" if u.name in COMMON else None
            # shortcut: a package's two definitions of one name (`file_unix.go`, `file_windows.go`) leave its calls
            # ambiguous; to choose by the build constraints or the OS if a host's calls suffer.
            verdict = verdict or ("ambiguous" if len(targets) > 1 else "ours" if sure else "ours?")
            sites.append({"verdict": verdict, "file": rel, "line": u.line, "name": u.name, "text": u.text})
            if verdict in ("ours", "ours?") and targets[0] != owner:
                link(owner, targets[0], "calls", rel, u.line, sure)
    return {"nodes": nodes, "links": links, "sites": sites, "generated": marked}

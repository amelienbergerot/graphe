"""The Go reader (T-0118, ADR 0003's dedicated reader on gitea's proof): tree-sitter-go, its nodes of interest
selected by one query and read in order, with the scopes the generic reader's captures could not carry.

Its nodes are the generic reader's for Go (T-0031): a function `f`, a method `T.m` by its receiver's type, a class
per `type` declaration, one node per kind and name in a file. Its links are resolved by Go's own scopes:
- a bare call `F()` by the file's package (its folder and its `package` clause), `EXTRACTED`; one it does not define
  (a builtin: `len`, `string(b)`) is `external`;
- `pkg.F()` and `pkg.T{}` by the file's imports: a host package by its folder (the import path less the module's,
  `go.mod`), `EXTRACTED`; a package outside the host is `external`, never linked by name;
- a local name (a parameter, its receiver, `:=`, `var`, `range`), where its block sees it (T-0119), is a variable, no
  package;
- any other send (`ctx.Tr()` on a receiver of unknown type) by the name alone over the host's functions and methods
  (`INFERRED`), as the generic reader did, until a receiver's type is read (T-0119).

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
# The nodes a local name's scope ends with (T-0119): a block, a statement whose header declares (`if x := ..`), a case,
# a function; a function type's parameters (`cb func(user U)`) declare nothing the body sees.
SCOPES = {"source_file", "function_declaration", "method_declaration", "func_literal", "function_type", "block",
          "if_statement", "for_statement", "expression_switch_statement", "type_switch_statement", "select_statement",
          "expression_case", "type_case", "default_case", "communication_case"}
READ = ("package_clause", "import_spec", "type_alias", "function_declaration", "method_declaration", "type_spec",
        "call_expression", "type_conversion_expression", "composite_literal", "field_declaration", *DECLARING)
QUERY = tree_sitter.Query(GRAMMAR, "[" + " ".join(f"({t})" for t in READ) + "] @node")


class Definition(NamedTuple):
    kind: str  # function, method, class
    name: str  # `f`, `T.m`, `T`
    line: int


class Use(NamedTuple):
    kind: str  # call (`F()`), send (`x.F()`), reference (`T{}`, an embedded field)
    name: str
    line: int
    owner: Definition | None  # None: the file
    text: str  # what is used, up to its name (`pkg.F`)
    on: str | None = None  # the name it is sent on (`x` of `x.F()`, `pkg` of `pkg.T{}`), unless a local variable's
    local: bool = False  # a bare call to a local variable (`fn()`)


class File(NamedTuple):
    definitions: list[Definition]
    uses: list[Use]
    generated: bool
    package: str  # its `package` clause
    imports: dict[str, str | None]  # an import's path -> its alias (`_` and `.` included), None without one
    aliases: dict[str, tuple[str | None, str]]  # a type alias `A = pkg.B` -> (`pkg`, or None in its package, `B`)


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


def read(file: str, source: bytes) -> File:
    """A file's definitions and uses, each use with its owner, as the generic reader found them for Go."""
    root = tree_sitter.Parser(GRAMMAR).parse(source).root_node
    package, imports, aliases = "", {}, {}
    definitions: dict[tuple[str, str], Definition] = {}
    uses: list[tuple[Use, int]] = []  # each with the position of its name, or of the name it is sent on
    # The local names (a receiver, parameters, `:=`, `var`, `range`), each where it is seen (T-0119): from its
    # declaration, or its function's start for a parameter, to its scope's end. Its uses are checked once all are known.
    names: dict[str, list[tuple[int, int]]] = defaultdict(list)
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
        field = DECLARING.get(kind)
        scope = node if kind == "type_switch_statement" else node.parent if field else None
        while scope is not None and scope.type not in SCOPES:
            scope = scope.parent
        if scope is not None and scope.type != "source_file":  # a package's own names are no local ones
            for named in node.children_by_field_name(field):
                seen = scope.start_byte if kind in PARAMETERS else \
                    named.end_byte if kind == "type_switch_statement" else node.end_byte
                for n in [named] if named.type == "identifier" else named.named_children:
                    if n.type == "identifier":
                        names[_text(n)].append((seen, scope.end_byte))
        used = None  # (kind, name node, the name it is on)
        if kind == "call_expression" and (called := node.child_by_field_name("function")) is not None:
            if called.type == "identifier":
                used = ("call", called, None)
            elif called.type == "selector_expression" and \
                    (selected := called.child_by_field_name("field")) is not None and selected.type == "field_identifier":
                operand = called.child_by_field_name("operand")
                used = ("send", selected, _text(operand) if operand is not None and operand.type == "identifier" else None)
        elif kind == "type_conversion_expression":  # `g[int](1)`: a generic function's call
            t = node.child_by_field_name("type")
            if t is not None and t.type == "generic_type" and (g := t.child_by_field_name("type")) is not None \
                    and g.type == "type_identifier":
                used = ("call", g, None)
        elif kind == "composite_literal":
            on, t = _type_name(node.child_by_field_name("type"))
            used = ("reference", t, on) if t is not None else None
        elif kind == "field_declaration" and node.child_by_field_name("name") is None:  # an embedded field
            t = node.child_by_field_name("type")
            if t is not None and t.type == "pointer_type":
                t = t.named_children[0] if t.named_children else None
            on, t = _type_name(t) if t is not None and t.type != "generic_type" else (None, None)
            used = ("reference", t, on) if t is not None else None
        if used and used[1] is not None and not used[1].is_missing:
            role, name_node, on = used
            text = re.sub(r"\s+", "", source[node.start_byte:name_node.end_byte].decode("utf-8", "replace"))[:60]
            uses.append((Use(role, _text(name_node), name_node.start_point[0] + 1, owner, text, on), node.start_byte))

    def local(name: str | None, at: int) -> bool:
        return any(seen <= at < end for seen, end in names.get(name, ()))

    # a send on a local name is on a variable, no package; a bare call to one calls a variable
    scoped = [u._replace(on=None) if u.kind == "send" and local(u.on, at) else
              u._replace(local=True) if u.kind == "call" and local(u.name, at) else u for u, at in uses]
    return File(list(definitions.values()), scoped, _marked(root, source), package, imports, aliases)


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
    for rel, f in zip(rels, results, strict=True):
        fid = node(_id(rel), rel.rsplit("/", 1)[-1], "file", rel, 1, rel)
        held = {d: node(f"{fid}_{_id(d.name)}", d.name if d.kind == "class" else f"{d.name}()", d.kind, rel, d.line,
                        d.name) for d in f.definitions}
        in_file = {d.name: i for d, i in held.items() if d.kind == "class"}
        folder = _folder(rel)
        packages[folder].add(f.package)
        for d, i in held.items():
            cls = d.name.rsplit(".", 1)[0] if d.kind == "method" else None
            # a method's class holds it when it is defined in the same file (Go's type is often in another one)
            link(in_file.get(cls, fid), i, "contains", rel, d.line, True)
            if d.kind != "class":
                callables[d.name.rsplit(".", 1)[-1]].append(i)
            if d.kind != "method":
                (classes if d.kind == "class" else functions)[folder, f.package, d.name].append(i)
        files.append((rel, fid, f, held))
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

    def declared(key: tuple[str, str, str]) -> list[str]:
        # an alias of an alias; a cycle stops. shortcut: a chain longer than 8 is not followed; to raise if a host has one
        for _ in range(8):
            if key in classes or key not in aliased:
                return classes.get(key, [])
            key = aliased[key]
        return []

    for (rel, fid, f, held), scope in zip(files, scopes, strict=True):
        folder = _folder(rel)
        for u in f.uses:
            owner = held[u.owner] if u.owner else fid
            if u.kind == "reference":
                if u.on is None:
                    targets = declared((folder, f.package, u.name))
                elif u.on in scope and scope[u.on]:
                    targets = declared((*scope[u.on], u.name))
                else:
                    targets = []
                if len(targets) == 1 and targets[0] != owner:
                    link(owner, targets[0], "references", rel, u.line, True)
                continue
            sure = True
            if u.kind == "call":
                targets = [] if u.local else functions.get((folder, f.package, u.name), [])
                verdict = "local" if u.local else "external" if not targets else None
            elif u.on in scope:  # `pkg.F()`
                targets = functions.get((*scope[u.on], u.name), []) if scope[u.on] else []
                verdict = "external" if not targets else None
            else:  # a send on a variable or a value: by the name alone, as the generic reader's
                targets, sure = callables.get(u.name, []), False
                verdict = "external" if not targets else "common" if u.name in COMMON else None
            # shortcut: a package's two definitions of one name (`file_unix.go`, `file_windows.go`) leave its calls
            # ambiguous; to choose by the build constraints or the OS if a host's calls suffer.
            verdict = verdict or ("ambiguous" if len(targets) > 1 else "ours" if sure else "ours?")
            sites.append({"verdict": verdict, "file": rel, "line": u.line, "name": u.name, "text": u.text})
            if verdict in ("ours", "ours?") and targets[0] != owner:
                link(owner, targets[0], "calls", rel, u.line, sure)
    return {"nodes": nodes, "links": links, "sites": sites, "generated": marked}

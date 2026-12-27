"""The code graph, Python side: modules, classes, functions and calls.

Read by Python's ast. A call is linked to its target when its receiver has
a known type: an annotation (parameter, variable, attribute, dataclass
field, return), a construction (`x = Class(...)`, `self.x = Class(...)`),
an iteration over a typed container, an inferred return
(`return Class(...)`). Failing that, a name borne by a single one of our
functions is linked by the name alone (INFERRED); borne by several, it stays
unlinked and counts as `ambiguous`.

`graphe check` reads the classification of each call in the sites of its
contribution (`contribute`).

T-0026: each file's parse and definitions are kept in graphe/cache, keyed by
this file, the Python version, the path, the import name and the content; the
resolution across modules is redone at each build.

T-0096: a module is imported by its import name (`import_names`: `src/graphe/core.py`
is `graphe.core`); its node keeps its path's name. `import a.b.c` binds `a` and links
`a.b` and `a.b.c` (`as d`: not `a`); `a.b`, and `from a import b`, is the submodule
unless the package binds `b` otherwise, its own import of it winning over a fallback
beside it (`_submodule`). A name two modules bear resolves to neither (`shortcut:`).
T-0100: an import through a leading folder without `__init__.py` resolves by the
module's path (`import_keys`), when no import name is that name.

T-0099: a function nested in another is no candidate for `x.f()` by the name
alone, nor for the alert of a call not linked to one of our names; a bare `f()`
where it is visible still reaches it.

T-0191: a method `overrides` each method of its name in its class's bases, a
concrete one too, so `callers` lists the calls sent to the base. The context of a
call to an overridden method says which overrides it may run: `on C`, `C`'s and its
subclasses', `C` the receiver's class (its id); `exact`, none (`_receiver`).

T-0194: `NAME` after `from m import NAME`, and `m.NAME`, use the variable or constant
of the host's module `m`, through the modules that re-export it (`_imported_use`). The
core draws the variables' nodes, so it draws these links (`reads`, `writes`) too.

T-0202: a property with a setter has its getter's type; `x.__class__()` and `type(x)()` build an object of `x`'s class;
what the wrapper of a method's decorator sets on `self` is an attribute of the method's class (`_wrapped`).

T-0204: a name a module does not bind itself is looked for in the modules it imports by `*` (`_starred`), which bring the
names of their `__all__`, or without one all but those with a leading underscore. A name that a module outside the host, or
an `__all__` not read, may bring too has no type.
"""

from __future__ import annotations

import ast
import builtins
import hashlib
import math
import os
import pickle
import re
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path

from graphe import root
from graphe.root import ROOT

BUILTINS = set(dir(builtins))
# The methods of the containers we know how to type: what they return.
TO_ELEMENT = {"get", "pop", "setdefault", "__getitem__"}
TO_CONTAINER = {"values", "copy", "keys"}
CONSTRUCTORS = {"__init__", "__new__"}  # a construction is a `uses` of its class: no call to a base's runs another's


def files() -> list[Path]:
    return root.files(".py")


def _id(text: str) -> str:
    return re.sub(r"\W", "_", text).lower()


@dataclass(eq=False)
class Function:
    id: str
    name: str
    qualname: str
    module: Module
    cls: Class | None
    parent: Function | None
    node: ast.FunctionDef | ast.AsyncFunctionDef
    locals: dict[str, list] = field(default_factory=lambda: defaultdict(list))
    # T-0202: what the wrappers a decorator returns set on their first parameter, as a class's attributes
    wrapped: dict[str, list] = field(default_factory=lambda: defaultdict(list))

    @property
    def decorators(self) -> set[str]:
        return {d.id if isinstance(d, ast.Name) else d.attr for d in self.node.decorator_list
                if isinstance(d, (ast.Name, ast.Attribute))}


@dataclass(eq=False)
class Class:
    id: str
    name: str
    qualname: str
    module: Module
    node: ast.ClassDef
    methods: dict[str, Function] = field(default_factory=dict)
    # name -> [(expression, "annotation" | "value", the function where it is written)]
    attributes: dict[str, list] = field(default_factory=lambda: defaultdict(list))
    # The fields annotated in the class body (a dataclass): name -> line.
    fields: dict[str, int] = field(default_factory=dict)


@dataclass(eq=False)
class Module:
    id: str
    name: str  # the path's name (`src.graphe.core`), that of the node
    rel: str
    import_name: str  # T-0096: the name it is imported by (`graphe.core`), import_names
    tree: ast.Module
    functions: dict[str, Function] = field(default_factory=dict)
    classes: dict[str, Class] = field(default_factory=dict)
    imports: dict[str, tuple] = field(default_factory=dict)
    variables: dict[str, list] = field(default_factory=lambda: defaultdict(list))
    rebound: set[str] = field(default_factory=set)  # T-0191: the names a function declares `global` or `nonlocal`


def _store(entry: Path, value: tuple) -> None:
    """Writes alongside then replaces: a build that reads at the same time never sees half an entry."""
    temporary = entry.with_suffix(f".{os.getpid()}.tmp")
    try:
        data = pickle.dumps(value, protocol=pickle.HIGHEST_PROTOCOL)
        if not entry.parent.is_dir():  # outside git even in a host without `graphe install` (pytest's way)
            entry.parent.mkdir(parents=True)
            (entry.parent / ".gitignore").write_text("*\n", encoding="utf-8")
        temporary.write_bytes(data)
        os.replace(temporary, entry)
    # shortcut: a tree too deep for pickle is read again at each build; raise the recursion limit if one is slow.
    except RecursionError:
        pass
    except OSError:  # the entry open by another build (Windows), a full disk: the cache is only a gain
        temporary.unlink(missing_ok=True)


def _load(entry: Path | None) -> tuple | None:
    """A module's definitions from the cache, or None. The cache is the host's (graphe/), like its extensions,
    which graphe runs too."""
    if entry is None:
        return None
    try:
        return pickle.loads(entry.read_bytes())
    except Exception:  # absent, unreadable, or written by another build at this instant
        return None


def _module_name(rel: str) -> str:
    name = rel.removesuffix(".py").replace("/", ".")
    return name.removesuffix(".__init__")


def import_names(rels: list[str]) -> dict[str, str]:
    """T-0096: each file's import name, the name it is imported by: its path without its leading folders that are no
    package (a package: a folder that holds an `__init__.py` among `rels`). `src/graphe/core.py` is `graphe.core`,
    `tools/outil.py` is `outil`, `pkg/sub/x.py` `pkg.sub.x` (`sub/` a namespace package inside `pkg`)."""
    packages = {rel.rpartition("/")[0] for rel in rels if rel.rpartition("/")[2] == "__init__.py"}
    names = {}
    for rel in rels:
        parts = rel.removesuffix(".py").split("/")
        start = 0
        while start < len(parts) - 1 and "/".join(parts[:start + 1]) not in packages:
            start += 1
        names[rel] = ".".join(parts[start:]).removesuffix(".__init__")
    return names


def import_keys(names: dict[str, str]) -> dict[str, str | None]:
    """The file each name imports, None when two files bear it: the import names (`import_names`), then, T-0100, the
    path's name of a file whose leading folders were left out, unless an import name already is that name: an import
    through a leading namespace package (PEP 420, Django's `tests.sphinx_tests...`) resolves."""
    # shortcut: a name two modules bear resolves to neither, by import name or by path (none in Django, Grid Zero or
    # graphe); resolve by the importer's nearest when a host imports such a name.
    keys: dict[str, str | None] = {}
    for rel, name in names.items():
        keys[name] = None if name in keys else rel
    paths: dict[str, str | None] = {}
    for rel, name in names.items():
        if (path := _module_name(rel)) != name and path not in keys:
            paths[path] = None if path in paths else rel
    return keys | paths


class Reader:
    """All our modules read, and each call classified."""

    def __init__(self, paths: list[Path] | None = None, root: Path = ROOT, cache: Path | None = None) -> None:
        self.root = root
        self.modules: dict[str, Module] = {}  # by path
        self.skipped: dict[str, str] = {}  # the files that do not parse, with their reason (T-0155)
        # T-0026: a module's definitions, read from its file alone: path -> (module, its classes and
        # functions in reading order, or None if to read, the cache file)
        read: dict[str, tuple] = {}
        tool = hashlib.sha256(Path(__file__).read_bytes() + sys.version.encode()).digest()
        paths = paths if paths is not None else files()
        names = import_names([path.relative_to(root).as_posix() for path in paths])
        for path in paths:
            rel = path.relative_to(root).as_posix()
            content = path.read_bytes()
            # the import name in the key: the relative imports are resolved by it, and an `__init__.py` changes it
            key = tool + rel.encode() + b"\0" + names[rel].encode() + b"\0" + content
            entry = cache / f"{hashlib.sha256(key).hexdigest()[:32]}.pickle" if cache else None
            if cached := _load(entry):
                m, classes, functions = cached
            else:
                try:
                    tree = ast.parse(content, filename=rel)
                except (SyntaxError, ValueError) as e:  # ValueError: a null byte
                    print(f"graphe: {rel} does not parse, skipped ({e})", file=sys.stderr)
                    self.skipped[rel] = "does not parse (python)"
                    continue
                m, classes, functions = Module(_id(rel.removesuffix(".py")), _module_name(rel), rel, names[rel],
                                               tree), None, None
            self.modules[rel] = m
            read[rel] = (m, classes, functions, entry)
        # a file that does not parse bears its name too, as in the core
        self._by_import = {name: self.modules.get(rel) if rel else None for name, rel in import_keys(names).items()}
        self.functions: list[Function] = []
        self.classes: list[Class] = []
        for m in self.modules.values():
            _, classes, functions, entry = read[m.rel]
            if classes is None:
                first_class, first_function = len(self.classes), len(self.functions)
                self._read_module(m)
                classes, functions = self.classes[first_class:], self.functions[first_function:]
                if entry is not None:
                    _store(entry, (m, classes, functions))
            else:
                self.classes += classes
                self.functions += functions
        if cache is not None and cache.is_dir():  # the entries of files gone or changed
            used = {e.name for *_, e in read.values()}
            for p in cache.glob("*.pickle"):
                if p.name not in used:
                    try:
                        p.unlink(missing_ok=True)
                    except OSError:  # open by another build (Windows)
                        pass
        # the candidates of `x.f()` by name: T-0099, a nested function is no attribute of anything
        # shortcut: a nested function assigned to an attribute (Django's `self.save_m2m = save_m2m`) is left out too;
        # follow such assignments if a host's `x.f()` misses them.
        self.by_name: dict[str, list[Function]] = defaultdict(list)
        for f in self.functions:
            if f.parent is None:
                self.by_name[f.name].append(f)
        self.class_names = {c.name for c in self.classes}
        self._field_ids: dict[tuple[str, str], str] = {}
        self._make_ids_unique()
        # T-0026: what holds a nested class, a table rather than a scan of every class per class (Django: 1.7 s)
        self._holders: dict[tuple, str] = {}
        for holder in [*self.classes, *self.functions]:
            self._holders.setdefault((id(holder.module), holder.qualname), holder.id)
        self.nodes: list[dict] = []
        self.links: list[dict] = []
        self.sites: list[dict] = []
        self._memo: dict = {}
        self._in_progress: set = set()
        self._overridden: set[str] = set()  # T-0191: the methods a subclass's overrides
        # T-0194: file -> (the file and the name of another module's variable it uses, the relation, the line), for the
        # core, which draws the variables' nodes and takes this off the file's
        self._imported_uses: dict[str, list[list]] = defaultdict(list)
        self._properties = {f.name for f in self.functions if {"property", "cached_property"} & f.decorators}
        self._variable_names = {name for m in self.modules.values() for name in (*m.variables, *m.imports)}
        self._emit()

    def _make_ids_unique(self) -> None:
        """T-0193: `Atomic` and `atomic`, `run_one` and `run`'s nested `one` have one id, which would merge them: the
        second takes a number, as in the generic reader. The functions first: they kept the id until then. A name
        defined again (an `if`, a property's setter) stays one node."""
        taken: dict[str, tuple[str, str]] = {}

        def unique(base: str, rel: str, qualname: str) -> str:
            id_, n = base, 2
            while taken.setdefault(id_, (rel, qualname)) != (rel, qualname):
                id_, n = f"{base}_{n}", n + 1
            return id_

        for m in self.modules.values():
            m.id = unique(m.id, m.rel, "")
        for f in self.functions:
            f.id = unique(f.id, f.module.rel, f.qualname)
        for c in self.classes:
            joined, c.id = c.id, unique(c.id, c.module.rel, c.qualname)
            for name in c.fields:  # from the id as joined, as the methods': a class that takes a number moves alone
                base = f"{joined}_{_id(name)}" + ("_field" if name in c.methods or name in self.class_names else "")
                self._field_ids[c.id, name] = unique(base, c.module.rel, f"{c.qualname}.{name}")

    # ---------- reading the definitions

    def _read_module(self, m: Module) -> None:
        for node in m.tree.body:
            self._read_import(m, node)
        for node in self._statements(m.tree.body):
            if isinstance(node, (ast.Assign, ast.AnnAssign)):
                self._note_assignment(m.variables, node, None)
        self._read_body(m, m.tree.body, m.id, "", None, None)

    @staticmethod
    def _import_entries(m: Module, node: ast.stmt) -> dict[str, tuple]:
        if isinstance(node, ast.Import):
            entries = {a.asname or a.name.split(".")[0]: ("module", a.name if a.asname else a.name.split(".")[0])
                       for a in node.names}
            # T-0096: `import a.b.c` (`as d` or not) imports `a.b` and `a.b.c` too: kept under their dotted names,
            # which no name reads, for their links.
            # shortcut: `import a.b as c` links `a.b`, not `a`: a key `a` would bind the name `a`, which `as` does not;
            # to give the links their own list if a host's `imports` suffer.
            for a in node.names:
                parts = a.name.split(".")
                entries.update({".".join(parts[:i]): ("module", ".".join(parts[:i])) for i in range(2, len(parts) + 1)})
            return entries
        if isinstance(node, ast.ImportFrom):
            base = node.module or ""
            if node.level:
                package = m.import_name.split(".") if m.rel.endswith("__init__.py") else m.import_name.split(".")[:-1]
                package = package[:len(package) - node.level + 1]
                base = ".".join(package + ([base] if base else []))
            return {a.asname or a.name: ("symbol", base, a.name) for a in node.names}
        return {}

    def _read_import(self, m: Module, node: ast.stmt) -> None:
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            m.imports.update(self._import_entries(m, node))
        elif isinstance(node, (ast.If, ast.Try)):
            for sub in [*node.body, *getattr(node, "orelse", []), *getattr(node, "finalbody", []),
                        *[s for h in getattr(node, "handlers", []) for s in h.body]]:
                self._read_import(m, sub)

    def _read_body(self, m: Module, body: list, parent_id: str, prefix: str, cls: Class | None,
                   function: Function | None) -> None:
        for node in self._definitions(body):
            if isinstance(node, ast.ClassDef):
                qual = prefix + node.name
                c = Class(f"{m.id}_{_id(qual)}", node.name, qual, m, node)
                self.classes.append(c)
                if function is None and cls is None:
                    m.classes[node.name] = c
                elif function is not None:
                    function.locals[node.name].append((c, "class", function, (node.lineno, None)))
                elif cls is not None:
                    cls.attributes[node.name].append((node, "class", None))
                for sub in node.body:
                    if isinstance(sub, (ast.Assign, ast.AnnAssign)):
                        self._note_assignment(c.attributes, sub, None)
                    if isinstance(sub, ast.AnnAssign) and isinstance(sub.target, ast.Name):
                        c.fields[sub.target.id] = sub.lineno
                self._read_body(m, node.body, c.id, qual + ".", c, None)
            else:
                qual = prefix + node.name
                f = Function(f"{m.id}_{_id(qual)}", node.name, qual, m, cls, function, node)
                self.functions.append(f)
                if function is not None:
                    function.locals[node.name].append((f, "def", function, (node.lineno, None)))
                if function is None:
                    if cls is not None:
                        # T-0202: a property is its getter, not the setter that follows under the same name.
                        # shortcut: a subclass's `@Base.x.setter` alone still hides `Base.x`'s getter: `x` has no type
                        # there; to follow it to the base if a host writes many.
                        if not (node.name in cls.methods and {"setter", "deleter"} & f.decorators):
                            cls.methods[node.name] = f
                    else:
                        m.functions[node.name] = f
                self._read_locals(f)
                self._read_body(m, node.body, f.id, qual + ".", None, f)

    @staticmethod
    def _statements(body: list):
        """The statements of a body, including under an if or a try, without
        entering the defs and classes."""
        stack = list(body)
        while stack:
            node = stack.pop(0)
            yield node
            if isinstance(node, (ast.If, ast.Try, ast.With, ast.For, ast.While)):
                stack[0:0] = [*node.body, *getattr(node, "orelse", []), *getattr(node, "finalbody", []),
                              *[s for h in getattr(node, "handlers", []) for s in h.body]]

    @staticmethod
    def _definitions(body: list):
        """The defs and classes of a body, including under an if or a try."""
        stack = list(body)
        while stack:
            node = stack.pop(0)
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                yield node
            elif isinstance(node, (ast.If, ast.Try, ast.With, ast.For, ast.While)):
                stack[0:0] = [*node.body, *getattr(node, "orelse", []), *getattr(node, "finalbody", []),
                              *[s for h in getattr(node, "handlers", []) for s in h.body]]

    @staticmethod
    def _note_assignment(table: dict, node: ast.stmt, function: Function | None, location: tuple = ()) -> None:
        if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            table[node.target.id].append((node.annotation, "annotation", function, *location))
        elif isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name):
                    table[target.id].append((node.value, "value", function, *location))

    def _read_locals(self, f: Function) -> None:
        # Each source of a local variable bears its location: (line, None)
        # for an assignment, (start, end) for a comprehension variable.
        a = f.node.args
        params = [*a.posonlyargs, *a.args, *a.kwonlyargs]
        start = (f.node.lineno, None)
        for i, p in enumerate(params):
            if p.annotation is not None:
                f.locals[p.arg].append((p.annotation, "annotation", f, start))
            elif i == 0 and f.cls is not None and f.parent is None and "staticmethod" not in f.decorators:
                f.locals[p.arg].append(
                    (f.cls, "class" if "classmethod" in f.decorators else "instance", f, start))
        own = list(self._own_nodes(f.node))  # T-0026: walked once, not twice (Django: 4.4 million nodes)
        globals_ = {name for n in own if isinstance(n, ast.Global) for name in n.names}
        f.module.rebound.update(name for n in own if isinstance(n, (ast.Global, ast.Nonlocal)) for name in n.names)
        for node in own:
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                for local, imp in self._import_entries(f.module, node).items():
                    f.locals[local].append((imp, "import", f, (node.lineno, None)))
                    if local in globals_:  # a module loaded later, by `global` in a function
                        f.module.imports[local] = imp
            elif isinstance(node, (ast.Assign, ast.AnnAssign)):
                location = (node.lineno, None)
                self._note_assignment(f.locals, node, f, (location,))
                targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                for target in targets:
                    if isinstance(target, ast.Tuple):
                        for i, el in enumerate(target.elts):
                            if isinstance(el, ast.Name):
                                f.locals[el.id].append(((node.value, i), "unpacked", f, location))
                    self._note_attribute(f, target, node)
            elif isinstance(node, (ast.For, ast.AsyncFor)):
                self._note_iteration(f, node.target, node.iter, (node.lineno, None))
            elif isinstance(node, (ast.ListComp, ast.SetComp, ast.GeneratorExp, ast.DictComp)):
                for g in node.generators:
                    self._note_iteration(f, g.target, g.iter, (node.lineno, node.end_lineno))
            elif isinstance(node, (ast.With, ast.AsyncWith)):
                for item in node.items:
                    if isinstance(item.optional_vars, ast.Name):
                        f.locals[item.optional_vars.id].append(
                            (item.context_expr, "value", f, (node.lineno, None)))
            elif isinstance(node, ast.NamedExpr):
                f.locals[node.target.id].append((node.value, "value", f, (node.lineno, None)))

    def _note_attribute(self, f: Function, target: ast.expr, node: ast.stmt) -> None:
        """`self.x = ...` or `self.x: T = ...` in a method: an attribute of
        the class; in a wrapper a decorator returns, kept for `_wrapped`."""
        if not (isinstance(target, ast.Attribute) and isinstance(target.value, ast.Name)):
            return
        method, returned = f, f.parent is not None
        while method.parent is not None:
            # each function returns the next by its name and nothing else: `tag(func=None)`, which returns `deco` or
            # `deco(func)`, may hand `deco` the function it marks, not an object
            values = [n.value for n in self._own_nodes(method.parent.node) if isinstance(n, ast.Return)]
            returned &= bool(values) and all(isinstance(v, ast.Name) and v.id == method.name for v in values)
            method = method.parent
        if method.cls is None and not returned:
            return
        args = (method if method.cls else f).node.args  # `def inner(self): self.x = ..; func(self)` in a decorator
        first = (args.posonlyargs + args.args)[:1]
        if not first or first[0].arg != target.value.id:
            return
        attributes = method.cls.attributes if method.cls else method.wrapped
        if isinstance(node, ast.AnnAssign):
            attributes[target.attr].append((node.annotation, "annotation", f))
        else:
            attributes[target.attr].append((node.value, "value", f))

    @staticmethod
    def _note_iteration(f: Function, target: ast.expr, iterable: ast.expr, location: tuple) -> None:
        if isinstance(target, ast.Name):
            f.locals[target.id].append((iterable, "element", f, location))
        elif isinstance(target, ast.Tuple):
            for i, el in enumerate(target.elts):
                if isinstance(el, ast.Name):
                    f.locals[el.id].append(((iterable, i), "unpacked_element", f, location))

    @staticmethod
    def _own_nodes(node: ast.AST):
        """The nodes of a function, without those of its nested functions and
        classes (lambdas belong to it)."""
        stack = list(ast.iter_child_nodes(node))
        while stack:
            n = stack.pop()
            yield n
            if not isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                stack.extend(ast.iter_child_nodes(n))

    # ---------- the types

    def _module(self, name: str) -> Module | None:
        return self._by_import.get(name)

    def _submodule(self, package: Module, name: str) -> Module | None:
        """T-0096: `package.name` as the submodule (`pkg.a`, `from pkg import a`), unless the package binds `name`
        itself: a def, a class, a variable, an import of something else than that submodule (`from .x import g as
        name`). The package's own import of it (`from . import name`, `import pkg.name`) wins over its other bindings,
        a fallback beside it (`except ImportError: name = None`) for one."""
        sub = self._module(f"{package.import_name}.{name}")
        if sub is None:
            return None
        own = (("symbol", package.import_name, name), ("module", sub.import_name))
        # shortcut: the order is not read, so `from . import a` then `a = a.f` still takes `a` for the submodule; to
        # follow the package's statements in order if a host rebinds a submodule's name so.
        if package.imports.get(name) in own or package.imports.get(sub.import_name) in own:
            return sub
        bound = name in package.imports or name in package.functions or name in package.classes \
            or name in package.variables or self._starred(package, name) == {sub}
        return None if bound else sub

    def _stars(self, m: Module) -> tuple[dict[str, float], list[tuple], set[str]]:
        """T-0204: the last line where a module binds each name itself; its `import *`, the last first: (line, the
        module's name, whether no `if` nor `try` holds it); the names it deletes.
        shortcut: a module whose only `import *` are under a `with` (`suppress(ImportError)`) or a loop is read as one
        without, as `_read_import` does not enter these; to enter them if a host imports so."""
        def compute():
            lines: dict[str, float] = defaultdict(int)
            for name, line in [*self._bound(m.tree), *((d.name, d.lineno) for d in self._definitions(m.tree.body))]:
                name = name.partition(".")[0]  # `import a.b` binds `a`
                lines[name] = max(line, lines[name])
            lines.update(dict.fromkeys(m.rebound, math.inf))  # `global f` in a function: at any time
            stars = [(n.lineno, self._import_entries(m, n)["*"][1], n in m.tree.body)
                     for n in self._statements(m.tree.body) if isinstance(n, ast.ImportFrom) and n.names[0].name == "*"]
            deleted = {n.id for n in self._own_nodes(m.tree) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Del)
                       and n.lineno >= lines[n.id]}
            return dict(lines), sorted(stars, reverse=True), deleted
        return self._guard(("stars", m.id), compute)

    def _starred(self, m: Module, name: str) -> set:
        """The modules `import *` may bring a name of `m` from, None for what is not seen: one outside the host, an
        `__all__` not read. Empty: `m` binds it itself, or nothing does; several: not known."""
        def compute():
            try:
                return self._givers(m, name, {(m, name)}) - {m}
            # shortcut: a chain of some 300 modules, each importing the next by `*`, settles nothing; to follow it without
            # recursion if a host has one.
            except RecursionError:
                return {None, ...}
        return self._guard(("starred", m.id, name), compute) if "*" in m.imports else set()

    def _givers(self, m: Module, name: str, seen: set, until: float = math.inf) -> set:
        """The modules that may bind `name` as `m` sees it, `m` included: the last binding wins, before the line `until`.
        A star import under an `if` or a `try`, or of what is not seen, does not hide a name `m` binds."""
        lines, stars, _ = self._stars(m)
        own, found = lines.get(name), set()
        for line, base, always in stars:
            if own and own >= line:
                break
            if line > until:
                continue
            target = self._module(base)
            # `...` beside None, several: a file of the host that does not parse, or a name two bear, may bring ours
            given = self._given(target, name, seen) if target else {None, ...} if base in self._by_import else {None}
            if own and (not always or None in given):
                continue
            found |= given
            if always and given and None not in given:
                own = None
                break
        # a package's submodule of that name: loaded after the star import, it hides what this brings. Its own star
        # import (`from .glob import *`, `glob` in it) comes after it.
        sub = self._module(f"{m.import_name}.{name}")
        if found - {m} and sub and found != {sub}:
            return {None, ...}
        return found | ({m} if own else set())

    def _given(self, m: Module, name: str, seen: set) -> set:
        """The modules that may bind the `name` that `from m import *` brings."""
        listed = self._all(m)
        if name.startswith("_") if listed is None else listed is not False and name not in listed:
            return set()
        if (m, name) in seen:  # a cycle: what the module binds itself is there first
            return {m} if name in self._stars(m)[0] else set()
        seen.add((m, name))
        givers = self._givers(m, name, seen)
        if givers == {m} and (name in self._stars(m)[2] or self._leads_back(m, name, seen)):
            return set()
        if listed is False:
            return givers and givers | {None}
        # listed and not bound: a submodule, or bound in a way not read
        return givers or (set() if listed is None else {m} if self._module(f"{m.import_name}.{name}") else {m, None})

    def _leads_back(self, m: Module, name: str, seen: set) -> bool:
        """Whether `m` has `name` by an import from a module that is looking for it (`from p import app` in `p/views.py`,
        and `from .views import *` in `p`): it then brings what is there already."""
        start, passed = (m, name), set()
        while name not in m.functions and name not in m.classes:
            imp = m.imports.get(name, ("",))
            if imp[0] != "symbol":
                return False
            m, name = self._module(imp[1]), imp[2]
            if m is None or (m, name) in passed:
                return False
            if (m, name) in seen:
                return (m, name) != start
            passed.add((m, name))
            givers = self._givers(m, name, seen | passed)
            m = next(iter(givers)) if len(givers) == 1 else None
            if m is None:
                return False
            if (m, name) in seen:
                return (m, name) != start
        return False

    def _all(self, m: Module) -> frozenset | bool | None:
        """The names of a module's `__all__`, those a `+=` under an `if` adds included; None without one; False if not
        read: anything but a list of strings, another module's `__all__` and their sum."""
        def compute():
            names, written = None, 0
            for n in self._statements(m.tree.body):
                if isinstance(n, ast.ImportFrom) and any("__all__" == (a.asname or a.name) for a in n.names):
                    value = ast.Name("__all__")
                elif isinstance(n, (ast.Assign, ast.AnnAssign, ast.AugAssign)) and n.value and any(
                        isinstance(t, ast.Name) and t.id == "__all__" for t in getattr(n, "targets", None) or [n.target]):
                    value, written = n.value, written + 1
                else:
                    continue
                added = self._listed(value, m)
                if added is False or (names is None if isinstance(n, ast.AugAssign) else n not in m.tree.body):
                    return False
                names = names | added if isinstance(n, ast.AugAssign) else added
            # `__all__.append(x)`, `__all__[:] = ..`, `for __all__ in ..`, in a function too
            others = sum(isinstance(n, (ast.Attribute, ast.Subscript)) and self._final_name(n.value) == "__all__"
                         or isinstance(n, ast.Name) and n.id == "__all__" and not isinstance(n.ctx, ast.Load)
                         for n in ast.walk(m.tree))
            return names if others == written else False
        return self._guard(("all", m.id), compute)

    def _listed(self, e: ast.expr, m: Module) -> frozenset | bool:
        """The strings of an `__all__`'s value, False if not read."""
        if isinstance(e, (ast.List, ast.Tuple)):
            parts = [frozenset([x.value]) if isinstance(x, ast.Constant) else
                     self._listed(x.value, m) if isinstance(x, ast.Starred) else False for x in e.elts]
        elif isinstance(e, ast.BinOp) and isinstance(e.op, ast.Add):
            parts = [self._listed(e.left, m), self._listed(e.right, m)]
        else:
            base = None
            if isinstance(e, ast.Name) and m.imports.get(e.id, ("",))[-1] == "__all__":  # `from x import __all__ as e`
                base = m.imports[e.id][1]
            elif isinstance(e, ast.Attribute) and e.attr == "__all__":
                path = ast.unparse(e.value)  # a submodule an `import *` of the package loads, when not imported
                base = ".".join(m.imports.get(path, ("", m.import_name, path))[1:])
            other = self._module(base)
            parts = [other is not None and self._all(other)]
        return False if False in parts or None in parts else frozenset().union(*parts)

    def _from_module(self, m: Module, name: str):
        if "*" not in m.imports or not (givers := self._starred(m, name)):
            return self._own(m, name)
        if len(givers) > 1:
            return None
        [giver] = givers
        if giver is None:
            return ("external", name)
        sub = self._submodule(giver, name)
        return ("module", sub) if sub else self._own(giver, name)

    def _own(self, m: Module, name: str):
        if name in m.functions:
            return ("function", m.functions[name])
        if name in m.classes:
            return ("class", m.classes[name])
        if name in m.imports:
            return self._import(m, m.imports[name], name)
        if name in m.variables:  # guarded like a local: `l = l[1:]` at the top of a module
            return self._guard(("variable", m.id, name), lambda: self._from_sources(m.variables[name], None, m))
        if name in BUILTINS:
            return ("external", name)
        return None

    def _import(self, m: Module, imp: tuple, name: str):
        if imp[0] == "module":
            target = self._module(imp[1])
            return ("module", target) if target else ("external", imp[1])
        target = self._module(imp[1])
        if target is None:
            sub = self._module(f"{imp[1]}.{imp[2]}")
            return ("module", sub) if sub else ("external", f"{imp[1]}.{imp[2]}")
        if sub := self._submodule(target, imp[2]):
            return ("module", sub)
        return self._guard(("import", imp), lambda: self._from_module(target, imp[2]))

    def _guard(self, key, compute):
        if key in self._memo:
            return self._memo[key]
        if key in self._in_progress:
            return None
        self._in_progress.add(key)
        try:
            result = compute()
        finally:
            self._in_progress.discard(key)
        self._memo[key] = result
        return result

    @staticmethod
    def _at_line(sources: list, line: int | None) -> list:
        """The sources of a variable seen from the line where it serves: that
        of the comprehension that encloses it, then the assignments that
        precede, the closest first, then the following ones (a loop)."""
        if line is None:
            return [s for s in sources if len(s) <= 3 or s[3][1] is None]
        inside = [s for s in sources if len(s) > 3 and s[3][1] is not None and s[3][0] <= line <= s[3][1]]
        before = sorted((s for s in sources if len(s) > 3 and s[3][1] is None and s[3][0] <= line),
                        key=lambda s: -s[3][0])
        after = [s for s in sources if len(s) > 3 and s[3][1] is None and s[3][0] > line]
        return inside[::-1] + before + after + [s for s in sources if len(s) <= 3]

    def _from_sources(self, sources: list, f: Function | None, m: Module):
        for source, kind, where, *_ in sources:
            scope = where if where is not None else f
            t = self._source(source, kind, scope, m)
            if t is not None:
                return t
        return None

    def _source(self, source, kind: str, f: Function | None, m: Module):
        if kind == "annotation":
            return self._annotation(source, f, m)
        if kind == "instance":
            return (kind, source, source, True)
        if kind == "class":
            return (kind, source)
        if kind == "def":
            return ("function", source)
        if kind == "import":
            return self._import(m, source, "")
        if kind == "value":
            return self.type_of(source, f, m)
        if kind == "element":
            return self._element(self.type_of(source, f, m))
        if kind == "unpacked_element":
            iterable, i = source
            t = self.type_of(iterable, f, m)
            if t and t[0] == "external":
                return t
            if t and t[0] == "pairs":
                return self._plain(t[1][i]) if i < len(t[1]) else None
            if t and t[0] == "container" and t[2]:
                return self._plain(t[2][i]) if i < len(t[2]) else None
            return None
        if kind == "unpacked":
            value, i = source
            t = self.type_of(value, f, m)
            if t and t[0] == "external":
                return t
            if t and t[0] == "container" and t[2]:
                return self._plain(t[2][i]) if i < len(t[2]) else None
            return None
        return None

    # T-0191: an instance of C known to be of N, a subclass of C, is ("instance", C, N), and ("instance", C, N, True)
    # when it is `self`: a method that returns it returns its receiver's (`clone = self.copy()`, `_result`). N is None
    # when it may be of another class too (`Quiet | Leaf`, `_first`). The links go by C, as before; N tells which
    # overrides a call may run (`_receiver`). T-0202: `x.__class__` is ("class", ..) of the same, and called gives the
    # instance back.
    @staticmethod
    def _plain(t):
        """The type of what is read from an object, a container or a property: no longer the method's `self`."""
        return t[:2] if t and t[0] in ("instance", "class") and t[2:] != (None,) else t

    @staticmethod
    def _narrow(t) -> Class | None:
        return t[2] if len(t) > 2 else t[1]

    @staticmethod
    def _first(types: list):
        """The first type known among those of an expression, its N None if another is an instance of another class.
        shortcut: the sources of a variable are not compared (`if c: x = Quiet()`, `else: x = Leaf()`): the closest
        gives its type, as it gives its link; to compare them by branch if a host's callers miss them."""
        t = next((t for t in types if t), None)
        if t and t[0] in ("instance", "class") and any(x and x[0] == t[0] and Reader._narrow(x) is not Reader._narrow(t)
                                                       for x in types):
            return (*t[:2], None)
        return t

    @staticmethod
    def _element(t):
        if t and t[0] == "container":
            return Reader._plain(t[1])
        if t and t[0] == "pairs":
            return ("container", None, list(t[1]))
        if t and t[0] == "external":
            return ("external", "element")  # what comes out of an object outside the repository is not ours
        return None

    def _annotation(self, a, f: Function | None, m: Module):
        """The type an annotation designates, as an instance."""
        if isinstance(a, ast.Constant) and isinstance(a.value, str):
            try:
                a = ast.parse(a.value, mode="eval").body
            except SyntaxError:
                return None
        if isinstance(a, ast.BinOp) and isinstance(a.op, ast.BitOr):
            return self._first([self._annotation(a.left, f, m), self._annotation(a.right, f, m)])
        if isinstance(a, ast.Subscript):
            head = self._final_name(a.value)
            args = a.slice.elts if isinstance(a.slice, ast.Tuple) else [a.slice]
            if head in ("Optional", "ClassVar", "Final", "Annotated"):
                return self._annotation(args[0], f, m)
            if head == "Union":
                return self._first([self._annotation(x, f, m) for x in args])
            if head in ("list", "List", "set", "Set", "frozenset", "Sequence", "Iterable", "Iterator", "deque",
                        "Generator", "Collection", "MutableSequence"):
                return ("container", self._annotation(args[0], f, m), None)
            if head in ("dict", "Dict", "Mapping", "MutableMapping", "defaultdict", "OrderedDict") and len(args) == 2:
                return ("dict", self._annotation(args[0], f, m), self._annotation(args[1], f, m))
            if head in ("tuple", "Tuple"):
                return ("container", None, [self._annotation(x, f, m) for x in args])
            if head in ("type", "Type"):
                t = self._annotation(args[0], f, m)
                return ("class", t[1]) if t and t[0] == "instance" else None
            return self._annotation(a.value, f, m)
        if isinstance(a, (ast.Name, ast.Attribute)):
            t = self.type_of(a, f, m)
            if t and t[0] == "class":
                return ("instance", t[1])
            return ("external", self._final_name(a)) if t is None or t[0] == "external" else None
        return None

    @staticmethod
    def _final_name(e: ast.expr) -> str:
        if isinstance(e, ast.Name):
            return e.id
        if isinstance(e, ast.Attribute):
            return e.attr
        return ""

    def _local_name(self, name: str, f: Function | None, m: Module, line: int | None = None):
        scope = f
        while scope is not None:
            if name in scope.locals:
                here = line if scope is f else None
                sources = self._at_line(scope.locals[name], here)
                if sources:
                    return self._guard(("local", scope.id, name, here),
                                       lambda p=scope, s=sources: self._from_sources(s, p, m))
            scope = scope.parent
        if "*" in m.imports and self._starred(m, name) and self._shadowed(name, f, m, line):
            return self._own(m, name)
        return self._from_module(m, name)

    def _shadowed(self, name: str, f: Function | None, m: Module, line: int) -> bool:
        """T-0204: whether a function around the line, or the class whose body holds it, binds a name an `import *` brings:
        a parameter without annotation, an unpacking, a type parameter, a class's attribute, which `_local_name` does not
        tell; or the module does, and uses it before the `import *`.
        shortcut: a use between two `import *` that both bring the name is read as one after the last; to give the use's
        line to `_starred` if a host has one."""
        def by_line():
            scopes = defaultdict(list)
            for s in [*self.functions, *self.classes]:
                if "*" in s.module.imports:
                    for n in range(s.node.lineno, s.node.end_lineno + 1):
                        scopes[s.module, n].append(s)
            return scopes
        if f is None and line < self._stars(m)[1][0][0] and self._givers(m, name, {(m, name)}, line) == {m}:
            return True
        around = [*self._guard(("scopes",), by_line).get((m, line), ())]
        inner = max(around, key=lambda s: s.node.lineno, default=None)
        while f is not None:  # an annotation in a string has no line of its own
            around.append(f)
            f = f.parent
        return any(any(p.name == name for p in s.node.type_params) or (isinstance(s, Function) or s is inner) and (
            self._bindings(s.node)[name] or (name in s.locals if isinstance(s, Function) else
                                             name in s.methods or name in s.attributes)) for s in around)

    def type_of(self, e: ast.expr, f: Function | None, m: Module):
        """What an expression is: ("module" | "class" | "instance" |
        "function", object), a container, ("external", name), or None."""
        if isinstance(e, ast.Name):
            return self._local_name(e.id, f, m, e.lineno)
        if isinstance(e, ast.Attribute):
            if self._is_super(e.value):
                cls = self._enclosing_class(f)
                return self._from_class(cls, e.attr, skip=True) if cls else None
            return self.attribute(self.type_of(e.value, f, m), e.attr)
        if isinstance(e, ast.Call):
            return self._result(e, f, m)
        if isinstance(e, ast.Subscript):
            t = self.type_of(e.value, f, m)
            if t and t[0] == "external":
                return ("external", "element")
            if t and t[0] == "dict":
                return self._plain(t[2])
            if t and t[0] == "container":
                if t[2] and isinstance(e.slice, ast.Constant) and isinstance(e.slice.value, int):
                    return self._plain(t[2][e.slice.value]) if e.slice.value < len(t[2]) else None
                return self._plain(t[1])
            return None
        if isinstance(e, (ast.List, ast.Set)):
            types = [self.type_of(x, f, m) for x in e.elts if not isinstance(x, ast.Starred)]
            return ("container", self._first(types), None)
        if isinstance(e, ast.Tuple):
            return ("container", None, [self.type_of(x, f, m) for x in e.elts])
        if isinstance(e, ast.Dict):
            values = [self.type_of(v, f, m) for v in e.values if v is not None]
            return ("dict", None, self._first(values))
        if isinstance(e, (ast.ListComp, ast.SetComp, ast.GeneratorExp)):
            return ("container", self.type_of(e.elt, f, m), None)
        if isinstance(e, ast.DictComp):
            return ("dict", None, self.type_of(e.value, f, m))
        if isinstance(e, ast.IfExp):
            return self._first([self.type_of(e.body, f, m), self.type_of(e.orelse, f, m)])
        if isinstance(e, ast.BoolOp):
            return self._first([t for t in (self.type_of(v, f, m) for v in e.values) if t and t[0] != "external"])
        if isinstance(e, ast.NamedExpr):
            return self.type_of(e.value, f, m)
        if isinstance(e, ast.Await):
            return self.type_of(e.value, f, m)
        if isinstance(e, (ast.Constant, ast.JoinedStr, ast.BinOp, ast.Compare, ast.UnaryOp)):
            return ("external", type(e).__name__)
        return None

    @staticmethod
    def _is_super(e: ast.expr) -> bool:
        return isinstance(e, ast.Call) and isinstance(e.func, ast.Name) and e.func.id == "super"

    @staticmethod
    def _enclosing_class(f: Function | None) -> Class | None:
        while f is not None and f.parent is not None:
            f = f.parent
        return f.cls if f else None

    def _mro(self, c: Class, seen: set | None = None) -> list:
        """The class and its bases (ours); a base outside the repository is
        given as ("external", name)."""
        seen = seen if seen is not None else set()
        if c.id in seen:
            return []
        seen.add(c.id)
        order = [c]
        for base in c.node.bases:
            t = self.type_of(base, None, c.module)
            if t and t[0] == "class":
                order += self._mro(t[1], seen)
            else:
                order.append(("external", self._final_name(base)))
        return order

    def _from_class(self, c: Class, name: str, instance: bool = True, skip: bool = False):
        external = False
        for bearer in self._mro(c)[1 if skip else 0:]:
            if isinstance(bearer, tuple):
                external = True
                continue
            if name in bearer.methods:
                method = bearer.methods[name]
                if "property" in method.decorators or "cached_property" in method.decorators:
                    return self._plain(self._return(method)) if instance else ("function", method)
                return ("function", method)
            if name in bearer.attributes:
                sources = bearer.attributes[name]
                if sources and sources[0][1] == "class":
                    nested = next((k for k in self.classes if k.node is sources[0][0]), None)
                    return ("class", nested) if nested else None
                t = self._guard(("attribute", bearer.id, name),
                                lambda p=bearer: self._from_sources(p.attributes[name], None, p.module))
                return self._plain(t) if t is not None else ("attribute", bearer, name)
        if instance and not skip and (t := self._guard(("wrapped", c.id, name), lambda: self._wrapped(c, name))):
            return t
        if external or name.startswith("__"):
            return ("external", name)
        return ("absent", c, name)

    def _wrapped(self, c: Class, name: str):
        """T-0202: the type of an attribute that no method of a class or of its bases sets, but the decorators of these
        methods: `self.engine = Engine()` in the wrapper `setup` returns, for `@setup(..)`. None unless all give it one
        class. `@setup(..)` runs what `setup` returns, so its wrapper is one function deeper than `@setup`'s.
        shortcut: only a wrapper returned by its name is read, not `return wraps(func)(inner)`, nor a decorator that is a
        class; to read them if a host's tests are set up so."""
        types = []
        for d, m in [(d, b.module) for b in self._mro(c) if isinstance(b, Class) for f in b.methods.values()
                     if "staticmethod" not in f.decorators for d in f.node.decorator_list]:
            called = isinstance(d, ast.Call)
            t = self.type_of(d.func if called else d, None, m)
            if t and t[0] == "function":
                types += [self._plain(self._source(source, kind, f, f.module)) for source, kind, f in
                          t[1].wrapped.get(name, ()) if (f.parent.parent if called else f.parent) is t[1]]
        return types[0] if types and types[0] and types[0][0] == "instance" and len(set(types)) == 1 else None

    def _bearer(self, c: Class, name: str) -> Class | None:
        """The first of the class and its bases that has a method or an attribute of that name."""
        return next((b for b in self._mro(c) if isinstance(b, Class) and (name in b.methods or name in b.attributes)),
                    None)

    def attribute(self, t, name: str):
        if t is None:
            return None
        kind = t[0]
        if kind == "module":
            # shortcut: a namespace package is no module, so `top.pkg.mod.f()` after `import top.pkg.mod` (`top/`
            # without `__init__.py`) reaches nothing (none in Django); give it its submodules if a host calls so.
            if sub := self._submodule(t[1], name):  # T-0096: `pkg.a.f()` after `import pkg.a`
                return ("module", sub)
            return self._from_module(t[1], name) or \
                (None if len(self._starred(t[1], name)) > 1 else ("absent", t[1], name))
        if kind == "instance" and name == "__class__" and not self._bearer(t[1], name):  # a proxy defines its own
            return ("class", *t[1:])
        if kind in ("instance", "class"):
            found = self._from_class(t[1], name, instance=kind == "instance")
            return None if found and found[0] == "absent" and self._narrow(t) is None else found
        if kind == "dict":
            if name in TO_ELEMENT:
                return ("returns", t[2])
            if name == "values":
                return ("returns", ("container", t[2], None))
            if name == "items":
                return ("returns", ("pairs", (t[1], t[2])))
            return ("external", name)
        if kind == "container":
            if name in TO_ELEMENT:
                return ("returns", t[1])
            if name in TO_CONTAINER:
                return ("returns", t)
            return ("external", name)
        if kind in ("external", "pairs"):
            return ("external", name)
        return None

    def _return(self, f: Function):
        def compute():
            if f.node.returns is not None:
                return self._annotation(f.node.returns, f, f.module)
            # T-0202: `obj = Empty(); obj.__class__ = klass; return obj` may return another class's: N is None
            reclassed = {ast.unparse(n.value) for n in self._own_nodes(f.node) if isinstance(n, ast.Attribute)
                         and n.attr == "__class__" and isinstance(n.ctx, ast.Store)}
            for n in self._own_nodes(f.node):
                if isinstance(n, ast.Return) and n.value is not None:
                    t = self.type_of(n.value, f, f.module)
                    if t and t[0] == "instance" and reclassed and ast.unparse(n.value) in reclassed:
                        t = (*t[:2], None)
                    if t is not None:
                        return t
            return None
        return self._guard(("return", f.id), compute)

    def _result(self, call: ast.Call, f: Function | None, m: Module):
        if isinstance(call.func, ast.Name) and call.func.id == "super":
            return None
        target = self.type_of(call.func, f, m)
        if target is None:
            return None
        if target[0] == "class":
            return ("instance", *target[1:])
        if target[0] == "function":
            if target[1].name == "__new__" or target[1].name == "__init__":
                return None
            t = self._return(target[1])
            if not (t and t[0] in ("instance", "class") and len(t) == 4) or isinstance(call.func, ast.Name):
                return t
            if not isinstance(call.func, ast.Attribute):  # `(self.a if c else self.b)()`
                return t[:2]
            if self._is_super(call.func.value):  # `clone = super().copy()`: still the method's own `self`
                return (*t[:2], self._enclosing_class(f), True)
            on = self.type_of(call.func.value, f, m)
            return (*t[:2], self._narrow(on), *on[3:]) if on and on[0] == "instance" else t[:2]
        if target[0] == "returns":
            return self._plain(target[1])
        if target[0] == "external":
            if target[1] in ("replace", "deepcopy", "copy") and call.args:
                return self.type_of(call.args[0], f, m)
            if target[1] in ("sorted", "list", "reversed", "tuple", "set", "frozenset") and call.args:
                t = self.type_of(call.args[0], f, m)
                return ("container", self._element(t), None) if t and t[0] in ("container", "dict") else t
            if target[1] in ("enumerate",) and call.args:
                return ("container", ("container", None, [("external", "int"), self._element(
                    self.type_of(call.args[0], f, m))]), None)
            if target[1] in ("zip",) and call.args:
                return ("container", ("container", None, [self._element(self.type_of(a, f, m))
                                                          for a in call.args]), None)
            if target[1] in ("min", "max", "next") and call.args:
                return self._element(self.type_of(call.args[0], f, m))
            # the builtin: not what `type("C", ..)` returns, a method nor a parameter of that name
            if isinstance(call.func, ast.Name) and call.func.id == "type" and len(call.args) in (1, 3) \
                    and not self._is_local("type", f) and "type" not in m.variables and "type" not in m.imports:
                if len(call.args) == 3:  # T-0204: `type("C", (Base,), {})`: left to the names if a base may be ours
                    bases = call.args[1].elts if isinstance(call.args[1], ast.Tuple) else [call.args[1]]
                    known = [self.type_of(b, f, m) for b in bases]
                    return ("external", "type") if all(t and t[0] == "external" for t in known) else None
                t = self.type_of(call.args[0], f, m)
                return ("class", *t[1:]) if t and t[0] == "instance" else ("external", "type")
            if target[1] in ("cast",) and call.args:
                return self._annotation(call.args[0], f, m)
            return ("external", target[1])
        return None

    # ---------- the graph

    def _node(self, id_: str, label: str, kind: str, rel: str, line: int, name: str) -> None:
        self.nodes.append({"id": id_, "label": label, "kind": kind, "source_file": rel,
                           "source_location": f"L{line}", "name": name})

    def _link(self, source: str, target: str, relation: str, rel: str, line: int, sure: bool = True,
              context: str = "") -> None:
        self.links.append({"source": source, "target": target, "relation": relation,
                           "confidence": "EXTRACTED" if sure else "INFERRED", "context": context,
                           "source_file": rel, "source_location": f"L{line}"})

    def _emit(self) -> None:
        for m in self.modules.values():
            self._node(m.id, Path(m.rel).name, "file", m.rel, 1, m.name)
            self.nodes[-1]["imported_uses"] = self._imported_uses[m.rel]
            for local, imp in m.imports.items():
                target = self._module(imp[1])
                if imp[0] == "symbol":  # `from pkg import a`: the submodule `pkg.a`, or the package
                    sub = self._submodule(target, imp[2]) if target else self._module(f"{imp[1]}.{imp[2]}")
                    target = sub or target
                if target is not None and target is not m:
                    self._link(m.id, target.id, "imports", m.rel, 1, context=local)
                if imp[0] == "symbol" and target is not None:
                    t = self._import(m, imp, local)
                    if t and t[0] in ("function", "class"):
                        self._link(m.id, t[1].id, "imports", m.rel, 1, context=local)
        for c in self.classes:
            self._node(c.id, c.name, "class", c.module.rel, c.node.lineno, c.qualname)
            self._link(c.module.id if "." not in c.qualname else self._parent_id(c), c.id, "contains",
                       c.module.rel, c.node.lineno)
            for base in c.node.bases:
                t = self.type_of(base, None, c.module)
                if t and t[0] == "class":
                    self._link(c.id, t[1].id, "inherits", c.module.rel, c.node.lineno)
            for name, line in c.fields.items():
                self._node(self._field_ids[c.id, name], f"{c.name}.{name}", "field", c.module.rel, line,
                           f"{c.qualname}.{name}")
                self._link(c.id, self._field_ids[c.id, name], "contains", c.module.rel, line)
        for f in self.functions:
            label = f"{'.' if f.cls else ''}{f.name}()"
            self._node(f.id, label, "method" if f.cls else "function", f.module.rel, f.node.lineno, f.qualname)
            if f.cls is not None:
                self._link(f.cls.id, f.id, "method", f.module.rel, f.node.lineno)
            else:
                self._link(f.parent.id if f.parent else f.module.id, f.id, "contains", f.module.rel, f.node.lineno)
        for c in self.classes:
            for name, f in c.methods.items():
                if name in CONSTRUCTORS or name.startswith("__") and not name.endswith("__"):  # `__m`: mangled
                    continue
                for base in self._mro(c)[1:]:
                    if isinstance(base, Class) and name in base.methods:
                        self._link(f.id, base.methods[name].id, "overrides", c.module.rel, f.node.lineno)
                        self._overridden.add(base.methods[name].id)
        for m in self.modules.values():
            body = [n for n in m.tree.body if not isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef,
                                                                 ast.ClassDef))]
            self._walk(body, m.id, None, m)
        for c in self.classes:
            body = [n for n in c.node.body if not isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef,
                                                                 ast.ClassDef))]
            self._walk(body + c.node.bases + c.node.decorator_list, c.id, None, c.module)
        for f in self.functions:
            a = f.node.args
            headers = [*f.node.decorator_list, *a.defaults, *[d for d in a.kw_defaults if d is not None]]
            self._walk(headers, f.parent.id if f.parent else (f.cls.id if f.cls else f.module.id),
                       f.parent, f.module)
            self._walk(f.node.body, f.id, f, f.module)
            for p in [*a.posonlyargs, *a.args, *a.kwonlyargs, a.vararg, a.kwarg]:
                if p is not None:
                    self._types(p.annotation, f.id, f, f.module)
            self._types(f.node.returns, f.id, f, f.module)

    def _parent_id(self, c: Class) -> str:
        """The class, else the function, that holds a nested class (the first of the same qualname)."""
        return self._holders.get((id(c.module), c.qualname.rsplit(".", 1)[0]), c.module.id)

    def _walk(self, nodes: list, owner: str, f: Function | None, m: Module) -> None:
        stack = [(n, owner) for n in reversed(nodes)]
        called = set()
        while stack:
            n, who = stack.pop()
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                continue
            if isinstance(n, ast.AnnAssign):
                self._types(n.annotation, who, f, m)
                stack.extend((x, who) for x in (n.value, n.target) if x is not None)
                continue
            self._imported_use(n, f, m)
            if isinstance(n, ast.Call):
                called.add(id(n.func))
                self._call(n, who, f, m)
            elif isinstance(n, (ast.Name, ast.Attribute)) and isinstance(n.ctx, ast.Load) \
                    and id(n) not in called:
                if isinstance(n, ast.Attribute):
                    self._property(n, who, f, m)
                    self._field(n, who, f, m, "reads")
                self._reference(n, who, f, m)
            elif isinstance(n, ast.Attribute) and isinstance(n.ctx, ast.Store):
                self._field(n, who, f, m, "writes")
            elif isinstance(n, (ast.Import, ast.ImportFrom)) and f is not None:
                for local, imp in self._import_entries(m, n).items():
                    target = self._import(m, imp, local)
                    if target and target[0] in ("function", "class", "module") and target[1] is not m:
                        self._link(who, target[1].id, "imports", m.rel, n.lineno, context=local)
            stack.extend((x, who) for x in reversed(list(ast.iter_child_nodes(n))))

    def _reference(self, n: ast.expr, who: str, f: Function | None, m: Module, context: str = "") -> None:
        """One of our functions passed as a value (a callback, a sort key, a
        pool task), or one of our classes named without being called
        (isinstance, an annotation: context « type »)."""
        t = self.type_of(n, f, m)
        if t and t[0] == "function" and t[1].id != who and (
                "property" not in t[1].decorators or isinstance(n, ast.Attribute) and self._named(n.value, f, m)):
            on = self._receiver(n, t[1], f, m)
            self._link(who, t[1].id, "references", m.rel, n.lineno, context=context or on)
        elif t and t[0] == "class" and t[1].id != who and self._final_name(n) != "__class__":  # it names no class
            self._link(who, t[1].id, "references", m.rel, n.lineno, context=context)

    def _imported_use(self, n: ast.AST, f: Function | None, m: Module) -> None:
        """T-0194: `NAME`, imported from its module, or `module.NAME`: a use of the host's module variable it is.
        shortcut: a name the function binds anywhere but by an import, a comprehension's too, is no use in all of it; a
        class's body, and the methods of a class in a function, do not see such a binding, but for an `import *`'s name;
        a name the module assigns too (`except ImportError: NAME = None`) is not followed; `NAME.append(x)` is a read. To
        read the scopes as Python does if a host's readers suffer."""
        if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load):
            scope = self._scope(n.id, f)
            if scope is None and n.id in m.variables:
                return
            imp = scope.locals[n.id][0][0] if scope and scope.locals[n.id][0][1] == "import" else \
                m.imports.get(n.id, ("",))
            found = self._variable(self._module(imp[1]), imp[2]) if imp[0] == "symbol" else None
            if "*" in m.imports and scope is None and self._starred(m, n.id):
                found = None if self._shadowed(n.id, f, m, n.lineno) else self._variable(m, n.id)
            root = n
        elif isinstance(n, ast.Attribute) and n.attr in self._variable_names:
            t = self.type_of(n.value, f, m)
            found = self._variable(t[1], n.attr) if t and t[0] == "module" else None
            root = n.value
            while isinstance(root, ast.Attribute):
                root = root.value
        else:
            return
        if found and not (isinstance(root, ast.Name) and self._rebinds(root.id, f)):
            relation = "reads" if isinstance(n.ctx, ast.Load) else "writes"
            self._imported_uses[m.rel].append([*found, relation, n.lineno])

    def _rebinds(self, name: str, f: Function | None) -> bool:
        """Whether the closest function that binds `name` does so otherwise than by an import."""
        while f is not None:
            sources = f.locals.get(name, ())
            bound = self._bindings(f.node)[name]
            if sources or bound:
                return any(s[1] != "import" for s in sources) or bound > len(sources)
            f = f.parent
        return False

    def _variable(self, m: Module | None, name: str) -> tuple[str, str] | None:
        """(file, name) of the variable that `name` is in a module, through those that re-export it."""
        seen = set()
        while m is not None:
            if givers := self._starred(m, name):
                m = next(iter(givers)) if len(givers) == 1 else None
            if m is None or m in seen or name in m.functions or name in m.classes:
                return None
            if name in m.variables:
                return m.rel, name
            seen.add(m)
            imp = m.imports.get(name, ("",))
            if imp[0] != "symbol":
                return None
            m, name = self._module(imp[1]), imp[2]
        return None

    def _property(self, n: ast.Attribute, who: str, f: Function | None, m: Module) -> None:
        """Reading a property is calling its function."""
        if n.attr not in self._properties:
            return
        library = False  # past a base outside the repository, whose own property may run
        if self._is_super(n.value):
            bearers = self._mro(cls)[1:] if (cls := self._enclosing_class(f)) else []
        else:
            receiver = self.type_of(n.value, f, m)
            bearers = self._mro(receiver[1]) if receiver and receiver[0] == "instance" else []
        for bearer in bearers:
            if isinstance(bearer, tuple):
                library = True
                continue
            method = bearer.methods.get(n.attr)
            if method is not None:
                if {"property", "cached_property"} & method.decorators and method.id != who:
                    self._link(who, method.id, "calls", m.rel, n.lineno, context="property")
                    if on := self._receiver(n, method, f, m):  # beside `property`: the graph keeps both contexts
                        on = f"on {method.cls.id}" if library and self._is_super(n.value) else on
                        self._link(who, method.id, "calls", m.rel, n.lineno, context=on)
                return
            if any(isinstance(s[0], ast.Call) and self._final_name(s[0].func) == "property"
                   for s in bearer.attributes.get(n.attr, ())):  # `x = property(get_x)`: not the getter of a base's `x`
                return

    def _field(self, n: ast.Attribute, who: str, f: Function | None, m: Module, relation: str) -> None:
        """`etat.demande`: reading or writing a field of one of our classes,
        when the receiver's type is known - the first bearer in the order of
        the bases."""
        receiver = self.type_of(n.value, f, m)
        if not receiver or receiver[0] != "instance":
            return
        for bearer in self._mro(receiver[1]):
            if isinstance(bearer, tuple):
                return
            if n.attr in bearer.fields:
                self._link(who, self._field_ids[bearer.id, n.attr], relation, m.rel, n.lineno)
                return
            if n.attr in bearer.methods:
                return

    def _types(self, annotation: ast.expr | None, who: str, f: Function | None, m: Module) -> None:
        """The classes an annotation names, strings included."""
        if annotation is None:
            return
        for n in ast.walk(annotation):
            if isinstance(n, ast.Constant) and isinstance(n.value, str):
                try:
                    self._types(ast.parse(n.value, mode="eval").body, who, f, m)
                except SyntaxError:
                    pass
            elif isinstance(n, ast.Name) or (isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name)):
                if isinstance(n, ast.Name) and any(isinstance(a, ast.Attribute) and a.value is n
                                                   for a in ast.walk(annotation)):
                    continue
                self._reference(n, who, f, m, context="type")
                self._imported_use(n, f, m)

    def _call(self, call: ast.Call, who: str, f: Function | None, m: Module) -> None:
        func = call.func
        name = self._final_name(func)
        site = {"rel": m.rel, "line": call.lineno, "name": name, "expr": ast.unparse(func)[:80]}
        t = self.type_of(func, f, m)
        used = func
        if isinstance(func, ast.Attribute):
            self._property(func, who, f, m)  # `self.handler(x)`, `handler` a property: its getter runs first
        if t and t[0] == "instance":  # T-0126: an instance called calls its class's `__call__`
            c, used = t[1], ast.Attribute(func, "__call__")
            t = self._from_class(c, "__call__")
            # `__call__ = run` is an attribute, as before; without one, external past a library base, else absent
            # (a subclass's `__call__`, unknown: `self(x)` in a mixin).
            if not t or t[0] not in ("function", "attribute"):
                t = ("external", "__call__") if any(isinstance(b, tuple) for b in self._mro(c)) \
                    else ("absent", c, "__call__")
        if t and t[0] == "function":
            self._link(who, t[1].id, "calls", m.rel, call.lineno, context=self._receiver(used, t[1], f, m))
            verdict = "ours"
        elif t and t[0] == "class":
            self._link(who, t[1].id, "uses", m.rel, call.lineno, context="instantiates")
            verdict = "ours"
        elif t and t[0] in ("external", "returns"):
            verdict = "external"
        elif t and t[0] == "attribute":
            verdict = "attribute"  # an attribute called: a callback stored in the object
        elif t and t[0] == "absent":
            verdict = "absent"
        else:
            receiver = None
            if isinstance(func, ast.Attribute):
                receiver = self.type_of(func.value, f, m)
            if receiver and receiver[0] in ("external", "container", "dict", "pairs"):
                verdict = "external"
            elif not name:
                verdict = "dynamic"
            elif isinstance(func, ast.Name):
                verdict = "local" if self._is_local(name, f) else "unknown"
            else:
                ours = self.by_name.get(name, [])
                if len(ours) == 1:
                    self._link(who, ours[0].id, "calls", m.rel, call.lineno, sure=False)
                    verdict = "ours?"
                elif ours:
                    verdict = "ambiguous"
                    site["candidates"] = len(ours)
                else:
                    verdict = "external?"
        site["verdict"] = verdict
        self.sites.append(site)

    def _receiver(self, e: ast.expr, method: Function, f: Function | None, m: Module) -> str:
        """T-0191: the context of a use of `method` by `e`, if a subclass's overrides it: which of these it may run; any
        (`on` its own class) when the receiver is not known for sure.
        shortcut: a subclass of several classes is not read: in one of both, a mixin's `self.m()`, or a `super().m()`,
        runs the `m` of the class beside it, not listed; to read the subclasses' own order if a host's callers miss
        them."""
        if method.id not in self._overridden:
            return ""
        unsure = f"on {method.cls.id}"
        if not isinstance(e, ast.Attribute) or e.attr != method.name:  # a bound method kept: `self.cb = x.m`
            return unsure
        if self._is_super(e.value):
            return "exact"
        t = self.type_of(e.value, f, m)
        if not t or t[0] not in ("class", "instance"):
            return unsure
        bearer = self._bearer(t[1], method.name)
        if bearer is None or bearer.methods.get(method.name) is not method:
            # an attribute in a property's place (`output_field = BooleanField()`): no getter runs, an override's neither
            return "exact" if bearer and {"property", "cached_property"} & method.decorators else unsure
        if self._named(e.value, f, m) or self._built(e.value, f, m):  # `Base.m(self)`; `cls.m` may be a subclass's
            return "exact"
        return f"on {(self._narrow(t) or method.cls).id}"

    def _named(self, e: ast.expr, f: Function | None, m: Module) -> bool:
        """A class by its own name, `Base`, `pkg.Base`, `Outer.Inner`: not `cls`, nor `self.Inner`, a subclass's too."""
        t = self.type_of(e, f, m)
        if not t or t[0] != "class" or self._final_name(e) != t[1].name:
            return False
        if isinstance(e, ast.Name):
            return True
        holder = self.type_of(e.value, f, m)
        return bool(holder) and holder[0] == "module" or self._named(e.value, f, m)

    def _built(self, e: ast.expr, f: Function | None, m: Module, seen: frozenset = frozenset()) -> bool:
        """`Base()`, or a name or an attribute assigned that alone: an object of that very class.
        shortcut: an attribute a subclass or another object assigns otherwise (`x.kept = Leaf()`, a module's variable
        too) is not seen; to read those assignments if a host's callers miss them."""
        sources = []
        if isinstance(e, ast.Call):
            return self._named(e.func, f, m) and self._bearer(self.type_of(e.func, f, m)[1], "__new__") is None
        if isinstance(e, ast.Name):
            scope = self._scope(e.id, f)
            if e.id in m.rebound or (m.id, e.id) in seen or scope is None and self._is_local(e.id, f) \
                    or self._bindings(scope.node if scope else m.tree)[e.id] != 1:
                return False
            if scope is None and m.imports.get(e.id, ("",))[0] == "symbol":  # another module's: `user_logged_in`
                _, origin, name = m.imports[e.id]
                target = self._module(origin)  # `seen`: two modules that import it from each other
                return target is not None and self._built(ast.Name(name), None, target, seen | {(m.id, e.id)})
            sources = (scope.locals if scope else m.variables).get(e.id, [])
        elif isinstance(e, ast.Attribute) and (t := self.type_of(e.value, f, m)) and t[0] in ("class", "instance"):
            bearer = self._bearer(t[1], e.attr)
            if bearer and e.attr not in bearer.methods:
                sources, m = bearer.attributes[e.attr], bearer.module
        if len(sources) != 1 or sources[0][1] != "value" or not isinstance(sources[0][0], ast.Call):
            return False
        return self._built(sources[0][0], sources[0][2], m)

    def _bindings(self, node: ast.AST) -> Counter:
        """How many times a function or a module binds each name, its parameters, imports and patterns included."""
        return self._guard(("bindings", id(node)), lambda: Counter(name for name, _ in self._bound(node)))

    def _bound(self, node: ast.AST):
        """Each name `_bindings` counts, with its line."""
        for n in self._own_nodes(node):
            if isinstance(n, ast.Name) and not isinstance(n.ctx, ast.Load):
                yield n.id, n.lineno
            elif isinstance(n, ast.arg):
                yield n.arg, n.lineno
            elif isinstance(n, ast.alias):
                yield n.asname or n.name, n.lineno
            elif isinstance(n, (ast.ExceptHandler, ast.MatchAs, ast.MatchStar)) and n.name:
                yield n.name, n.lineno
            elif isinstance(n, ast.MatchMapping) and n.rest:
                yield n.rest, n.lineno

    @staticmethod
    def _scope(name: str, f: Function | None) -> Function | None:
        while f is not None and name not in f.locals:
            f = f.parent
        return f

    @staticmethod
    def _is_local(name: str, f: Function | None) -> bool:
        while f is not None:
            a = f.node.args
            if name in f.locals or name in {p.arg for p in [*a.posonlyargs, *a.args, *a.kwonlyargs]} \
                    or (a.vararg and a.vararg.arg == name) or (a.kwarg and a.kwarg.arg == name):
                return True
            f = f.parent
        return False


def contribute(project) -> dict:
    """The Python reader's contribution (docs/contribution.md): a site per call, and its alerts."""
    reader = Reader(project.files(".py"), project.root, project.root / root.OUTPUT.name / "cache")
    our_names = set(reader.by_name) | reader.class_names
    sites = []
    for s in reader.sites:
        site = {"verdict": s["verdict"], "file": s["rel"], "line": s["line"], "name": s["name"], "text": s["expr"]}
        if s["verdict"] in ("unknown", "external?", "absent") and s["name"] in our_names:
            site["alert"] = "not linked to the name of one of our functions"
        sites.append(site)
    if project.checking:
        total = sum(1 for m in reader.modules.values() for n in ast.walk(m.tree) if isinstance(n, ast.Call))
        if total != len(reader.sites):
            sites.append({"file": "", "line": 0, "name": "", "alert": "ast calls left unclassified",
                          "text": f"{total} calls in the ast, {len(reader.sites)} classified"})
    return {"nodes": reader.nodes, "links": reader.links, "sites": sites, "skipped": reader.skipped}

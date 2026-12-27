"""The Swift reader (T-0206): the generic reader's nodes and links (`generic.SWIFT`), and, before the name decides, a
send settled by the type of what it is on: `self.m()`, `Self.m()`, `super.m()`, `X.m()`, and `x.m()` or `self.x.y.m()`,
where each name is a property, a parameter or a local with a written type (`x: X`, `X?`, `any X`), or the value `X(..)`.

A type is its module's, the folder `Sources/<M>/` or `Tests/<M>/` of its file, or its file's folder: `X` is looked for in
the types nested in the send's own, its bases' and its outer ones, then in the file's and its module's, then among the
public ones of the modules the file imports (all of them if `@testable`; `import struct A.K` brings `K` only). Two types
found, an alias, a function `X`, a function's type parameter so named in the file: none is. An extension is its whole
path's (`extension FileDescriptor.OpenOptions` is not `OpenOptions`'s). A property is what a type's body declares; a name
a function binds with no type to read (a pattern, a closure's parameter, a `try?`) or with two is unknown in all of it,
and one a `deinit` or a stored closure binds is unknown to the type's other blocks.

`m` is looked for in the type, then its superclasses, then their protocols, a type's extensions with it, those of the
modules the file's reaches. A protocol's `m` is its requirement from the protocol, its default from a type that conforms
to it. `X.m()` goes to a static `m`, `x.m()` to an instance's, `self.m()` to one of its own method's kind. The
declarations of an overloaded `m` are told by the labels of the arguments, defaults and trailing closures understood;
those that fit alike are their group, as before, or left to the name in several files. A send is also left to the name
when an outside superclass, or an outside type the host extends or has a namesake of, may have its `m`, and when `m` is
a requirement the host implements once: its name leads there already.

shortcut: a bare call `m()`, a chained one `a.b().m()`, an implicit member `.m()`, `$0.m()`, `x[0].m()` and an alias's
type are left to the name; to type a call by what its function returns if a host's sends stay `ambiguous`.
shortcut: a name is bound in a whole function, not in its block, so `if let x = x` leaves every `x` of the function
unknown, and a nested function's sends on a name of the outer one's are; to scope them if a host's sends suffer.
shortcut: a module is known by its folder, not by `Package.swift`'s `path:`; to read it if a host's targets are elsewhere.
shortcut: an `x.m()` to a method another file's extension makes `private` is linked, though no compiler takes it, and
overloads that differ by their types only are not told apart; to read both if a host's `callers` of one mislead.
"""
from __future__ import annotations

import functools
import re
from collections import defaultdict
from typing import NamedTuple

from graphe import generic

TYPE = re.compile(r"\(?(?:any |some )?([A-Z]\w*(?:\.[A-Z]\w*)*)(?:\.init)?(?:<[^()]*>)?\)?(\??)")
PATH = re.compile(r"(\w+(?:[?!]?\.\w+)*)([?!]?)\.(\w+)")
CLOSURE = re.compile(r"->|[\w>][?!]?$")
FOLDERS = re.compile(r"(?:.*/)?(?:Sources?|Tests)/[^/]+(?=/)|.*(?=/)|")
IMPLICIT = {"error", "newValue", "oldValue"}  # what a `catch`, a `set` or a `didSet` binds unsaid
# the protocols of the standard library a class may name first in its base list, where its superclass is
STANDARD = {"Sendable", "Equatable", "Hashable", "Comparable", "Codable", "Encodable", "Decodable", "Error",
            "CustomStringConvertible", "CustomDebugStringConvertible", "Identifiable", "AnyObject"}


class Parameter(NamedTuple):
    label: str
    type: str
    optional: bool = False  # it has a default, or is a `T...`
    variadic: bool = False


@functools.cache
def _fits(labels: tuple[str, ...], parameters: tuple[Parameter, ...]) -> bool:
    """Whether a call's arguments, by their labels, are a declaration's; "{", a trailing closure, takes any one whose
    type is a function's, or a name, which may be an alias of one."""
    if not parameters:
        return not labels
    first, rest = parameters[0], parameters[1:]
    if labels and (labels[0] == first.label or labels[0] == "{" and CLOSURE.search(first.type)) and (
            _fits(labels[1:], (first._replace(label="_"), *rest) if first.variadic else rest)):
        return True
    return first.optional and _fits(labels, rest)


class Signature(NamedTuple):
    """A method's one declaration."""
    id: str
    group: str  # the id of its name's node in its file, its own when declared once
    abstract: bool
    static: bool
    module: str
    parameters: tuple[Parameter, ...]

    @property
    def takes(self) -> tuple:
        """What tells it from an overload: the labels and types, not the defaults."""
        return tuple(p[:2] for p in self.parameters)


def _one(found):
    """The only one of a set, None when there are several, or none."""
    return next(iter(found)) if len(found) == 1 else None


def _class(owner) -> str:
    """The type a use is in, "" out of any."""
    if owner is None or "function" in (owner.kind, owner.of):
        return ""
    return owner.name if owner.kind == "class" else owner.name.rpartition(".")[0]


def resolve(project, files: list):
    """What settles a send, for `generic.contribute`. A type is its file and whole name there."""
    kinds: dict[tuple, str] = {}  # a type -> "class", "protocol", "" for the others
    tops = defaultdict(lambda: defaultdict(set))  # a file's or a module's types by name, a module's for the others too
    inner = defaultdict(lambda: defaultdict(set))  # a type's nested ones; None: an alias, a type parameter
    outer, private_, lost, statics = {}, set(), set(), set()
    hidden, extended = defaultdict(set), defaultdict(set)  # a file's type parameters; an extension's paths, by name
    bound = defaultdict(lambda: defaultdict(list))  # by a definition: the names it binds, their type as written
    signatures = defaultdict(list)
    modules, imports, nested = defaultdict(set), {}, []
    module = {rel: FOLDERS.match(rel)[0] for rel, *_ in files}
    for rel, _, held, uses in files:
        modules[module[rel].rpartition("/")[2]].add(module[rel])
        imports[rel] = [(u.text.partition(".")[0], u.qualifier or "", u.name if "." in u.text else None)
                        for u in uses if u.kind == "using"]  # `import struct A.K` brings its last name only
        words, parameters = defaultdict(list), defaultdict(dict)
        for u in uses:
            if u.kind == "modifier":
                words[u.owner].append(u)
                if u.owner is None:
                    path = re.sub(r"<.*>|\s", "", u.name)
                    extended[rel, path.rpartition(".")[2]].add(path)
            elif u.kind in ("member", "parameter") and (u.name != "self" or not u.text.endswith("_statement")):
                variadic = u.text.endswith("...")
                bound[rel, u.owner][u.name].append(None if variadic else u.qualifier)
                if u.kind == "parameter":
                    parameters[u.owner][u.name] = Parameter(
                        u.text.split(":")[0].split()[0], u.qualifier or "", variadic or u.text[-1] == "=", variadic)
                elif u.name[0].isupper() and u.owner is None:
                    for space in (rel, module[rel], (module[rel], "public")):
                        tops[space][u.name].add(None)
                elif u.name[0].isupper():
                    (inner[rel, u.owner.name][u.name].add(None) if u.owner.kind == "class" else hidden[rel].add(u.name))
        groups = {(d.kind, d.name): i for d, i in held.items()}
        overloaded = {(d.of, d.name) for d in held if d.of}
        lost |= {d.name for d in held if d.kind == "function" and d.name[0].isupper()}  # `Foo(1)` may be its call
        for d, i in held.items():
            if d.kind == "class":
                key, (cls, _, bare) = (rel, d.name), d.name.rpartition(".")
                said = {u.name for u in words[d]}
                kinds[key] = "class" if "class" in said else "protocol" if "protocol" in said else ""
                marks = [u.qualifier for u in words[d] if u.name == bare]
                space = inner[rel, cls] if cls else tops[rel]
                if cls:
                    outer[key] = rel, cls
                if marks and (len(marks) < len(d.lines) or len(set(marks)) > 1):
                    space[bare] |= {key, None}
                elif marks and marks[0]:
                    nested.append((key, marks[0]))
                elif marks:
                    private_.add(key)
                    space[bare].add(key)
                else:
                    space[bare].add(key)
                    if not cls and not said & {"private", "fileprivate"}:
                        tops[module[rel]][bare].add(key)
                        if said & {"public", "open", "package"}:
                            tops[module[rel], "public"][bare].add(key)
            elif d.kind in ("method", "abstract", "overload") and (d.kind, d.name) not in overloaded:
                kind = d.of or d.kind
                if {u.name for u in words[d]} & {"static", "class"}:
                    statics.add((rel, d))
                signatures[rel, kind, d.name].append(Signature(
                    i, groups.get((kind, d.name), i), kind == "abstract", (rel, d) in statics, module[rel],
                    tuple(parameters[d].values())))

    @functools.cache
    def named(origin: str, name: str) -> str | None:
        """The host's module a name imports: its package's, else the only one so named."""
        root = module[origin].split("/")[:-2]
        return _one({m for m in modules[name] if m.split("/")[:-2] == root}) or _one(modules[name])

    @functools.cache
    def reached(space: str) -> set:
        """The modules whose extensions a module sees: itself, those it imports, those they import."""
        found, todo = set(), [space]
        while todo:
            if (m := todo.pop()) not in found:
                found.add(m)
                todo += [o for r in members[m] for n, *_ in imports[r] if (o := named(r, n))]
        return found

    @functools.cache
    def imported(rel: str) -> set:
        """The modules of the host a file imports, and those they hand on."""
        found, todo = set(), [(rel, n, q) for n, q, one in imports[rel] if not one]
        while todo:
            origin, name, how = todo.pop()
            if (m := named(origin, name)) and (m, "@testable" in how) not in found:
                found.add((m, "@testable" in how))
                todo += [(r, n, q) for r in members[m] for n, q, _ in imports[r] if "@_exported" in q]
        return found

    members = defaultdict(list)
    for rel, m in module.items():
        members[m].append(rel)

    @functools.cache
    def find(rel: str, scope: tuple | None, path: str):
        """The type a path names in a file, in a type; None when it is none of the host's, or not surely one."""
        first, *rest = path.split(".")
        if first in lost or first in hidden[rel]:
            return None
        local = None
        while scope:
            if holder := next((k for level in lineage(scope) for k in level or () if first in inner[k]), None):
                found = _one(inner[holder][first])
                if found not in private_:
                    break
                local = found
            scope = outer.get(scope)
        else:
            mine = tops[rel][first] - private_
            local = local or _one(tops[rel][first] & private_)
            found = mine or tops[module[rel]][first] or set().union(*(
                tops[m if testable else (m, "public")][first] for m, testable in
                [(named(rel, n), False) for n, _, one in imports[rel] if one == first] or imported(rel)))
            if local and found:
                return None
            found = local or _one(found)
            if not found and rest and named(rel, first):  # `extension Basics.Triple`, a module's
                found = _one(tops[named(rel, first), "public"][rest.pop(0)])
        for name in rest:
            found = _one(inner[found][name]) if found else None
        return found

    # the types nested in extensions, in rounds: `extension A { struct B }`, then `extension A.B { struct C }`
    while placed := {key: of for key, receiver in nested
                     if key not in outer and (of := find(key[0], None, re.sub(r"<.*>|\s", "", receiver)))}:
        for key, of in placed.items():
            inner[of][key[1]].add(key)
        outer.update(placed)
        find.cache_clear()
    lost |= {key[1] for key, _ in nested if key not in outer}
    find.cache_clear()

    def home(rel: str, cls: str):
        """The type a file's `C.m` is of: its own `C`, else the one its extension is of, by its path (`extension A.C`)."""
        return _one({find(rel, None, path) for path in extended.get((rel, cls), ())}
                    | ({(rel, cls)} if (rel, cls) in kinds else set()))

    # a type's, by name: their declarations; `("", T)` holds what extensions give a `T` that is not surely the host's
    methods = defaultdict(lambda: defaultdict(list))
    fields = defaultdict(lambda: defaultdict(list))  # a type's properties, by name: (file, type as written)
    bases = defaultdict(list)  # a type's: (file, path, whether it may be its superclass)
    concrete = defaultdict(int)
    for rel, _, held, uses in files:
        for d in held:
            if d.kind in ("method", "abstract") and not d.local:
                cls, _, name = d.name.rpartition(".")
                concrete[name] += d.kind == "method"
                methods[home(rel, cls) or ("", cls)][name] += signatures[rel, d.kind, d.name]
        headed = set()
        for u in uses:
            if u.heir and (key := home(rel, u.heir)):
                first = u.owner is not None and u.heir not in headed
                bases[key].append((rel, u.text, first))
                if first:
                    headed.add(u.heir)
            elif u.kind == "member" and u.owner and u.text.endswith("_body"):
                fields[home(rel, _class(u.owner)) or ("", _class(u.owner))][u.name].append((rel, u.qualifier))

    names = {whole.rpartition(".")[2] for _, whole in kinds}

    open_ = set()  # the types whose lineage is being read: a cycle no compiler takes

    @functools.cache
    def lineage(key: tuple) -> list[list]:
        """Where a type's members are, the nearest first: itself, each superclass, then its protocols, level by level;
        a protocol that is not surely one of the host's is `("", its name)`, and a level None stands where a class so,
        or a namesake of the host's types, may have any member."""
        if key in open_:
            return [[key]]
        open_.add(key)
        try:
            return ancestors(key)
        finally:
            open_.discard(key)

    def ancestors(key: tuple) -> list[list]:
        levels, done, level, protocols = [], set(), [key], []
        while level:
            levels.append(level)
            done.update(level)
            above, unseen = [], False
            for k in level:
                for rel, path, first in bases[k]:
                    bare = path.rpartition(".")[2]
                    base = find(rel, outer.get(k), path) or ("", bare)
                    (protocols if kinds.get(base, "protocol") == "protocol" else above).append(base)
                    unseen |= not base[0] and (bare in names or first and kinds[k] == "class" and bare not in STANDARD)
            if unseen:
                levels.append(None)
            level = [k for k in dict.fromkeys(above) if k not in done]
            if not level:
                level, protocols = [k for k in dict.fromkeys(protocols) if k not in done], []
        return levels

    def written(rel: str, scope, text: str | None):
        """The type a text names, and whether it is optional."""
        m = TYPE.fullmatch(text or "")
        found = m and find(rel, scope, m[1])
        return found and (found, bool(m[2]))

    def agreed(types: list):
        return types[0] if len(set(types)) == 1 else None

    def field(key: tuple, name: str):
        """The type of a type's property, () when it has none by that name."""
        for level in lineage(key):
            if level is None:
                break
            if any(name in fields["", k[1].rpartition(".")[2]] for k in level):
                return None
            if found := [written(rel, k, text) for k in level for rel, text in fields[k].get(name, ())]:
                return agreed(found)
        return ()

    def method(rel: str, levels: list, name: str, labels: tuple, static: bool | None) -> list[Signature]:
        """The declarations a send may reach: the nearest type's that its arguments fit, none when a further one with
        other parameters fits too; the `static` ones or the instances', None for both."""
        chosen = []
        for level in levels:
            if level is None and not chosen:
                return []
            fit = []
            for key in level or ():
                own, unsure = ([s for s in methods[k].get(name, ()) if s.module in reached(module[rel])
                                and (static in (None, s.static) or name == "init") and _fits(labels, s.parameters)]
                               for k in (key, ("", key[1].rpartition(".")[2])))
                if not chosen and (unsure or not own and name in fields[key]):
                    return []
                fit += own + unsure
            if chosen or not fit:
                if any(s.takes not in {c.takes for c in chosen} for s in fit):
                    return []
                continue
            required = [s for s in fit if s.abstract]
            if required and len(required) < len(fit) and len(level) == 1:  # a protocol's requirement and its default
                default = [s for s in fit if not s.abstract]
                if {s.takes for s in default} != {s.takes for s in required}:
                    return []
                fit = required if level is levels[0] else default
            if len({s.group for s in fit}) > 1:
                return []
            chosen = fit
        return chosen

    def settle(rel: str, use: generic.Use):
        m = use.kind == "send" and len(use.text) < generic.TEXT and PATH.fullmatch(use.text)
        if not m or m[3] != use.name:
            return None
        first, *rest = re.split(r"[?!]?\.", m[1])
        owner, scope = use.owner, home(rel, _class(use.owner))
        names_ = bound[rel, owner]
        static = first[0].isupper()
        if first in ("self", "Self", "super"):
            found = None if first in names_ else scope and (scope, False)
            if not static:  # a nested function's `self` is of either
                static = None if owner is None or owner.local else (rel, owner) in statics
        elif first[0].isupper():
            path = [first]
            while rest and rest[0][0].isupper():
                path.append(rest.pop(0))
            found = find(rel, scope, ".".join(path))
            found = found and (found, False)
        elif first in names_:
            found = agreed([written(rel, scope, t) for t in names_[first]])
            seen = field(scope, first) if scope else ()
            if seen != found and (seen != () or owner and owner.kind == "class"):
                return None  # a local of a block, a property out of it, or a stored closure's, unknown out of it
        elif owner is None or owner.local or first in IMPLICIT or not scope:
            return None
        else:
            found = field(scope, first)
        for name in rest:
            found, static = found and field(found[0], name), False
        if not found or found[1] and not m[2]:
            return None
        levels = lineage(found[0])
        if m[1] == "super":
            if len(levels) < 2 or not levels[1] or kinds.get(levels[1][0], "protocol") == "protocol":
                return None
            levels = levels[1:]
        chosen = method(rel, levels, use.name, use.labels, static)
        if not chosen or chosen[0].abstract and concrete[use.name] == 1:
            return None
        exact = [s for s in chosen if len(s.parameters) == len(use.labels) and "{" not in use.labels]
        if len(chosen) > 1 and len(exact) == 1 and all(set(exact[0].takes) <= set(s.takes) for s in chosen):
            chosen = exact  # Swift prefers the one that leaves no default
        return [chosen[0].id if len(chosen) == 1 else chosen[0].group], "ours?", "chosen"

    return settle

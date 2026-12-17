"""The Java reader (T-0180, ADR 0003's dedicated reader on guava's proof): the JVM family's nodes and links as the
generic reader makes them (`generic.JVM`, Java and Kotlin one entry, T-0042), and, before the name decides, a Java
call settled for sure by Java's own scopes (`resolve`):

- a bare call `f()` or `this.f()` by the nearest class that has `f`: the enclosing class, up its chain of host classes
  (`extends`, then `implements`), then its outer classes, then the file's static imports (single, then on demand). A
  chain that reaches a class outside the host (junit's `TestCase`) before any `f`, and no host class has it after:
  `external`, never a namesake by name. `super.f()` from the superclass;
- `C.f()` by the class `C` names: the file's own classes and their nested ones, its single-type imports, its package's
  classes, its on-demand imports, a whole path (`a.b.C`); `f` on `C` or up its chain. A class outside the host (an
  import of a package the host does not declare, `java.lang`'s `Math`) is `external`;
- a class path declared in several files (guava's `android/` and root trees, T-0180) is the caller's nearest: the one
  that shares the longest folder with the caller's file, else the shortest source root (its folder less its package's
  folders); a tie settles nothing.

Anything else (a send on a variable `x.f()`, T-0181; a name it cannot resolve: a Kotlin file's class `FooKt` or its
`@file:JvmName`, a file that does not parse) is left to the generic reader's name, as before. A class's member classes
it inherits from the host shadow the imports and the package, as Java's; a bare call to `Object`'s method (`toString()`)
no host class up the innermost class's chain declares is `external`, never an outer class's.
shortcut: a variable or a field named like a class (`Foo.f()` with a local `Foo`) is taken for the class, and an
upper-case name with no lower-case letter (`INSTANCE.f()`, but also `URL.f()`) for a variable; to read the names a
method declares (T-0181) if a host's calls suffer.
shortcut: the chain is walked by name, not by signature, so `f(int)` of a subclass hides `f()` of its base; and what the
generic reader keeps no node for is taken as absent (a `native` method, an enum's `name()`, a record's accessors), a
static method of an interface as inherited; to compare the arguments and read the modifiers if a host's calls up a
chain go to the wrong class.
shortcut: a name a file imports statically one by one wins over a class outside the host up the chain, which may declare
it too (guava's tests extend junit's `TestCase`); to read the JDK's and the libraries' members if a host's calls are
misled.
shortcut: a Kotlin class's members (a companion's, an extension) are left to the name, and a member class inherited from
outside the host is not looked for; to read them if a host's Java calls to its Kotlin suffer (T-0181).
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
from typing import NamedTuple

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


def resolve(project, files: list) -> callable:
    """`generic.contribute`'s `resolve`: the tables of the family's files read, and the function that settles a Java
    call or send for sure, or leaves it (None)."""
    classes: dict[tuple[str, str], Class] = {}
    by_path: dict[str, list[Class]] = {}
    methods: dict[tuple[str, str], dict[str, list[tuple[str, bool]]]] = {}  # its methods by name: (id, abstract)
    bases: dict[tuple[str, str], list[tuple[str, bool]]] = {}  # a class's supertypes as written: (text, `extends`)
    packages, imports = set(), {}
    for rel, _, held, uses in files:
        package = next((u.text for u in uses if u.kind == "package"), "")
        packages.add(package)
        java = rel.endswith(".java")
        if java:
            imports[rel] = _imports((project.root / rel).read_bytes())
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
        for u in uses:
            if u.kind == "reference" and u.heir and (m := re.match(r"extends|implements", u.text)):
                written = re.search(r"[\w$.]*$", u.text[m.end():].rsplit(",", 1)[-1])[0]
                bases.setdefault((rel, u.heir), []).append((written, m[0] == "extends"))
    # the host's class names, no outside class's: a file's that does not parse too (guava's `Preconditions.java`), and
    # a Kotlin file's class renamed by `@file:JvmName` (moshi's `MoshiTesting`), its `FooKt` aside (`type_of`)
    named = {c.whole.rsplit(".", 1)[-1] for c in classes.values() if not c.anonymous} | \
        {p.stem for p in project.files(".java")} | \
        {m[1].decode() for rel, *_ in files if rel.endswith(".kt")
         for m in JVM_NAME.finditer((project.root / rel).read_bytes().split(b"\npackage", 1)[0])}
    roots = {p.split(".", 1)[0] for p in packages if p}  # a whole path's first name: `com` of `com.google`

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

    @functools.cache
    def type_of(rel: str, context: str, text: str) -> list[Class] | str | None:
        """The classes a type's text names in a file's class `context`, OUTSIDE, or None (unknown): by Java's scopes,
        each enclosing class's member classes (its own, then those it inherits from the host), the file's classes, its
        single-type imports, its package, its on-demand imports."""
        if (rel, context, text) in resolving:
            return None
        resolving.add((rel, context, text))
        try:
            return located(rel, context, text)
        finally:
            resolving.discard((rel, context, text))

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

    @functools.cache
    def supertypes(key: tuple[str, str]) -> tuple[list, list]:
        """A class's supertypes, resolved: (its `extends`, its `implements`), each a Class, OUTSIDE or None."""
        rel, whole = key
        context = whole.rsplit(".", 1)[0] if "." in whole else ""
        levels = ([], [])
        for text, extends in bases.get(key, []):
            t = type_of(rel, context, text) if context else type_of(rel, whole, text)
            levels[0 if extends else 1].append(nearest(rel, t) if isinstance(t, list) else t)
        return levels

    walking = set()

    @functools.cache
    def walk(key: tuple[str, str], name: str) -> tuple | str | None:
        """`name` on a class or up its chain: ("found", id), OUTSIDE, NONE, or None (unknown: a Kotlin class, a
        supertype unresolved, several at one level)."""
        if not classes[key].java:  # Kotlin's members (a companion's, an extension) are left to the name
            return None
        if own := methods.get(key, {}).get(name):
            ids = {i for i, abstract in own if not abstract} or {i for i, _ in own}
            return ("found", next(iter(ids))) if len(ids) == 1 else None
        if key in walking:  # a cycle (`class A extends A`)
            return NONE
        walking.add(key)
        try:
            unknown = outside = False
            for level in supertypes(key):
                results = [walk((c.rel, c.whole), name) if isinstance(c, Class) else c for c in level]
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
        if u.kind == "send":  # first what a send on a variable leaves at once: most of a host's (T-0181)
            if not u.text.endswith(f".{u.name}") or not QUALIFIER.fullmatch(q := u.text[:-len(u.name) - 1]):
                return None
            first = q.split(".", 1)[0]
            if first[:1].islower() and first not in roots and q not in ("this", "super") or CONSTANT.fullmatch(first):
                return None
        if not rel.endswith(".java") or (context := _class_of(u.owner)) is None or (rel, context) not in classes:
            return None
        if u.kind == "call":
            return bare(rel, context, u.name)
        if q == "this":
            return verdict(walk((rel, context), u.name))
        if q == "super":
            above = supertypes((rel, context))[0]
            if len(above) != 1 or above[0] is None:
                return None
            return verdict(above[0] if above[0] == OUTSIDE else walk((above[0].rel, above[0].whole), u.name))
        return sent(rel, context, q, u.name)

    @functools.cache
    def sent(rel: str, context: str, q: str, name: str) -> tuple[list[str], str] | None:
        """`C.f()`: `f` on the class `C` names, or up its chain."""
        t = type_of(rel, context, q)
        if t == OUTSIDE:
            return [], "external"
        c = nearest(rel, t) if t else None
        return verdict(walk((c.rel, c.whole), name)) if c else None

    return settle


contribute = functools.partial(generic.contribute, generic.JVM, resolve=resolve)

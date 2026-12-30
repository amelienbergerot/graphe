"""The C# reader (T-0198): the generic reader's nodes and links (`generic.CSHARP`), and, before the name decides, a send
on a class settled: `X.m()`, `X` a capitalised name and no name the send can see, is `external` when `X` is no class of
the host, and `X`'s static `m` when one class of the host is `X` (T-0201), its own or its nearest host base's, by name.
C#'s properties are capitalised as its classes are, so `X` is looked for among the fields, properties, events,
parameters, locals and type parameters of the send's class, of its outer classes, of their host bases, and of the host
classes the file opens by `using static`. A class whose base is not the host's, or not one its file reaches, may inherit
any name: its sends are left to the name, as before; a library's interface (`IDisposable`, by its name) brings none. So
are those of a file with code out of any class: the grammar loses a class it misreads, or ends it early, and its names
are out of place (top-level statements are such too). A host's class is `X` only where the send reaches it, as a library
may have one so named (LINQ's `Enumerable`): in the namespace of the file or one around it, or one opened by a `using`,
a `global using` or a project's `<Using Include>`, but where the file opens a library's inside its own; a nested class
from its outer class, its heirs and a `using static`. Otherwise, and when several classes of the host are `X` or `X` has
several `m` (copies of a class), the send is left to the name, but where the file sees one of them only (T-0213). Classes
of one name in one namespace are in as many assemblies: the one of the file's folder is meant, else, from a file in a
project's folder, one in a project's too (T-0214).

`x.M()`, `this.x.M()` and `x.y.M()` (T-0208) go to the `M` of the type of the last name, found as `this.M()`'s below,
but an instance's, unless `x` is named as its type. `x` is what binds it nearest: a local or a parameter in scope
(`Use.bound`, the generic reader's), else a field or a property of its class, its bases, then the classes around it,
those it may see. A name's type is the one written, or its `new C(..)`'s; one with none hides a field all the same. A
type is found as a base is, from its own class first, `Outer.C` and `N.C` only where `Outer` and `N` are seen. Left to the name:
a type of several classes or none of the host's, a type parameter, a `C?` of a struct without `?.`, an interface's `M`
with no body (one with a body is by name, `ours?`), and an `M` no host class has, which may be an extension's. By name
too, as `this.M()` is, when an extension method of the host is an `M` of the call's count: C# takes it when no `M` of the
class suits the arguments, whose types are not read. A bare or a `base.` call never reaches one.

`base.M()`, `this.M()` and a bare `M()` (T-0205) go to the `M` C# reaches: the nearest host base's for `base.`, the
class's own first for the others, then, for a bare one, that of the classes around it, each with its bases. On the way, a
class is told from its namesakes (`Class`): a partial one is its parts, `C` and `C<T>` are two, a base is the class its
file sees first, of its type arguments' count. `object` is the last base: its `Equals(a, b)` is an overload farther up. An `M` of another count of arguments, a base's private one and an explicit `void I.M()` are passed
over. Sure (`ours`) when every base up to the last is one class of the host; by name (`ours?`) when `M` is found before
a base that may be a library's, which may have an overload. Left to the name: an `M`
that is a field, a property, an event, without a body or in a misread file, a farther base's overload of the same
count, a name that a local, a parameter or a local function of the class has, a call in an interface, a base in a file
of several namespaces, one that an `#if` chooses.

Such a call is `external` (T-0211) when no `M` of the host suits its count and `object` has one that does: C# looks in
the innermost class first, `object` its last base, so an outer class's `Equals(a, b)` is never a nested one's. So is one
whose class has an `M` of other counts only, and a library's base; and a bare one that no class around has an `M` for,
nor a host's class opened by `using static`, when one of them has a library's base or the file opens a library's class
so. A library's base is one whose name no class of the host has, in any namespace, nor a misread file's text.

The value of a call, `x.F()`, `F()`, `C.F()`, has the type `F` declares (T-0214), so `x.F().G().M()`, `var y = x.F()` and
`(await x.F()).M()` are read, `((C)x).M()` too. Overloads of one count are told by the arguments that show what they are,
a lambda, a string, a number, a `typeof` (`Method.fits`); those left must return one type, but `Entry<T>(T a)` goes before
`Entry(object a)`. An `M` no class of the type has is the host's one extension method for that type, or its nearest base,
by name. Past an interface, an extension or a library's base, the type is no longer sure, nor is the link.

An untyped lambda's parameter, `x.F(b => b.M())`, has the type `F` gives it (T-0219): the `C` of the `Action<C>`, the
`Func<C, R>` or the `Expression` of one at the lambda's place, an `F` found as for a call's value; so a lambda in a lambda
follows from the outer one. The overloads left must agree, those whose delegate takes another count of parameters, or that
take a class there, passed over (`Method.given`).
shortcut: `x[0].M()`, `x as C`, a type parameter's value (`T F<T>()`, `Fixture.CreateContext()`), a lambda given to a
library's method (`Select`), to a delegate of the host's or to `new C(..)`, a method or a property an interface inherits,
an extension of an interface (`IQueryable<T>`), a path over `generic.TEXT` are left to the name; to bind a type parameter
by its receiver or its `where` if a host's sends stay `ambiguous`.
shortcut: for `X.m()`, a class is known by its bare name, so the names of all its namesakes are seen, and a local is seen
in its whole class: a send is left to the name too often; to scope them if a host's sends stay `ambiguous`.
shortcut: a library's class opened by `using static` is taken to bring no property; to read it as an outside base if a
host's send is wrongly `external`.
shortcut: a `<Using Include>` opens its namespace to every file, not its project's only, one with an `Alias` is not
followed, a `namespace B {` inside `namespace A {` is read as `A` and `B`, both the file's, and a base named as a nested
class of the host is taken for it; to read each if a host's send goes to a namesake, or stays `ambiguous`.
shortcut: only a bare `X` is a class, not `N.X.m()` nor `pb::X.m()`; to read the path if a host's stay `ambiguous`.
shortcut: a name in lower case (`m()`, `this.m()`) is not looked for in the bases; to read them if a host's stay
`ambiguous`.
shortcut: a base in a file that is not read (excluded, generated by the build) is a library's, as is one the grammar
loses inside another class; one that only the generated part of a `partial` class names (XAML's, Razor's, a source
generator's) is unknown, so `ToString()`, `Equals(1, 2)`, or a bare call in a file that opens a library's class by `using
static`, is `external` though that base has it; an `[Optional]` parameter counts as one the call must give; to tell them
if a host's bare call is wrongly `external`.
shortcut: `base.M()` and `this.M()` that no class of the host has, past a library's base, are left to the name; to make
them `external` as a bare call is if a host's go to a namesake.
shortcut: a class lost by the grammar is unknown to the other files too, a send on it there `external`; to read its name
from the text if a host's `callers` miss one.
"""
from __future__ import annotations

import functools
import re
from collections import defaultdict
from typing import NamedTuple

from graphe import generic

USING = re.compile(r"<Using\s([^>]*)>")  # a project's own `global using`
ATTRIBUTE = re.compile(r"""(\w+)\s*=\s*["']([^"']*)""")
PATH = re.compile(r"(\w+::)?([\w.]+)$")  # a base's, at the end of its text: `pb::N.C`
STEP = re.compile(r"(\w+)([?!]*)\.")  # of a send's text, `x?.` in `x?.y.M`
SENT = re.compile(r"(?:\w+[?!]*\.)+\w+")
TYPE = re.compile(r"(\w+::)?([\w.]+)(?:`(\d+))?(\??)")  # `generic._cs_type`
CLASSES = ("class_declaration", "interface_declaration", "struct_declaration", "record_declaration", "enum_declaration")
VALUES = {"struct", "enum", "record"}  # a `C?` of one is no `C`; a record may be one
OBJECT = {"Equals": (1, 2), "ReferenceEquals": (2,), "GetHashCode": (0,), "GetType": (0,), "ToString": (0,),
          "MemberwiseClone": (0,)}  # `object`'s methods, every class's, and their arguments' counts
HELD = {"member", *generic.USES}
INTERFACE = re.compile(r"(?:.*\.)?I[A-Z]\w*")
DECLARED = re.compile(r"\b(?:class|struct|record(?:\s+(?:class|struct))?)\s+(\w+)")
# T-0214: by what an argument is, the parameters it is never given to (`generic._cs_arguments`, `_cs_kinds`)
NEVER = {"=>": {'"', "0", "object", "Type", "class"}, "()": {'"', "0", "Type", "class"}, '"': {"=>", "0", "Type"},
         "0": {"=>", '"', "Type"}, "Type": {"=>", '"', "0"}}
LIBRARY = ""  # a class's base outside the host


class Class(NamedTuple):
    """A class of the host, told from its namesakes: a partial one is all its files, any other its declaration."""
    kind: str
    name: str  # `Outer.C`
    rank: int  # its type parameters' count: `C` and `C<T>` are two
    at: tuple  # its namespace, or its file and line


class Field(NamedTuple):
    """A class's field, property, event or primary constructor's parameter."""
    at: tuple[str, str, int]  # its file, its class's whole name, its line
    type: str  # `generic._cs_type`
    words: frozenset[str]  # its declaration's type, its modifiers, and `I.` when it is an interface's


class Method(NamedTuple):
    id: str | None  # None without a body
    group: str | None  # its overloads' node
    arity: int | None
    words: frozenset[str]  # its modifiers, `I.` when it is an interface's (`void I.M()`), `generic._takes`
    file: str
    type: str  # `generic._cs_returned`
    kinds: tuple[str, ...]  # `generic._cs_kinds`, "class" for a class of the host or an interface, "" for another type
    gives: tuple[tuple[str, tuple[str, ...] | None], ...]  # `generic._cs_gives`

    def fits(self, count: int | None, labels: tuple[str, ...] | None) -> bool:
        """Whether it takes a call's count of arguments, its type arguments if it has some, and the arguments a call
        shows to be a lambda, a string.."""
        if labels and labels[0] == "<" and not any(w[0] == "<" for w in self.words):
            return False
        if labels and count is not None and any(k in NEVER.get(a, ()) for a, k in zip(
                labels[labels[0] == "<":], self.kinds, strict=False)):
            return False
        if None in (self.arity, count):
            least, _, most = next((w for w in self.words if w[0].isdigit()), "0-").partition("-")
            return count is None or int(least) <= count <= int(most or count)
        return self.arity == count

    def given(self, given: tuple[int | str, int, int], extends: bool = False) -> str | None:
        """T-0219: the type it gives a lambda's parameter (`generic.Value.given`), "" when it is not told, None when it
        takes no such lambda there."""
        place, index, count = given
        at = next((i for i, (name, _) in enumerate(self.gives) if name == place), len(self.gives)) \
            if isinstance(place, str) else place + extends
        if at >= len(self.gives):  # a `params`' second
            return None if isinstance(place, str) else ""
        types = self.gives[at][1]
        if types is None:  # a delegate of the host's maybe; C# infers no `T` from an untyped lambda
            return None if self.kinds[at] in NEVER["=>"] or self.kinds[at] == "T" else ""
        return types[index] if len(types) == count else None


@functools.cache
def words_of(header: str) -> frozenset[str]:
    return frozenset(header.split())


def _explicit(words: frozenset[str]) -> bool:
    """Whether a member is an interface's, `void I.M()`: no name reaches it."""
    return any(w.endswith(".") for w in words)


def _bare(path: str) -> str:
    """The last name of a path, without type arguments: `D` for `A.B<int>.D<C<E.F>>`."""
    while path != (path := re.sub(r"<[^<>]*>", "", path)):
        pass
    return re.split(r"[.:]", path)[-1]


def _class(owner: generic.Definition | None) -> str:
    """The class a use is in, "" out of any: in a file's body, in a function (a method whose class is lost)."""
    return "" if owner is None else owner.name if owner.kind == "class" else owner.name.rpartition(".")[0]


def resolve(project, files: list):
    """What settles a use, for `generic.contribute`."""
    classes, broken = set(), set()
    opened = defaultdict(set)  # by file: the classes it opens
    names, bases = defaultdict(set), defaultdict(set)  # by a class's bare name
    paths = defaultdict(set)  # by a class's bare name: its whole ones, one for a partial class's files
    methods = defaultdict(list)  # by a class's bare name and a method's: its ids
    static = set()  # those of a static method, one of its overloads at least
    within, homes = {}, defaultdict(set)  # the namespaces of a file, of a class's files by its bare name
    using, inner = defaultdict(set), defaultdict(set)  # by file: those it opens, those it opens inside its own
    shared, everywhere = set(), set()  # the namespaces, the classes every file opens
    lost = set()  # no library's class for sure: a project's aliases, the classes the grammar may have lost
    for tag in (t for suffix in (".csproj", ".props", ".targets") for p in project.files(suffix)
                for t in USING.findall(p.read_text("utf-8", "replace"))):
        given = dict(ATTRIBUTE.findall(tag))
        if "Alias" in given:
            lost.add(given["Alias"])
        else:
            (everywhere if given.get("Static", "").lower() == "true" else shared).update(
                re.split(r"[;\s]+", given.get("Include", "")))
    everywhere = {c.rsplit(".", 1)[-1] for c in everywhere}
    heirs = []  # (file, a base list's use)
    placed = defaultdict(list)  # by file and whole name: the (line, class) of each declaration
    named = defaultdict(set)  # by a bare name: the classes
    local = set()  # those only their file sees, `file class C`
    unsure = set()  # those of one line and name, whose parts are not told
    varied = set()  # those whose base an `#if` chooses
    split = set()  # the names and ranks of a partial class with a part in a file of several namespaces
    holder = {}  # by nested class: the one it is in
    aliases = {}  # by file (every one's: "") and name: the path a `using X = N.C;` names
    spaces_of, files_of = defaultdict(set), defaultdict(set)  # by class: its namespaces, its files
    own = defaultdict(list)  # by class and name: its methods
    extending = defaultdict(list)  # by name: the extension methods, each with its class
    shown = set()  # the nested classes an heir of their outer one sees, not private
    # by class and name: its fields, properties, events (a delegate maybe) and primary constructor's parameters
    fields = defaultdict(lambda: defaultdict(list))
    inside_of = defaultdict(set)  # by file and class's whole name: the names its methods declare
    lists = defaultdict(list)  # by class: the first base of each of its parts, (file, use)

    def at(rel: str, whole: str, line: int) -> Class | None:
        """The class of that name a line of a file is in."""
        if len(places := placed.get((rel, whole), ())) == 1:
            return places[0][1]
        return next((cls for start, cls in reversed(places) if start <= line), None)

    def enclosing(rel: str, whole: str, line: int) -> tuple[Class | None, ...]:
        """That class, then those it is nested in."""
        around = []
        while whole:
            around.append(at(rel, whole, line))
            whole = whole.rpartition(".")[0]
        return tuple(around)

    declared = {d.name.rpartition(".")[2] for _, _, held, _ in files for d in held if d.kind == "class"}

    @functools.cache
    def kinds_of(kinds: tuple[str, ...]) -> tuple[str, ...]:
        """`Method.kinds`: a delegate, which a lambda may be given to, is no class."""
        return tuple(k if k[:1] != ":" else "class" if k[1:] in declared or INTERFACE.fullmatch(k[1:])
                     and k[3:4].islower() else "" for k in kinds)

    for rel, _, held, uses in files:
        inside = False
        within[rel] = [u.text for u in uses if u.kind == "package"] or [""]
        for d, i in held.items():
            if d.kind == "class":
                outer, _, bare = d.name.rpartition(".")
                classes.add(bare)
                paths[bare].add((within[rel][0], d.name))
                homes[bare].update(within[rel])
                if outer:  # a nested class is seen as a member is, by its whole name
                    names[outer.rsplit(".", 1)[-1]].add(d.name)
            elif d.kind == "method":
                methods[tuple(d.name.rsplit(".", 2)[-2:])].append(i)
        if any(u.kind in HELD and not _class(u.owner) for u in uses):
            broken.add(rel)
        for u in uses:
            if u.kind == "member":
                names[_class(u.owner).rsplit(".", 1)[-1]].add(u.name)
            elif u.kind == "using":
                (shared if u.qualifier else inner[rel] if inside else using[rel]).add(u.text.removeprefix("global::"))
            elif u.kind == "static":
                (everywhere if u.qualifier else opened[rel]).add(_bare(u.text))
            elif u.heir:
                heirs.append((rel, u))
            elif u.kind == "alias":
                aliases["" if u.qualifier else rel, u.name] = u.text
            inside = inside or u.kind == "package"
        told = [u for u in uses if u.owner and (u.kind == "member" or u.kind == "header" or u.heir)]
        for u in told:  # the classes, before what they hold
            if u.kind == "header" and u.text.startswith(CLASSES):
                words, whole = words_of(u.text), u.owner.name
                rank = u.text.count(",") + 1 if "<" in u.text else 0
                partial = "partial" in words and len(within[rel]) == 1
                cls = Class(u.text.split("_")[0], whole, rank, (within[rel][0],) if partial else (rel, u.line))
                if (places := placed[rel, whole]) and places[-1][0] == u.line:
                    unsure.update((cls, places[-1][1]))
                places.append((u.line, cls))
                named[u.name].add(cls)
                if "file" in words:
                    local.add(cls)
                if "#if" in words:
                    varied.add(cls)
                if "partial" in words and not partial:
                    split.add((whole, rank))
                if "." in whole:
                    holder[cls] = at(rel, whole.rpartition(".")[0], u.line)
                    if not words.isdisjoint(("public", "protected", "internal")) or holder[cls] is None \
                            or holder[cls].kind == "interface":
                        shown.add(cls)
                spaces_of[cls].update(within[rel])
                files_of[cls].add(rel)
        groups = {(d.kind, d.name): i for d, i in held.items()}
        firsts = {}
        for u in told:
            if not (cls := at(rel, whole := _class(u.owner), u.line)):
                continue
            if u.heir:  # every base's text starts with its list: the first's is the shortest
                part = cls, max(start for start, _ in placed[rel, whole] if start <= u.line)
                firsts[part] = min(firsts.get(part, u), u, key=lambda b: len(b.text))
            elif u.kind == "member":
                if u.text == "local":
                    inside_of[rel, whole].add(u.name)
                else:
                    fields[cls][u.name].append(Field((rel, whole, u.line), u.qualifier, words_of(u.text)))
            elif not u.text.startswith(CLASSES):
                body, words = held[u.owner] if u.owner.kind != "class" else None, words_of(u.text)
                if "method_declaration" in words:
                    own[cls, u.name].append(Method(
                        body, body and groups.get(("method", u.owner.name)), u.arity, words, rel, u.qualifier,
                        kinds_of(u.labels), u.gives))
                    if "this" in words:
                        extending[u.name].append((cls, own[cls, u.name][-1]))
                if body and "static" in words:
                    static.add(tuple(u.owner.name.rsplit(".", 2)[-2:]))
        for (cls, _), u in firsts.items():
            lists[cls].append((rel, u))
    lost.update(c for rel in broken for c in DECLARED.findall((project.root / rel).read_text("utf-8", "replace")))
    unsure |= {c for of in named.values() for c in of if (c.name, c.rank) in split} if split else set()
    spaces = set().union(*homes.values())
    for rel, opens in inner.items():  # `using B;` in `namespace A.C` opens `A.C.B`, `A.B` or `B`
        around = [own.split(".")[:k] for own in within[rel] for k in range(own.count(".") + 1, 0, -1)]
        inner[rel] = {next((w for a in around if (w := ".".join([*a, n])) in spaces), n) for n in opens}

    @functools.cache
    def seen_from(rel: str) -> tuple[set[str], set[str]]:
        """The namespaces of a file and those it opens inside, those opened outside."""
        return inner[rel].union(within[rel]), shared | using[rel]

    def reached(rel: str, home: set[str]) -> bool:
        """Whether a file sees one of the namespaces of a class: its own or one it opens inside, then, unless a
        library's is opened inside too and may have the name, one around its own or one opened outside."""
        inside, outside = seen_from(rel)
        if not home.isdisjoint(inside):
            return True
        return inner[rel] <= spaces and (
            not home.isdisjoint(outside)
            or any(f"{own}.".startswith(f"{n}." if n else "") for own in within[rel] for n in home))

    for rel, u in heirs:  # a base its file does not see as the host's class is one outside the host, `.Page`
        alias, path = PATH.search(u.text).groups()
        if path.rsplit(".", 1)[-1] != u.name:  # by a `using X = N.C;`, a host's (T-0197)
            known = True
        elif alias or "." in path:
            known = any(f".{n}.{whole}".endswith(f".{path}") for n in homes[u.name] for _, whole in paths[u.name])
        else:
            known = any("." in whole for _, whole in paths[u.name]) or reached(rel, homes[u.name])
        bases[u.heir.rsplit(".", 1)[-1]].add(u.name if known else f".{u.name}")

    @functools.cache
    def seen(whole: str) -> set[str] | None:
        """The names a class sees, None when a base outside the host may bring others."""
        found, done, todo = set(), set(), whole.split(".")
        while todo:
            if (cls := todo.pop()) in done:
                continue
            done.add(cls)
            if cls in classes:
                found |= names[cls]
                todo += bases[cls]
            elif not INTERFACE.fullmatch(cls):
                return None
        return found

    def inherited(cls: str, name: str) -> str | None:
        """The static method a class of the host, the one so named, has by that name, its own or its nearest host
        base's (an interface's is not inherited); None when a base outside the host may bring one first."""
        done = set()
        while len(paths[cls]) == 1 and cls not in done:
            done.add(cls)
            if (cls, name) in static:
                found = methods[cls, name]
                return found[0] if len(found) == 1 else None
            base = [b for b in bases[cls] if not INTERFACE.fullmatch(b)]
            cls = base[0] if len(base) == 1 else ""
        return None

    @functools.cache
    def parent(cls: Class) -> Class | None | bool | str:
        """The class of the host a class extends, None for none, `LIBRARY` for one outside the host, False when it is not
        told: one of several, a namesake's."""
        if cls in climbing or cls in varied:
            return False
        climbing.add(cls)
        found = {_base(cls, rel, u) for rel, u in lists[cls]} - {None} if cls.kind != "struct" else set()
        climbing.remove(cls)
        return None if not found else found.pop() if len(found) == 1 else False

    climbing = set()  # those whose base is looked for, a cycle's (misread code)

    def _base(cls: Class, rel: str, u: generic.Use) -> Class | None | bool | str:
        alias, path = PATH.search(u.text).groups()
        if path[0] == ".":  # `Outer<int>.C`, its start unread
            return False
        written, (path, of) = path, find(rel, holder.get(cls), alias, path, u.arity or 0, cls)
        if of is None:
            return False
        if not of and INTERFACE.fullmatch(path) and path.rsplit(".", 1)[-1][2:3].islower():  # not `IOException`
            return None
        if not of and path == written and foreign(path.rsplit(".", 1)[-1]):
            return LIBRARY  # not by a `using X =`: an `#if` may give two
        if of and all(c.kind == "interface" for c in of):
            return None
        return of.pop() if len(of) == 1 and alias in (None, "global::") else False

    def foreign(name: str) -> bool:
        """Whether no class of the host has that name, seen from the file that writes it or not."""
        return not (named.get(name) or named.get(f"@{name}") or name in lost)

    def find(rel: str, scope: Class | None, alias: str | None, path: str, rank: int, but: Class | None = None):
        """The path a file's name stands for, its `using X =` read, and the classes of the host it may be, seen from a
        class (`but` that one), None when they are not told."""
        target = None if alias else aliases.get((rel, path)) or aliases.get(("", path))  # its types are not kept
        path = target or path
        of = {c for c in named[path.rsplit(".", 1)[-1]] if c != but and (c not in local or rel in files_of[c])
              and (target or c.rank == rank)}
        if target or alias or "." in path:
            of = {c for c in of if any(f".{n}.{c.name}".endswith(f".{path}") for n in spaces_of[c])}
        else:  # as C# looks: in each class around, then its bases, in the namespace, then where the file opens
            closest, outer = set(), scope
            while outer and not closest:
                at_level, done = outer, set()
                while at_level and at_level not in done and not closest:
                    done.add(at_level)
                    closest = {c for c in of if holder.get(c) == at_level and (at_level == outer or c in shown)}
                    at_level = parent(at_level)
                outer = holder.get(outer)
            of = {c for c in of if "." not in c.name and reached(rel, spaces_of[c])}
            near = {c for c in of if not spaces_of[c].isdisjoint(within[rel])}
            if not closest and any(c.kind != "interface" for c in of) and (
                    len(within[rel]) > 1 or any(len(spaces_of[c]) > 1 and (len(of) > 1 or not all(
                        reached(rel, {n}) for n in spaces_of[c])) for c in of)):
                return path, None  # a file of several namespaces does not say which one a class is in
            of = closest or near or of
        if len({(c.name, *spaces_of[c]) for c in of}) == 1 < len(of):  # T-0213: one an assembly
            of = {c for c in of if any(f.rpartition("/")[0] == rel.rpartition("/")[0] for f in files_of[c])} or of
            if compiled(rel):  # not a copy in no project: efcore's `DbContext` in its `eng/../fixtures` (T-0214)
                of = {c for c in of if any(map(compiled, files_of[c]))} or of
        return path, of

    projects = {p.relative_to(project.root).parent.as_posix() for p in project.files(".csproj")}

    @functools.cache
    def compiled(rel: str) -> bool:
        """Whether a file is in a project's folder."""
        return any(f in projects for f in [rel[:i] for i, c in enumerate(rel) if c == "/"] + ["."])

    @functools.cache
    def typed(rel: str, scope: Class, text: str) -> tuple[Class, bool] | None:
        """The class of the host a declaration's type is, and whether it is `C?`; None when it is not surely one."""
        if not (m := TYPE.fullmatch(text)):
            return None
        head, sep, rest = re.fullmatch(r"(\w+)(::|\.|)(.*)", text).groups()
        if sep and (target := aliases.get((rel, head)) or aliases.get(("", head))):  # `using pb = N;`: `pb::C`, `pb.C`
            if not (m := TYPE.fullmatch(f"{target}.{rest}")):  # a tuple's, a generic one's
                return None
        path, of = find(rel, scope, m[1], m[2], int(m[3] or 0))
        if not of or len(of) > 1 or m[1] not in (None, "global::"):
            return None
        cls = of.pop()
        if "." in path:  # `Outer.C`, `Outer` seen, or `N.C`, `N` whole or from a namespace around the file's
            around = {".".join(own.split(".")[:k]) for own in within[rel] for k in range(own.count(".") + 2)}
            if not (reached(rel, spaces_of[cls]) if cls.name == path else
                    scope.name.partition(".")[0] == cls.name.partition(".")[0] if cls.name.endswith(f".{path}") else
                    any(f"{n}.{cls.name}".removeprefix(f"{a}.") == path for n in spaces_of[cls] for a in around)):
                return None
        return cls, bool(m[4])

    @functools.cache
    def ancestry(cls: Class) -> set[Class]:
        """A class and its bases, as far as they are the host's."""
        found = set()
        while cls and cls not in found:
            found.add(cls)
            cls = parent(cls)
        return found

    def accessible(cls: Class, words: frozenset[str], around: tuple[Class, ...]) -> bool:
        """Whether a member of a class, by its modifiers, is seen from a class in `around`."""
        return cls in around or cls.kind == "interface" or not words.isdisjoint(("public", "internal")) \
            or "protected" in words and any(cls in ancestry(c) for c in around)

    @functools.cache
    def field(cls: Class, name: str, around: tuple[Class, ...]) -> tuple[Class, bool] | None | tuple[()]:
        """The type (`typed`) of the field a class has or inherits, () when it has none, None when it is not told."""
        done = set()
        while cls:
            if cls in done or cls in unsure or not files_of[cls].isdisjoint(broken):
                return None
            done.add(cls)
            here = [f for f in fields[cls].get(name, ()) if not _explicit(f.words)
                    and ("record_declaration" in f.words or accessible(cls, f.words, around))]
            if here:
                found = {typed(f.at[0], c, f.type) if (c := at(*f.at)) else None for f in here}
                return found.pop() if len(found) == 1 else None
            if cls.kind == "interface":  # its bases are not read
                return None
            cls = parent(cls)
        return () if cls is None else None

    def unread(cls: Class) -> bool:
        """Whether a class's methods, or its base, may not all be told."""
        return cls in unsure or cls.kind == "interface" or not files_of[cls].isdisjoint(broken)

    @functools.cache
    def member(cls: Class | None | bool | str, name: str, arity: int | None, labels: tuple[str, ...] | None,
               around: tuple[Class, ...], static: bool = True):
        """What `name(..)` is, looked for in a class of the host then its bases, from a class in `around` (its own, then
        those that enclose it), a static one too or not: `(target, verdict)`, `external` when only `object`'s or a
        library's base's suits the count, but no call's with type arguments, which passes over any that takes none; None when none has the name, `LIBRARY` when a base outside the host may, False when it cannot be told."""
        found, rivals, heard, written, done = None, 0, False, False, set()
        while cls:
            if cls in done or unread(cls):
                cls = False
                break
            done.add(cls)
            if not found and name in fields[cls]:
                return False
            here = [m for m in own.get((cls, name), ()) if not _explicit(m.words)
                    and accessible(cls, m.words, around) and (static or "static" not in m.words)]
            heard = heard or bool(here)
            fits = [m for m in here if m.fits(arity, labels)]
            if found:  # an overload a base adds may be the one meant
                rivals += sum("override" not in m.words for m in fits)
            elif written and fits or not fits and any("#if" in m.words for m in here):  # its count, by a branch
                return False
            elif fits:
                alone = all(len(placed[rel, cls.name]) == 1 for rel in files_of[cls])
                targets = {m.group if alone else m.id for m in fits if m.id or "partial" not in m.words}
                if len(targets) != 1 or None in targets:
                    return False
                found, rivals = targets.pop(), -sum(bool(m.words & {"override", "new"}) for m in fits)
            written = written or cls.kind == "record" and name in OBJECT and (cls, name) not in own  # by the compiler
            cls = parent(cls)
        counts = [n for n in OBJECT.get(name, ()) if arity in (None, n)]  # `object` is every class's last base
        if not found:
            if cls is not False and (labels or "")[:1] != ("<",) and (counts or heard and cls == LIBRARY):
                return (), "external"
            return False if heard else cls
        rivals += len(counts)
        return False if rivals > 0 else ([found], "ours" if cls is None else "ours?")

    @functools.cache
    def extended(name: str, arity: int | None, labels: tuple[str, ...] | None) -> list[tuple[Class, Method]]:
        """The host's extension methods that take such a call, their first parameter the receiver."""
        labels = labels and (*labels[:labels[0] == "<"], "", *labels[labels[0] == "<":])
        return [(c, m) for c, m in extending.get(name, ()) if m.fits(None if arity is None else arity + 1, labels)]

    def extension(cls: Class, name: str, arity: int | None, labels: tuple[str, ...] | None) -> list[tuple[Class, Method]]:
        """T-0214: those of the class, else of its nearest base."""
        of, done = defaultdict(list), set()
        for c, m in extended(name, arity, labels):
            if on := typed(m.file, c, m.kinds[0]):
                of[on[0]].append((c, m))
        while of and cls and cls not in done:
            if cls in of:
                return of[cls]
            done.add(cls)
            cls = parent(cls)
        return []

    @functools.cache
    def by_extension(cls: Class, name: str, arity: int | None, labels: tuple[str, ...] | None):
        """`x.name(..)` by the one extension method of the host for the type of `x`, when it has no such method."""
        if name not in extending or any(name in fields[c] or any(m.fits(arity, labels) for m in own.get((c, name), ()))
                                        for c in ancestry(cls)):
            return None
        found = {m.id for _, m in extension(cls, name, arity, labels)}
        return (list(found), "ours?") if len(found) == 1 and None not in found else None

    def doubted(name: str, arity: int | None, labels: tuple[str, ...] | None, found):
        """What `x.name(..)` is (`member`), by name when an extension method of the host takes that count: C# takes it
        when no method of the class suits the arguments, whose types are not read. Whatever type it extends: to read it
        would leave sure one in ten of those links (T-0208)."""
        if found and extended(name, arity, labels):
            return (found[0], "ours?") if found[0] else None
        return found

    def called(rel: str, around: tuple[Class | None, ...], on: str, name: str, arity: int | None,
               labels: tuple[str, ...] | None):
        """`base.M()`, `this.M()` and a bare `M()` (T-0205), `external` when nothing of the host can be it (T-0211)."""
        if None in around or not "A" <= name[0] <= "Z":
            return None
        if on:
            start = parent(around[0]) if on == "base" else around[0]
            if not start and unread(around[0]):  # its base may be in what is not read
                return None
            found = member(start, name, arity, labels, around) or None
            return doubted(name, arity, labels, found) if on == "this" else found
        hidden = False  # whether a library's base may have it, before the classes farther out
        for cls in around:
            if (found := member(cls, name, arity, labels, around)) == LIBRARY:
                hidden = True
            elif found is not None:
                return None if hidden else found or None
        if hidden or any(map(foreign, opened[rel])):
            statics = [c for o in opened[rel] | everywhere for c in named.get(o, ())]
            return None if any(name in fields[c] or (c, name) in own for c in statics) else ((), "external")
        return None

    def value_of(cls: Class, m: Method, step: generic.Step, given: tuple | None, extends: bool = False):
        """The type (`typed`) of what a method returns, or gives a lambda's parameter (T-0219)."""
        return typed(m.file, cls, m.given(given, extends) if given else
                     m.type.partition(" ")[2] if step.awaited else m.type)

    @functools.cache
    def returned(cls: Class | None | bool | str, step: generic.Step, around: tuple[Class, ...], static: bool,
                 given: tuple | None) -> tuple[Class, bool, bool] | None | tuple[()]:
        """T-0214: what a method of a class returns (`typed`, then whether it is sure), its own or its nearest base's of
        that count, or gives a lambda's parameter (T-0219); None when its overloads do not agree or one a library's base
        may add, () when no class has one."""
        found, rivals, others, heard, told, done = None, 0, set(), False, True, set()
        while cls:
            if cls in done or cls in unsure or not files_of[cls].isdisjoint(broken):
                return None
            done.add(cls)
            if not found and step.name in fields[cls]:
                return None
            here = [m for m in own.get((cls, step.name), ()) if not _explicit(m.words)
                    and accessible(cls, m.words, around) and (static or "static" not in m.words)]
            fits = [m for m in here if m.fits(step.arity, step.labels) and not (given and m.given(given) is None)]
            if not fits and any("#if" in m.words for m in here):
                return None
            heard = heard or bool(here)
            if not found:  # `Entry<T>(T a)`, not `Entry(object a)`
                near = [m for m in fits if not any(n.kinds != m.kinds and len(n.kinds) == len(m.kinds) and all(
                    a == b or (a, b) == ("T", "object") for a, b in zip(n.kinds, m.kinds, strict=True)) for n in fits)]
                fits, told = near, len(near) == len(fits)
            types = {value_of(cls, m, step, given) for m in fits}
            if found:
                rivals += sum("override" not in m.words for m in fits)
                others |= types
            elif fits:
                if len(types) > 1 or None in types:
                    return None
                found, rivals = types.pop(), -sum(bool(m.words & {"override", "new"}) for m in fits)
            if cls.kind == "interface":  # its bases are not read
                cls = False
                break
            cls = parent(cls)
        if not found:
            return () if cls is None and not heard else None
        if rivals > 0 and others != {found}:
            return None
        return *found, told and cls is None and not extended(step.name, step.arity, step.labels)

    @functools.cache
    def valued(rel: str, around: tuple[Class, ...], accessor: str, value: generic.Value) -> tuple[Class, bool, bool] | None:
        """The type of a value (`typed`), and whether it is sure."""
        if not value.steps:
            if not value.text:
                return (on := typed(rel, around[0], value.bound)) and (*on, True)
            return named_on(rel, around, accessor, value.bound, value.text)
        before, step = value.steps[:-1], value.steps[-1]
        if not before and not value.text and value.bound is None:  # a bare call
            for cls in () if step.name in inside_of[rel, around[0].name] else around:
                if (found := returned(cls, step, around, True, value.given)) != ():
                    return found
            return None
        on, static = valued(rel, around, accessor, generic.Value(value.text, value.bound, before)), False
        if on == () and not before and step.call:  # `C.F()`
            on, static = typed(rel, around[0], value.text), True
            on = on and (*on, True)
        if not on or on[1] and on[0].kind in VALUES:
            return None
        found = returned(on[0], step, around, static, value.given) if step.call else field(on[0], step.name, around)
        if step.call and not static and (found == () or on[0].kind == "interface" and not found):
            types = {value_of(c, m, step, value.given, True) for c, m in extension(
                on[0], step.name, step.arity, step.labels) if not (value.given and m.given(value.given, True) is None)}
            found = (*types.pop(), False) if len(types) == 1 and None not in types else None
        return found and (*found[:2], on[2] and (found[2] if step.call else True)) or None

    held_names = {"this", "base"}.union(*fields.values())

    @functools.cache
    def hosted(text: str | generic.Value) -> bool:
        """Whether a declaration's type may be a class of the host, or an alias: most are not."""
        if isinstance(text, generic.Value):
            return True
        m = TYPE.fullmatch(text)
        return m is not None and (m[2].rpartition(".")[2] in named or any(name == m[2] for _, name in aliases))

    def named_on(rel: str, around: tuple[Class, ...], accessor: str, bound: str | generic.Value | None,
                 path: str) -> tuple[Class, bool, bool] | None | tuple[()]:
        """The type of the last name of `x`, `this.x`, `x.y` (`typed`, but no `C?` one reads a member of by `?.`), and
        whether it is sure."""
        (first, mark), *rest = STEP.findall(f"{path}.")
        sure = True
        if isinstance(bound, generic.Value):
            on = valued(rel, around, accessor, bound)
            on, sure = on and on[:2], bool(on and on[2])
        elif bound is not None:
            on = typed(rel, around[0], bound)
        elif first == "this":
            on = around[0], False
        elif first == "base":
            on = (above := parent(around[0])) and (above, False)
        elif first in ("value", "field") and (accessor == around[0].name
                                              or accessor.rpartition(".")[2] in fields[around[0]]):
            return None  # an accessor's own
        else:
            on = ()
            for cls in around:  # a nested class hides the property of a farther one
                if (on := field(cls, first, around)) != () or any(
                        holder.get(c) in ancestry(cls) for c in named.get(first, ())):
                    break
            if on == () and rest:
                on = typed(rel, around[0], first)
        for name, after in rest:
            if not on or on[1] and "?" not in mark and on[0].kind in VALUES:
                return None
            on, mark = field(on[0], name, around), after
        return on and (on[0], on[1] and "?" not in mark, sure)

    def sent(rel: str, around: tuple[Class | None, ...], accessor: str, value: generic.Value, name: str,
             arity: int | None, labels: tuple[str, ...] | None):
        """`x.M()`, `this.x.M()`, `x.y.M()` (T-0208) and `x.F().M()` (T-0214), by the type of what is before `M`."""
        on = None if None in around else valued(rel, around, accessor, value)
        if not on or on[1] and on[0].kind in VALUES:
            return None
        cls = on[0]
        if cls.kind != "interface":  # `C C { get; }`: `C.M()` may be static
            named = not value.steps and value.text.rstrip("?!") == cls.name.rpartition(".")[2]
            found = member(cls, name, arity, labels, around, named)
            if not found:
                return by_extension(cls, name, arity, labels)
            found = doubted(name, arity, labels, found)
            return found if on[2] or not found else (found[0], "ours?") if found[0] else None
        fits = [m for m in own.get((cls, name), ()) if m.fits(arity, labels) and not _explicit(m.words)]
        if not fits:
            return by_extension(cls, name, arity, labels)
        return ([fits[0].id], "ours?") if len(fits) == 1 and fits[0].id else None

    methodical = {name for _, name in own}.union(OBJECT)
    several = {rel for (rel, _), places in placed.items() if len(places) > 1}  # where a class's name is not enough

    def settle(rel: str, use: generic.Use):
        if rel in broken or use.kind not in ("call", "send") or use.bound == "" and not use.text[0].isupper():
            return None  # the last: a local of no written type
        if (use.on or "(" in use.text) and (use.on is None or use.name not in methodical):
            return None  # a chain not read, or to no method of the host's
        if use.on:
            return chained(rel, _class(use.owner), use.line if rel in several else 0, use.on, use.name, use.arity,
                           use.labels, use.owner.name if use.on.text.startswith(("value", "field")) else "")
        return settled(rel, _class(use.owner), use.line if rel in several else 0, use.text, use.name, use.arity,
                       use.bound, use.kind == "call", use.labels, use.qualifier,
                       use.owner.name if use.text.startswith(("value", "field")) else "")

    @functools.cache
    def chained(rel: str, whole: str, line: int, on: generic.Value, method: str, arity: int | None,
                labels: tuple[str, ...] | None, accessor: str):
        return sent(rel, enclosing(rel, whole, line), accessor, on, method, arity, labels)

    @functools.cache
    def settled(rel: str, whole: str, line: int, text: str, method: str, arity: int | None,
                bound: str | generic.Value | None, bare: bool, labels: tuple[str, ...] | None, qualifier: str | None, accessor: str):
        """What settles a use, of what tells it from another only: a class repeats its own."""
        if bare or text.startswith(("base.", "this.")) and text[5:] == method[:generic.TEXT - 5]:
            return None if bare and method in inside_of[rel, whole] else called(
                rel, enclosing(rel, whole, line), "" if bare else text[:4], method, arity, labels)
        if qualifier:
            return None
        name = text.partition(".")[0]
        if (hosted(bound) if bound is not None else (first := name.rstrip("?!")) in held_names or first in named) \
                and method in methodical and len(text) < generic.TEXT and SENT.fullmatch(text) and (found := sent(
                    rel, enclosing(rel, whole, line), accessor, generic.Value(text.rpartition(".")[0], bound), method,
                    arity, labels)):
            return found
        if not (name.isidentifier() and name[0].isupper()) or text != f"{name}.{method}"[:generic.TEXT]:
            return None
        visible = seen(whole)
        if visible is None:
            return None
        views = [visible, *(seen(c) or () for c in (opened[rel] | everywhere) & classes)]
        if any(name in v for v in views):
            return None
        if name not in classes:
            return (), "external"
        # a host's `Enumerable` is not the library's of a file that opens `System.Linq` only
        if not any(any(whole in v for v in views) if "." in whole else reached(rel, homes[name])
                   for _, whole in paths[name]):
            return None
        if target := inherited(name, method):
            return [target], "ours?"
        around = enclosing(rel, whole, line)
        _, of = find(rel, around[0] if around else None, None, name, 0)
        if None in around or not of or len(of) > 1:
            return None
        return member(of.pop(), method, arity, labels, around) or None

    return settle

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
several `m` (copies of a class), the send is left to the name.

`base.M()`, `this.M()` and a bare `M()` (T-0205) go to the `M` C# reaches: the nearest host base's for `base.`, the
class's own first for the others, then, for a bare one, that of the classes around it, each with its bases. On the way, a
class is told from its namesakes (`Class`): a partial one is its parts, `C` and `C<T>` are two, a base is the class its
file sees first, of its type arguments' count. `object` is the last base: its `Equals(a, b)` is an overload farther up. An `M` of another count of arguments, a base's private one and an explicit `void I.M()` are passed
over. Sure (`ours`) when every base up to the last is one class of the host; by name (`ours?`) when `M` is found before
a base that may be a library's, which may have an overload. Left to the name: no `M` found before such a base, an `M`
that is a field, a property, an event, without a body or in a misread file, a farther base's overload of the same
count, a name that a local, a parameter or a local function of the class has, a call in an interface, a base in a file
of several namespaces, one that an `#if` chooses. An extension of the same count (`Go(this C, string)`) is not looked for.

shortcut: a class is known by its bare name, so the names of all its namesakes are seen, and a local is seen in its whole
class: a send is left to the name too often; to scope them if a host's sends stay `ambiguous`.
shortcut: a library's class opened by `using static` is taken to bring no property; to read it as an outside base if a
host's send is wrongly `external`.
shortcut: a `<Using Include>` opens its namespace to every file, not its project's only, one with an `Alias` is not
followed, a `namespace B {` inside `namespace A {` is read as `A` and `B`, both the file's, and a base named as a nested
class of the host is taken for it; to read each if a host's send goes to a namesake, or stays `ambiguous`.
shortcut: only a bare `X` is a class, not `N.X.m()` nor `pb::X.m()`; to read the path if a host's stay `ambiguous`.
shortcut: a name in lower case (`m()`) is not looked for in the bases, its delegates not captured; to read them if a
host's stay `ambiguous`.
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
CLASSES = ("class_declaration", "interface_declaration", "struct_declaration", "record_declaration")
VISIBLE = {"public", "protected", "internal"}  # to an heir; without one, a method is private
OBJECT = {"Equals": (1, 2), "ReferenceEquals": (2,), "GetHashCode": (0,), "GetType": (0,), "ToString": (0,),
          "MemberwiseClone": (0,)}  # `object`'s methods, every class's, and their arguments' counts
HELD = {"member", *generic.USES}
INTERFACE = re.compile(r"(?:.*\.)?I[A-Z]\w*")


class Class(NamedTuple):
    """A class of the host, told from its namesakes: a partial one is all its files, any other its declaration."""
    kind: str
    name: str  # `Outer.C`
    rank: int  # its type parameters' count: `C` and `C<T>` are two
    at: tuple  # its namespace, or its file and line


class Method(NamedTuple):
    id: str | None  # None without a body
    group: str | None  # its overloads' node
    arity: int | None
    words: frozenset[str]  # its modifiers, and `I.` when it is an interface's (`void I.M()`)


@functools.cache
def words_of(header: str) -> frozenset[str]:
    return frozenset(header.split())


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
    for tag in (t for suffix in (".csproj", ".props", ".targets") for p in project.files(suffix)
                for t in USING.findall(p.read_text("utf-8", "replace"))):
        given = dict(ATTRIBUTE.findall(tag))
        if "Alias" not in given:
            (everywhere if given.get("Static", "").lower() == "true" else shared).add(given.get("Include", ""))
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
    fields = defaultdict(set)  # by class: its fields, properties and events, a delegate maybe
    inside_of = defaultdict(set)  # by file and class's whole name: the names its methods declare
    lists = defaultdict(list)  # by class: the first base of each of its parts, (file, use)

    def at(rel: str, whole: str, line: int) -> Class | None:
        """The class of that name a line of a file is in."""
        if len(places := placed.get((rel, whole), ())) == 1:
            return places[0][1]
        return next((cls for start, cls in reversed(places) if start <= line), None)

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
                (everywhere if u.qualifier else opened[rel]).add(u.name)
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
            elif u.kind == "member":  # a property's is the class's, or its own
                held_by = u.owner.kind == "class" or u.owner.name.endswith(f".{u.name}")
                (fields[cls] if held_by else inside_of[rel, whole]).add(u.name)
            elif not u.text.startswith(CLASSES):
                body, words = held[u.owner] if u.owner.kind != "class" else None, words_of(u.text)
                if "method_declaration" in words:
                    own[cls, u.name].append(Method(body, body and groups.get(("method", u.owner.name)), u.arity, words))
                if body and "static" in words:
                    static.add(tuple(u.owner.name.rsplit(".", 2)[-2:]))
        for (cls, _), u in firsts.items():
            lists[cls].append((rel, u))
    unsure |= {c for of in named.values() for c in of if (c.name, c.rank) in split} if split else set()
    spaces = set().union(*homes.values())
    for rel, opens in inner.items():  # `using B;` in `namespace A.C` opens `A.C.B`, `A.B` or `B`
        around = [own.split(".")[:k] for own in within[rel] for k in range(own.count(".") + 1, 0, -1)]
        inner[rel] = {next((w for a in around if (w := ".".join([*a, n])) in spaces), n) for n in opens}

    def reached(rel: str, home: set[str]) -> bool:
        """Whether a file sees one of the namespaces of a class: its own or one it opens inside, then, unless a
        library's is opened inside too and may have the name, one around its own or one opened outside."""
        if not home.isdisjoint(inner[rel].union(within[rel])):
            return True
        return inner[rel] <= spaces and (
            any(f"{own}.".startswith(f"{n}." if n else "") for own in within[rel] for n in home)
            or not home.isdisjoint(shared | using[rel]))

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
    def parent(cls: Class) -> Class | None | bool:
        """The class of the host a class extends, None for none, False when it may be one outside the host, or one of
        several."""
        if cls in climbing or cls in varied:
            return False
        climbing.add(cls)
        found = {_base(cls, rel, u) for rel, u in lists[cls]} - {None} if cls.kind != "struct" else set()
        climbing.remove(cls)
        return None if not found else found.pop() if len(found) == 1 else False

    climbing = set()  # those whose base is looked for, a cycle's (misread code)

    def _base(cls: Class, rel: str, u: generic.Use) -> Class | None | bool:
        alias, path = PATH.search(u.text).groups()
        if path[0] == ".":  # `Outer<int>.C`, its start unread
            return False
        target = None if alias else aliases.get((rel, path)) or aliases.get(("", path))  # its types are not kept
        path = target or path
        of = {c for c in named[path.rsplit(".", 1)[-1]] if c != cls and (c not in local or rel in files_of[c])
              and (target or c.rank == (u.arity or 0))}
        if target or alias or "." in path:
            of = {c for c in of if any(f".{n}.{c.name}".endswith(f".{path}") for n in spaces_of[c])}
        else:  # as C# looks: in each class around, then its bases, in the namespace, then where the file opens
            closest, outer = set(), holder.get(cls)
            while outer and not closest:
                at_level, done = outer, set()
                while at_level and at_level not in done and not closest:
                    done.add(at_level)
                    closest = {c for c in of if holder.get(c) == at_level}
                    at_level = parent(at_level)
                outer = holder.get(outer)
            of = {c for c in of if "." not in c.name and reached(rel, spaces_of[c])}
            near = {c for c in of if not spaces_of[c].isdisjoint(within[rel])}
            if not closest and any(c.kind != "interface" for c in of) and (
                    len(within[rel]) > 1 or any(len(spaces_of[c]) > 1 and (len(of) > 1 or not all(
                        reached(rel, {n}) for n in spaces_of[c])) for c in of)):
                return False  # a file of several namespaces does not say which one a class is in
            of = closest or near or of
        if not of and INTERFACE.fullmatch(path) and path.rsplit(".", 1)[-1][2:3].islower():  # not `IOException`
            return None
        if of and all(c.kind == "interface" for c in of):
            return None
        return of.pop() if len(of) == 1 and alias in (None, "global::") else False

    @functools.cache
    def member(cls: Class, name: str, arity: int | None, around: tuple[Class, ...]):
        """What `name(..)` is, looked for in a class of the host then its bases, from a class in `around` (its own, then
        those that enclose it): `(target, verdict)`, None when none has the name, False when it cannot be told."""
        found, rivals, heard, done = None, 0, False, set()
        while cls:
            if cls in done or cls in unsure or cls.kind == "interface" or not files_of[cls].isdisjoint(broken):
                cls = False
                break
            done.add(cls)
            if not found and name in fields[cls]:
                return False
            if not found and cls.kind == "record" and name in OBJECT and (cls, name) not in own:
                return False  # the compiler writes a record's
            here = [m for m in own.get((cls, name), ()) if not any(w.endswith(".") for w in m.words)
                    and (cls in around or m.words & VISIBLE)]
            heard = heard or bool(here)
            fits = [m for m in here if arity is None or m.arity in (None, arity)]
            if found:  # an overload a base adds may be the one meant
                rivals += sum("override" not in m.words for m in fits)
            elif fits:
                alone = all(len(placed[rel, cls.name]) == 1 for rel in files_of[cls])
                targets = {m.group if alone else m.id for m in fits if m.id or "partial" not in m.words}
                if len(targets) != 1 or None in targets:
                    return False
                found, rivals = targets.pop(), -sum(bool(m.words & {"override", "new"}) for m in fits)
            cls = parent(cls)
        counts = [n for n in OBJECT.get(name, ()) if arity in (None, n)]  # `object` is every class's last base
        if not found:
            return False if heard or counts or cls is False else None
        rivals += len(counts)
        return False if rivals > 0 else ([found], "ours?" if cls is False else "ours")

    def called(rel: str, use: generic.Use):
        """`base.M()`, `this.M()` and a bare `M()` (T-0205)."""
        whole, around = _class(use.owner), []
        if not "A" <= use.name[0] <= "Z" or use.kind == "call" and use.name in inside_of[rel, whole]:
            return None
        while whole:
            around.append(at(rel, whole, use.line))
            whole = whole.rpartition(".")[0]
        if None in around:
            return None
        if use.kind == "send":
            start = parent(around[0]) if use.text.startswith("base.") else around[0]
            return start and member(start, use.name, use.arity, tuple(around)) or None
        for k in range(len(around)):
            if (found := member(around[k], use.name, use.arity, tuple(around))) is not None:
                return found or None
        return None

    def settle(rel: str, use: generic.Use):
        if rel not in broken and (use.kind == "call" or use.kind == "send" and use.text.startswith(("base.", "this."))
                                  and use.text[5:] == use.name[:generic.TEXT - 5]):
            return called(rel, use)
        name = use.text.partition(".")[0]
        if use.kind != "send" or use.qualifier or not (name.isidentifier() and name[0].isupper()) \
                or use.text != f"{name}.{use.name}"[:generic.TEXT] or rel in broken:
            return None
        visible = seen(_class(use.owner))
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
        target = inherited(name, use.name)
        return ([target], "ours?") if target else None

    return settle

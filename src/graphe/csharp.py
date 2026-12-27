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

shortcut: a class is known by its bare name, so the names of all its namesakes are seen, and a local is seen in its whole
class: a send is left to the name too often; to scope them if a host's sends stay `ambiguous`.
shortcut: a library's class opened by `using static` is taken to bring no property; to read it as an outside base if a
host's send is wrongly `external`.
shortcut: a `<Using Include>` opens its namespace to every file, not its project's only, one with an `Alias` is not
followed, a `namespace B {` inside `namespace A {` is read as `A` and `B`, both the file's, and a base named as a nested
class of the host is taken for it; to read each if a host's send goes to a namesake, or stays `ambiguous`.
shortcut: only a bare `X` is a class, not `N.X.m()` nor `pb::X.m()`; to read the path if a host's stay `ambiguous`.
shortcut: a class lost by the grammar is unknown to the other files too, a send on it there `external`; to read its name
from the text if a host's `callers` miss one.
"""
from __future__ import annotations

import functools
import re
from collections import defaultdict

from graphe import generic

USING = re.compile(r"<Using\s([^>]*)>")  # a project's own `global using`
ATTRIBUTE = re.compile(r"""(\w+)\s*=\s*["']([^"']*)""")
PATH = re.compile(r"(\w+::)?([\w.]+)$")  # a base's, at the end of its text: `pb::N.C`
INTERFACE = re.compile(r"(?:.*\.)?I[A-Z]\w*")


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
        if any(u.kind in ("member", *generic.USES) and not _class(u.owner) for u in uses):
            broken.add(rel)
        for u in uses:
            if u.kind == "member":
                names[_class(u.owner).rsplit(".", 1)[-1]].add(u.name)
            elif u.kind == "using":
                (shared if u.qualifier else inner[rel] if inside else using[rel]).add(u.text.removeprefix("global::"))
            elif u.kind == "static" and u.owner:
                static.add(tuple(u.owner.name.rsplit(".", 2)[-2:]))
            elif u.kind == "static":
                (everywhere if u.qualifier else opened[rel]).add(u.name)
            elif u.heir:
                heirs.append((rel, u))
            inside = inside or u.kind == "package"
    spaces = set().union(*homes.values())
    for rel, opens in inner.items():  # `using B;` in `namespace A.C` opens `A.C.B`, `A.B` or `B`
        around = [own.split(".")[:k] for own in within[rel] for k in range(own.count(".") + 1, 0, -1)]
        inner[rel] = {next((w for a in around if (w := ".".join([*a, n])) in spaces), n) for n in opens}

    def reached(rel: str, cls: str) -> bool:
        """Whether a file sees the namespace of a class: its own or one it opens inside, then, unless a library's is
        opened inside too and may have the name, one around its own or one opened outside."""
        if not homes[cls].isdisjoint(inner[rel].union(within[rel])):
            return True
        return inner[rel] <= spaces and (
            any(f"{own}.".startswith(f"{n}." if n else "") for own in within[rel] for n in homes[cls])
            or not homes[cls].isdisjoint(shared | using[rel]))

    for rel, u in heirs:  # a base its file does not see as the host's class is one outside the host, `.Page`
        alias, path = PATH.search(u.text).groups()
        if path.rsplit(".", 1)[-1] != u.name:  # by a `using X = N.C;`, a host's (T-0197)
            known = True
        elif alias or "." in path:
            known = any(f".{n}.{whole}".endswith(f".{path}") for n in homes[u.name] for _, whole in paths[u.name])
        else:
            known = any("." in whole for _, whole in paths[u.name]) or reached(rel, u.name)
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

    def settle(rel: str, use: generic.Use):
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
        if not any(any(whole in v for v in views) if "." in whole else reached(rel, name) for _, whole in paths[name]):
            return None
        target = inherited(name, use.name)
        return ([target], "ours?") if target else None

    return settle

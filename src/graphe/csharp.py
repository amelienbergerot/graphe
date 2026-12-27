"""The C# reader (T-0198): the generic reader's nodes and links (`generic.CSHARP`), and, before the name decides, a send
on a library's class settled: `X.m()`, `X` a capitalised name, is `external` when `X` is no class of the host and no name
the send can see. C#'s properties are capitalised as its classes are, so `X` is looked for among the fields, properties,
events, parameters, locals and type parameters of the send's class, of its outer classes, of their host bases, and of
the host classes the file opens by `using static`. A class whose base is not the host's may inherit any name: its sends
are left to the name, as before; a library's interface (`IDisposable`, by its name) brings none. So are those of a file with code out of any class: the
grammar loses a class it misreads, or ends it early, and its names are out of place (top-level statements are such too).

shortcut: a class is known by its bare name, so the names of all its namesakes are seen, and a local is seen in its whole
class: a send is left to the name too often, never too seldom; to scope them if a host's sends stay `ambiguous`.
shortcut: a library's class opened by `using static` is taken to bring no property; to read it as an outside base if a
host's send is wrongly `external`.
shortcut: a class lost by the grammar is unknown to the other files too, a send on it there `external`; to read its name
from the text if a host's `callers` miss one.
"""
from __future__ import annotations

import functools
import re
from collections import defaultdict

from graphe import generic

INTERFACE = re.compile(r"(?:.*\.)?I[A-Z]\w*")


def _class(owner: generic.Definition | None) -> str:
    """The class a use is in, "" out of any: in a file's body, in a function (a method whose class is lost)."""
    return "" if owner is None else owner.name if owner.kind == "class" else owner.name.rpartition(".")[0]


def resolve(project, files: list):
    """What settles a use, for `generic.contribute`."""
    classes, broken = set(), set()
    opened = defaultdict(set)  # by file: the classes it opens
    names, bases = defaultdict(set), defaultdict(set)  # by a class's bare name
    for rel, _, held, uses in files:
        classes.update(d.name.rsplit(".", 1)[-1] for d in held if d.kind == "class")
        if any(u.kind in ("member", *generic.USES) and not _class(u.owner) for u in uses):
            broken.add(rel)
        for u in uses:
            if u.kind == "member":
                names[_class(u.owner).rsplit(".", 1)[-1]].add(u.name)
            elif u.kind == "static":
                opened[rel].add(u.name)
            elif u.heir:
                bases[u.heir.rsplit(".", 1)[-1]].add(u.name)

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

    def settle(rel: str, use: generic.Use):
        name = use.text.partition(".")[0]
        if use.kind != "send" or use.qualifier or not (name.isidentifier() and name[0].isupper()) or name in classes \
                or use.text != f"{name}.{use.name}"[:generic.TEXT] or rel in broken:
            return None
        visible = seen(_class(use.owner))
        if visible is None or name in visible or any(name in (seen(c) or ()) for c in opened[rel] & classes):
            return None
        return (), "external"

    return settle

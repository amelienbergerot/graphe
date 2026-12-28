"""A Rust `macro_rules!` expanded as text (T-0209), for the items it writes at a module's place: a call's arguments are
matched against each rule in turn, and the first that fits is written out. No hygiene. `expand` is None whenever Rust may
choose otherwise, and on a malformed text: the caller then takes the macro for unknown, which costs a link and never
makes one.
shortcut: of the fragments, `ident`, `tt`, and a `ty` or a `path` of the plain forms (`_type`) are read; `expr`, `meta`,
`vis`, `literal` and a doc comment, given or in a rule's left side, are not: to read them if a host's `Deref`s need it.

A token is its text, a newline before it when a space or a comment was there; a `( .. )`, `[ .. ]` or `{ .. }` is a
tuple (its opening token, the tokens held, its closing token). So each name written has a line of its own."""
from __future__ import annotations

import functools
import re

TOKEN = re.compile(r"""(\s*)(?:(//[^\n]*|/\*.*?\*/)
    |([bc]?r(\#*)".*?"\4|[bc]?"(?:\\.|[^"\\])*"|b?'(?:\\.[^'\n]*|[^\\'\n])'|'\w+|\d\w*(?:\.\d\w*)?|(?:r\#)?\w+
    |::|->|=>|\.\.[.=]?|[=!]=|[^\w\s]))""", re.S | re.X)
DOC = re.compile(r"//[/!]|/\*[*!]")  # a doc comment, which a macro is given as `#[doc = ".."]`
SIGN = re.compile(r"[^\w\s'\"()\[\]{}]+")
KEYWORDS = frozenset(
    "_ as async await box break const continue do dyn else enum extern false fn for if impl in let loop macro match mod "
    "move mut pub ref return static struct trait true try type union unsafe use where while yield".split())


class Unread(Exception):
    """What this module does not read, or not surely."""


@functools.lru_cache(maxsize=4096)
def trees(text: str) -> list:
    """The tokens of a text, nested by its brackets."""
    held, opened, gap = [[]], [], False
    for m in TOKEN.finditer(text):
        gap = gap or bool(m[1]) or m[2] is not None
        if m[2] is not None:
            if "/*" in m[2][2:]:  # one in another
                raise Unread
            continue
        token, gap = "\n" + m[3] if gap else m[3], False
        if m[3] in ("(", "[", "{"):
            held.append([])
            opened.append(token)
        elif m[3] in (")", "]", "}"):
            if not opened:
                raise Unread
            inner = held.pop()
            held[-1].append((opened.pop(), inner, token))
        else:
            held[-1].append(token)
    if opened:
        raise Unread
    return held[0]


def _sign(tokens: list, i: int) -> str:
    """The token at `i` without its space, a bracket's opening one; "" past the end."""
    return "" if i >= len(tokens) else (tokens[i] if isinstance(tokens[i], str) else tokens[i][0]).lstrip()


def _names(tokens: list) -> set[str]:
    """The `$name`s of a rule's part."""
    return {_sign(tokens, i + 1) for i in range(len(tokens)) if _sign(tokens, i) == "$" and isinstance(
        tokens[i + 1], str)}.union(*(_names(t[1]) for t in tokens if isinstance(t, tuple)))


def _repeated(tokens: list, i: int) -> tuple[list, str, int]:
    """After a `$( .. )`: its separator, its `*`, `+` or `?`, and where the rest starts."""
    end = i if _sign(tokens, i) in ("*", "+", "?") else i + 1
    if _sign(tokens, end) not in ("*", "+", "?"):
        raise Unread
    return tokens[i:end], _sign(tokens, end), end + 1


def _word(sign: str) -> bool:
    return sign not in KEYWORDS and re.fullmatch(r"(?:r#)?[^\W\d]\w*", sign) is not None


def _type(tokens: list, i: int) -> int:
    """Where a type ends: `&'a mut`, then a `( .. )`, a `[ .. ]` or a path with its `<..>`."""
    while _sign(tokens, i) == "&":
        i += 1
        i += re.fullmatch(r"'\w+", _sign(tokens, i)) is not None
        i += _sign(tokens, i) == "mut"
    if _sign(tokens, i) in ("(", "["):
        return i + 1
    while True:
        if not _word(_sign(tokens, i)):
            raise Unread
        depth = _sign(tokens, i + 1) == "<"
        i += 1
        while depth:
            i += 1
            if _sign(tokens, i) in ("", "->"):
                raise Unread
            depth += (_sign(tokens, i) == "<") - (_sign(tokens, i) == ">")
            i += not depth
        if _sign(tokens, i) != "::":
            return i
        i += 1


def _fragment(kind: str, tokens: list, i: int) -> int | None:
    """Where a `$x:kind` that starts at `i` ends, None if none does; `Unread` where Rust may say otherwise."""
    first = _sign(tokens, i)
    if not first and kind != "vis":  # a `vis` may be nothing
        return None
    if kind == "ident":
        return i + 1 if first != "_" and re.fullmatch(r"(?:r#)?[^\W\d]\w*", first) else None
    # not a sign that may be one with the next: `<<`
    if kind == "tt" and not (SIGN.fullmatch(first) and i + 1 < len(tokens) and SIGN.fullmatch(str(tokens[i + 1]))):
        return i + 1
    if (kind == "ty" or kind == "path" and _word(first)) and _sign(tokens, end := _type(tokens, i)) in (
            "", ",", ";", ":", "=", "=>", ">", "|", "{", "where"):
        return end
    raise Unread


def _match(rule: list, tokens: list, at: int = 0) -> tuple[int, dict] | None:
    """How far a rule's left side fits the tokens from `at`, and its names: a tuple of tokens, or a list, a
    repetition's, of what each turn gives."""
    bound, i = {}, 0
    while i < len(rule):
        held = rule[i + 1] if i + 1 < len(rule) else None
        if _sign(rule, i) == "$" and _sign(rule, i + 1) == "(":
            between, times, i = _repeated(rule, i + 2)
            rows = []
            while not (rows and times == "?"):
                start = at
                if rows and between:
                    if _sign(tokens, at) != _sign(between, 0):
                        break
                    start = at + 1
                found = _match(held[1], tokens, start)
                if found is None or found[0] == start:
                    break
                at = found[0]
                rows.append(found[1])
            if times == "+" and not rows:
                return None
            bound |= {n: [r[n] for r in rows] for n in _names(held[1])}
        elif _sign(rule, i) == "$":
            end = _fragment(_sign(rule, i + 3), tokens, at)
            if end is None:
                return None
            bound[_sign(rule, i + 1)] = tuple(tokens[at:end])
            at, i = end, i + 4
        else:
            if _sign(rule, i) != _sign(tokens, at):
                return None
            if isinstance(rule[i], tuple):
                found = _match(rule[i][1], tokens[at][1])
                if found is None or found[0] != len(tokens[at][1]):
                    return None
                bound |= found[1]
            at, i = at + 1, i + 1
    return at, bound


def _flat(tokens) -> list[str]:
    return [s for t in tokens for s in ([t] if isinstance(t, str) else [t[0], *_flat(t[1]), t[2]])]


def _write(rule: list, bound: dict) -> list[str]:
    """A rule's right side with its names' values."""
    out, i = [], 0
    while i < len(rule):
        token, held = rule[i], rule[i + 1] if i + 1 < len(rule) else None
        if _sign(rule, i) == "$" and _sign(rule, i + 1) == "(":
            between, _, i = _repeated(rule, i + 2)
            repeated = [n for n in _names(held[1]) if isinstance(bound.get(n), list)]
            if len(turns := {len(bound[n]) for n in repeated}) != 1:
                raise Unread
            for k in range(turns.pop()):
                out += [*(between if k else ()), "\n", *_write(held[1], bound | {n: bound[n][k] for n in repeated})]
            continue
        if _sign(rule, i) == "$":
            value = bound.get(_sign(rule, i + 1))
            if not isinstance(value, tuple):  # a repetition's outside one, or a name no rule binds
                raise Unread
            out += ["\n", *_flat(value)]
            i += 2
            continue
        out += [token] if isinstance(token, str) else [token[0], *_write(token[1], bound), token[2]]
        i += 1
    return out


def expand(rules: list[tuple[str, str]], arguments: str) -> str | None:
    """What a macro of these rules (each its two sides as written, brackets included) writes for these arguments
    (brackets included too), `$crate` as `crate`; None if unread."""
    try:
        given = trees(arguments)[0][1]
        for left, right in rules:
            if DOC.search(arguments) or DOC.search(left):
                break
            found = _match(trees(left)[0][1], given)
            if found is not None and found[0] == len(given):
                return "".join(_write(trees(right)[0][1], found[1] | {"crate": ("crate",)}))
    except (Unread, LookupError, RecursionError):  # LookupError: a rule malformed, a lone `$`
        pass
    return None

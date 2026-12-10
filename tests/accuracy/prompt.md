You label call sites for a benchmark of a code graph (T-0160). The repository in the current folder is checked out at a pinned commit. For each call site listed at the end, find the definition the call really reaches when the program runs, by reading the code with Read, Grep and Glob. Never open the folder `graphe/` at the root: it holds the graph being measured.

## The target

Name it in one of three ways:

- **`path:line`**: a definition in this repository. `path` runs from the root with `/`. `line` is the line holding the definition's name: Python's `def` or `class` line (not its decorators), Go's `func` line, Java's method line (not its annotations).
- **`outside`**: the call reaches a definition outside this repository. That covers the language's builtins (`len`, `print`, `make`, `append`), Go's conversions (`string(b)`, `[]byte(s)`), the standard library, and a third-party package. A method of a library type counts too (`err.Error()` on Go's `error`, `list.add()` on a `java.util.List`), unless this repository's own class overrides it and the receiver is that class.
- **`dynamic`**: the callee is a value, not the name of a definition. That is a callable held in a variable, a parameter, a field, a dict or a list; a lambda or a closure literal (`f := func() {...}; f()`); `getattr`; reflection. It stays `dynamic` even when you can tell which function the value holds.

Which definition counts:

- **A method call `x.m()`**: the `m` that the receiver's static type finds. That is the type `x` is declared, annotated, constructed or returned as. Take `m` on that class, or on the first base class up its chain that defines it. When the static type is an interface or an abstract class, name the interface's or abstract method's declaration, not one implementation. When the receiver's static type cannot be known from the code (an unannotated Python parameter), name the definition the code's evident use reaches: what the callers pass, or the one class of this repository with that method that fits. Say so in the reason.
- **`super().m()`, `super.m()`**: the `m` of the next class up the chain that defines it.
- **A class called (Python's `Foo()`)**: the class's own `class Foo` line, not its `__init__`.
- **Two copies of a source tree** (guava's `android/` beside its root, a vendored copy): the definition in the same tree as the call site.
- **A definition reached only through a framework's mechanism** (a metaclass, a manager built from a queryset, a decorator that replaces the function, a registry, generated code): the repository's definition that runs, with `needed` set to `framework`.

## What it took: `needed`

- `name`: the name alone, its scope or the file's imports (`f()`, `pkg.F()`, `module.f()`, `Class.static_method()`, `this.m()` on the site's own class).
- `type`: the receiver's type (`x.m()`, once you established what `x` is).
- `inheritance`: a method found up a class's bases, or through `super`.
- `framework`: a framework's mechanism, as above.
- `other`: anything else. Say what in the reason.

For `outside` and `dynamic`, `needed` says what told you so.

## Your answer

Work through the sites. End your reply with one fenced `json` block holding an array, one object per site, in the order given:

```json
[{"site": "<the site's id>", "target": "path:line | outside | dynamic", "reason": "one line: why", "needed": "name | type | inheritance | framework | other"}]
```

## The sites

Each is `id` (file:line:column of the callee's name), its callee, and its line's text.

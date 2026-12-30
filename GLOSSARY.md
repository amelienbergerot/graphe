# Graphe

A tool that reads a repository's code and draws a graph from it (what calls what, what cites what), queried first by an agent that navigates that code.

## Language

**Host project**:
A repository that the graph reads and where its results are stored.
_Avoid_: target project, client, consumer

**Sample host**:
A public host project, pinned at a commit, against which a reader's change is measured before it lands.
_Avoid_: test repo, benchmark, fixture

**Labelled site**:
A call expression drawn at random from a sample host at its pinned commit, without graphe's readers, with the definition it really reaches: its file and line, `outside` or `dynamic`, named by an agent that has no access to graphe (T-0160). The accuracy benchmark scores the graph's `calls` against labelled sites (`tests/accuracy/<host>.jsonl`).
_Avoid_: ground-truth link, test case, gold edge

**Core**:
What the tool does for any host project, without knowing anything about it.
_Avoid_: kernel, engine

**Reader**:
What reads the files of one language and draws nodes and links from them.
_Avoid_: parser, extractor, analyzer

**Generic reader**:
A reader that serves many languages the same way: their definitions, and their calls linked by the name alone, or by the class the call names (`T::f()`, `C.f()`), or to the declaration all their candidates override; a bare call prefers its caller's class, then what it can reach in its caller's file.
_Avoid_: fallback reader, basic reader

**Declaration**:
A method without a body that other methods implement: Java's or Kotlin's abstract or an interface's method, a Swift protocol's requirement (T-0081, T-0141). A node of kind `abstract`; each implementation `overrides` it.
_Avoid_: signature, prototype

**Override**:
A method that takes the place of a declaration, or in Python of a concrete method of its class's bases (T-0191): it `overrides` it. A call sent to the base may run it, when the receiver's class is its own or one of that class's bases: `callers` lists that call, marked `?`.
_Avoid_: redefinition, polymorphic call

**Overload**:
One declaration of a function, method or declaration that its file declares several times (Java's `o(int)` and `o(String)`, Rust's `fmt` of two `impl`s): a node of kind `overload`, which the node of their name, their *group*, contains (T-0157). A call goes to the one of its arguments' count, else to the group.
_Avoid_: variant, signature

**Dedicated reader**:
A reader written for one language, which follows its imports and its receivers to link a call to its definition with certainty.
_Avoid_: full reader, native reader

**Common name**:
A method name so frequent outside the host (`Join`, `get`, `push`) that the generic reader never links a call on a receiver to it by name; such a call counts as not attributed.
_Avoid_: stop word, blacklist

**Unattributed call**:
A call whose definition the graph cannot name, for a cause it states: several definitions bear the name, the name is a common name, the receiver's type is unknown, or the definition is outside the host project.
_Avoid_: unresolved call, missing call, unknown call

**Generated file**:
A file of the host project that a tool produced rather than a person wrote, as git's attributes or the file's own header say.
_Avoid_: vendored file, build output

**Local extension**:
An enrichment specific to one host project, stored in that host's repository and declared by its configuration.
_Avoid_: plugin, add-on

**Contribution**:
What a reader or a local extension returns to the graph: nodes, links and, where relevant, coverage sites.
_Avoid_: result, output, extraction

**Takeover**:
What an extension that contributes with the readers returns so that one of its nodes takes the links of certain lines from a reader's node, as a command takes those of its branch from the function that dispatches.
_Avoid_: move, reassignment

**Document**:
A Markdown file of the host project, which cites nodes and other documents.
_Avoid_: ticket for any document (a ticket is a document that has an identifier), document for an issue

**Ticket**:
What an identifier designates: a document whose file name starts with it, or an issue whose title starts with it.
_Avoid_: issue for a ticket from a file

**Issue**:
A ticket held by the host's GitHub repository rather than in a file, its text being its body and its comments. A host takes its tickets from its issues only when `graphe.toml` says so.
_Avoid_: pull request (not read), document

**Identifier**:
What designates a ticket in a text (`T-0012`): what a document's file name, or an issue's title, starts with. Its pattern is set in `graphe.toml`.
_Avoid_: number (an issue's number is GitHub's, not its identifier), key

**Citation**:
The link from a document or an issue to a node it names, or to a ticket it designates by its identifier.

**Area**:
A folder of the host, or a file once its folder is opened, at the cut the overview chooses: from the root, a folder holding more than an eighth of the code and more than one child is opened (T-0164, T-0171). The unit of `graphe explain .`, not the community, which lays out the page.
_Avoid_: module (Python's file, Go's repository), package, component, community

**Area dependency**:
Area A depends on area B when at least one link, containment aside, goes from a node of A to a node of B; the tests and what is not code are in no area. Between two versions of the host, both cut into the same areas, it appears when it goes from no link to at least one, and disappears the other way; a change in the number of its links is neither.
_Avoid_: coupling, history (two versions are compared, not a series), import (one kind of link among others)

**Keyed link**:
A link from the place that names a **key** (a string shared by both ends: a route, a command, an action) to the code that answers that key, where no name in the code joins them.
_Avoid_: framework link, magic link, convention link

**Task**:
A host's merged fix, replayed from its parent commit to measure whether an agent gains from the graph: the issue's text is the prompt, the fix's tests stay hidden until the agent's patch is scored, and it is kept only if one of those tests goes from fail to pass (T-0156).
_Avoid_: ticket (a task's issue is the host's), instance, problem

**Arm**:
One setup of the agent that runs every task, identical to the others but for one thing: "without graphe", the reference, and "with graphe", the plugin and a graph built beforehand (T-0156). An arm is judged by its cost per task against the reference, its resolve rate as a guard.
_Avoid_: variant, condition, treatment

"""Highlighting from the syntax table alone (ENGINE 5.4, 5.9).

A decoration provider: asked about a line, it answers with faces for the
strings and comments the scanner finds there, and for the keywords the mode
lists.  Results are cached per line and reused for as long as the line's
text and the scanner's state at its start are the same.
"""

from __future__ import annotations

import contextlib
import functools
import re
from collections.abc import Iterable
from typing import TYPE_CHECKING, Any

from rig.syntax import tree as tree_module
from rig.syntax.scan import State

if TYPE_CHECKING:
    from rig.text.buffer import Buffer

Decoration = tuple[int, int, str, int]
_SCANNED, _RULE = b"\x02", b"\x01"  # whose a character of a line is, once it has a face
PRIORITY = -10  # below spans, so a search match or a selection shows over it
CACHE_LINES = 4096
TREE_PRIORITY = -1000
# The captures of a highlights query that are shown, each with the face of
# the same name.  A capture with dots in it (`function.method`) is shown in
# the face of its longest prefix that is here (doc/THEMES.md T10), so a query
# may say more than there are faces for.
TREE_FACES = frozenset(
    {
        "comment",
        "comment.doc",
        "string",
        "string.escape",
        "string.regexp",
        "number",
        "constant",
        "keyword",
        "function",
        "type",
        "decorator",
        "variable",
        "builtin",
        "preprocessor",
        "operator",
        "punctuation",
        "property",
        "attribute",
        "tag",
        "heading",
        "bold",
        "italic",
    }
)


def tree_face(capture: str) -> str | None:
    """The face a capture of a highlights query is shown in, if it is shown."""
    name = capture
    while name not in TREE_FACES:
        name, dot, _ = name.rpartition(".")
        if not dot:
            return None
    return name


# Captures that are shown in a face of another name.  `@embedded` is code
# inside something else (what is computed in a template string): it is put
# back in the default face, over the string's, and what is in it is
# highlighted by the patterns that follow.
TREE_ALIASES: dict[str, str] = {"embedded": "default"}
# Each level of embedding is this far above the one it is in, which is more
# than a query has patterns; and there are no more levels than keep every
# capture under the table's own priority and a span's.
TREE_LEVEL_STEP = 200
TREE_LEVELS = 4


class ScannerHighlighter:
    """Faces for one buffer's lines, from its mode's table and word lists."""

    def __init__(self, buffer: Buffer) -> None:
        self.buffer = buffer
        # line text -> {state at its start: decorations relative to the line}
        self._cache: dict[tuple[str, State], list[tuple[int, int, str]]] = {}
        self.computed = 0  # lines worked out rather than found in the cache
        self.from_tree = 0  # lines answered from a parse tree

    def __call__(self, buffer: Buffer, start: int, end: int) -> Iterable[Decoration]:
        """The provider interface: decorations for the line that is [START, END)."""
        found = from_tree(buffer, start, end)
        if found is not None:
            # A parse tree knows more than the table does.
            self.from_tree += 1
            return found
        line = buffer.line_of(start)
        text = buffer.store.slice(start, end)
        scanner = buffer.syntax.scanner
        key = (text, scanner.state_at(line))
        found = self._cache.get(key)
        if found is None:
            found = self._decorate(text, key[1], line)
            if len(self._cache) >= CACHE_LINES:
                self._cache.clear()
            self._cache[key] = found
            self.computed += 1
        return [(start + a, start + b, face, PRIORITY) for a, b, face in found]

    def _decorate(self, text: str, state: State, line: int) -> list[tuple[int, int, str]]:
        buffer = self.buffer
        mode: Any = buffer.mode
        scan = buffer.syntax.scanner.line(line)  # the scanner has it already, or keeps it
        # (An empty line inside a comment is a segment of nothing: it needs no face.)
        found: list[tuple[int, int, str]] = [(a, b, k) for a, b, k in scan.segments if b > a]
        if mode is None:
            return found
        kind: type[Any] = mode.__class__
        # A string that is something else by where it is.
        for pattern, face in _rules(kind, "string_rules"):
            for match in pattern.finditer(text):
                for index, (a, b, was) in enumerate(found):
                    if was == "string" and (a, b) == match.span() and isinstance(face, str):
                        found[index] = (a, b, face)
        # What has a face already, and is not to be given another: a mark for
        # each character of the line, so that asking costs the length of what
        # is asked about and not the number of things found so far (a row of
        # a thousand numbers is a thousand questions).
        # The mark says whose it is: the scanner's (a string, a comment) or a rule's.
        used = bytearray(len(text))

        def take(a: int, b: int, whose: bytes = _RULE) -> None:
            used[a:b] = whose * (b - a)

        def free(a: int, b: int) -> bool:
            return a < b and not any(used[a:b])

        for a, b, _ in scan.segments:
            take(a, b, _SCANNED)

        for pattern, faces in _rules(kind, "rules"):
            for match in pattern.finditer(text):
                if isinstance(faces, str):
                    spans = [(*match.span(), faces)]
                else:
                    spans = [(*match.span(group), face) for group, face in faces.items()]
                # All of what it matched, or none: half a rule is not the rule.
                if all(free(a, b) for a, b, _ in spans if a >= 0):
                    for a, b, face in spans:
                        if 0 <= a < b:
                            found.append((a, b, face))
                            take(a, b)
        keywords: frozenset[str] = mode.keywords
        constants: frozenset[str] = mode.constants
        types: frozenset[str] = mode.types
        builtins: frozenset[str] = mode.builtins
        definers: dict[str, str] = mode.definers
        fold: bool = mode.ignore_case
        decorator: str = mode.decorator
        expect: str | None = None  # the face for the next name, after `def` or `class`
        table = buffer.syntax.table
        names = _words(table.word_chars, table.symbol_chars, table.symbol_start, decorator)
        for match in names.finditer(text):
            a, b = match.span()
            if not free(a, b):
                # The name a keyword introduced, if a rule has given it a face
                # already: it is not still to come.  A word of a comment or a
                # string between the two (`let (* note *) f`) is not the name.
                if used[a] == _RULE[0]:
                    expect = None
                continue
            word = match.group()
            if decorator and word == decorator:
                if not text[:a].strip():  # a decorator: the whole dotted name
                    end = a + 1
                    while end < len(text) and (text[end].isalnum() or text[end] in "._"):
                        end += 1
                    found.append((a, end, "decorator"))
                    take(a, end)
                continue
            if word[0].isdigit() or (len(word) > 1 and word[0] in "+-" and word[1].isdigit()):
                if mode.numbers:
                    found.append((a, b, "number"))
                continue
            key = word.lower() if fold else word
            if expect is not None and key not in keywords:
                found.append((a, b, expect))
                expect = None
                continue
            if key in keywords:
                found.append((a, b, "keyword"))
                # A keyword between one that introduces a name and the name
                # (`let rec f`, `let mutable x`) leaves the name still to come.
                expect = definers.get(key, expect)
            elif key in constants:
                found.append((a, b, "constant"))
            elif key in types:
                found.append((a, b, "type"))
            elif key in builtins:
                found.append((a, b, "function"))
            elif mode.calls and text.startswith("(", b):
                found.append((a, b, "function"))
            elif mode.capital_constants and len(word) > 1 and word.isupper():
                found.append((a, b, "constant"))
            elif mode.capital_types and word[0].isupper() and not word.isupper():
                found.append((a, b, "type"))
        found.sort()
        return found


def from_tree(buffer: Buffer, start: int, end: int) -> list[Decoration] | None:
    """The decorations that BUFFER's parse tree gives [START, END), or None
    if it has no tree, or none whose grammar has a highlights query.  A later
    pattern of the query wins where two apply."""
    tree = buffer.syntax.tree
    if (
        tree is None
        or tree_module.query(tree.grammar, "highlights") is None
        or tree.ensure() is None
    ):
        return None
    return _from_tree(tree.captures("highlights", start, end), start, end)


def _from_tree(captures: list[tuple[int, int, str, int]], start: int, end: int) -> list[Decoration]:
    """Decorations for the captures of a highlights query within [START, END).

    A later pattern of the query wins where two apply.  Code inside
    something else (`@embedded`: what is computed in a template string) is a
    level of its own: it is put back in the default face over whatever it is
    inside, and what is in it wins over that in its turn, whichever pattern
    captured it.  So a string in a template's `${...}` is a string again.
    """
    inside = [(a, b) for a, b, name, _ in captures if name in TREE_ALIASES]
    found: list[Decoration] = []
    for a, b, name, pattern in captures:
        embedded = name in TREE_ALIASES
        face = TREE_ALIASES.get(name) or tree_face(name)
        if face is None:
            continue
        # How many embeddings it is in; an embedding counts itself, and sits
        # just under what is in it.
        level = sum(1 for s, e in inside if s <= a and b <= e and ((s, e) != (a, b) or embedded))
        level = min(level, TREE_LEVELS)
        # (The patterns of a language inside another are numbered after its own.)
        within = 0 if embedded else 1 + min(pattern, TREE_LEVEL_STEP - 2)
        priority = TREE_PRIORITY + level * TREE_LEVEL_STEP + within
        found.append((max(a, start), min(b, end), face, priority))
    return found


@functools.cache
def _words(
    word_chars: str, symbol_chars: str, symbol_start: bool, decorator: str
) -> re.Pattern[str]:
    """Matches each name and number of a line, and a decorator's mark.  A
    name is of letters, digits and the table's word characters (the "$" of
    a PHP variable, so that `$class` is not the keyword `class`), and after
    its first character may have the table's symbol characters too (the "-"
    of a CSS property).  Where the table says a name may begin with a symbol
    character it may, and may be nothing else: a Lisp's `+` and `*global*`."""
    word = re.escape(word_chars.replace("_", ""))
    more = re.escape(symbol_chars)
    first = rf"(?:[^\W\d]|[{word}])" if word else r"[^\W\d]"
    mark = f"|{re.escape(decorator)}" if decorator else ""
    if symbol_start and more:
        # A number first, with its sign, where a sign could be a name's start.
        return re.compile(rf"[-+]?\d[\w.]*|(?:[\w{word}{more}])+{mark}")
    # A number is tried first: "1e3" is a number though "e3" could be a name.
    return re.compile(rf"\d[\w.]*|{first}[\w{word}{more}]*{mark}")


@functools.cache
def _rules(mode: type[Any], which: str) -> list[tuple[re.Pattern[str], str | dict[int, str]]]:
    """A mode's rules of one kind (`rules`, `string_rules`), compiled once.
    One that is not a regular expression is left out: a mode with a mistake
    in it still shows the rest."""
    compiled: list[tuple[re.Pattern[str], str | dict[int, str]]] = []
    for source, faces in getattr(mode, which, ()):
        with contextlib.suppress(re.error):
            compiled.append((re.compile(source), faces))
    return compiled


# How many texts `highlight_text` remembers the faces of.
TEXT_CACHE = 256


@functools.lru_cache(maxsize=TEXT_CACHE)
def highlight_text(text: str, mode: type[Any]) -> tuple[tuple[int, int, str], ...]:
    """The faces that a buffer of TEXT in MODE shows, as (start, end, face)
    in order and apart: from a parse tree where there is one, and from the
    mode's table otherwise.  Where two faces would overlap, the one of the
    higher priority is shown, and of two with the same priority, the later.
    For text that is not in a buffer, such as a command in a conversation.

    The mode is not enabled, so that nothing that a mode starts, such as a
    language server, starts for this text."""
    from rig.text.buffer import Buffer

    if not getattr(mode, "highlight", False):
        return ()
    buffer = Buffer(" *highlight*", text)
    buffer.mode = mode()
    buffer.mode.buffer = buffer
    provider = ScannerHighlighter(buffer)
    found: list[Decoration] = []
    for line in range(1, buffer.line_count + 1):
        found += provider(buffer, buffer.line_start(line), buffer.line_end(line))
    faces: list[str | None] = [None] * len(text)
    for start, end, face, _ in sorted(found, key=lambda decoration: decoration[3]):
        faces[start:end] = [face] * (end - start)
    runs: list[tuple[int, int, str]] = []
    at = 0
    while at < len(text):
        face, end = faces[at], at + 1
        while end < len(text) and faces[end] == face:
            end += 1
        if face is not None and face != "default":
            runs.append((at, end, face))
        at = end
    return tuple(runs)


def install(buffer: Buffer, provider: Any = None) -> None:
    """Give BUFFER the scanner's highlighting, or PROVIDER's in its place.
    `uninstall` takes either away."""
    uninstall(buffer)
    if provider is None:
        provider = ScannerHighlighter(buffer)
    buffer.providers.append(provider)
    buffer.locals["_highlighter"] = provider
    buffer.invalidate(0, len(buffer))


def uninstall(buffer: Buffer) -> None:
    old = buffer.locals.pop("_highlighter", None)
    if old in buffer.providers:
        buffer.providers.remove(old)
        buffer.invalidate(0, len(buffer))

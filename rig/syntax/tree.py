"""The parse-tree layer (ENGINE 5.9): tree-sitter, where it can be loaded.

Everything that touches the binding is in this module, and so is every
conversion between the editor's positions (code points) and tree-sitter's
(UTF-8 bytes).  Nothing here is required: a buffer with no tree is served by
the scanner.
"""

from __future__ import annotations

import importlib
import sys
import sysconfig
import threading
from pathlib import Path
from typing import TYPE_CHECKING, Any

from rig.options import Option

if TYPE_CHECKING:
    from rig.text.buffer import Buffer, Change

Option(
    "tree_sitter",
    str,
    "auto",
    "Whether to load the tree-sitter parser: auto, always or never.  On a "
    "free-threaded Python, auto does not load it if doing so would turn the "
    "global interpreter lock back on.",
    validate=lambda v: v in ("auto", "always", "never"),
    choices=("auto", "always", "never"),
    group="Syntax",
)

QUERIES = Path(__file__).with_name("queries")
BACKGROUND_SIZE = (
    200_000  # characters: a first parse of more than this is done off the owner thread
)
CHUNK = 8192  # characters handed to the parser at a time

_languages: dict[str, Any] = {}
_failures: dict[str, str] = {}
_queries: dict[tuple[str, str], Any] = {}


def why_not(policy: str) -> str | None:
    """Why the binding may not be loaded under POLICY, or None if it may."""
    if policy == "never":
        return "the option tree_sitter is 'never'"
    if policy == "always" or "tree_sitter" in sys.modules:
        return None
    free_threaded = bool(sysconfig.get_config_var("Py_GIL_DISABLED"))
    is_enabled: Any = getattr(sys, "_is_gil_enabled", lambda: True)
    if free_threaded and not is_enabled() and getattr(sys.flags, "gil", None) != 0:
        # Importing an extension that has not declared itself safe turns the
        # lock on for the whole process.  Find out without importing it.
        return (
            "loading it would turn the global interpreter lock back on; set the "
            "option tree_sitter to 'always' to load it anyway, or start with PYTHON_GIL=0"
        )
    return None


def language(grammar: str, policy: str = "auto") -> Any:
    """The tree-sitter language for GRAMMAR, or None; `failure(grammar)` says why."""
    if policy == "never":
        return None  # whatever another buffer has loaded
    if grammar in _languages:
        return _languages[grammar]
    reason = why_not(policy)
    if reason is None:
        try:
            binding = importlib.import_module("tree_sitter")
            _languages[grammar] = binding.Language(_language_handle(grammar))
            _failures.pop(grammar, None)
            return _languages[grammar]
        except Exception as exc:  # not installed, or built for another Python
            reason = f"{type(exc).__name__}: {str(exc).splitlines()[0] if str(exc) else ''}"
    _failures[grammar] = reason
    return None


def _language_handle(grammar: str) -> Any:
    """What the binding makes a language of: from a library this editor
    built for GRAMMAR, if it has (doc/GRAMMARS.md), and otherwise from the
    grammar's own Python package."""
    from rig.syntax import grammars

    name = grammar.replace("-", "_")
    pin = grammars.pins().get(name)
    if pin is not None:
        address = grammars.pointer(pin)
        if address is not None:
            return grammars.capsule(address)
    try:
        return importlib.import_module(f"tree_sitter_{name}").language()
    except ImportError:
        if pin is None:
            raise
        # Say what would help, which is not the name of a module.
        raise LookupError(f"its grammar is not built: M-x grammars.install {name}") from None


def forget(grammar: str) -> None:
    """What was found out about GRAMMAR is to be found out again: it has
    been built, or taken away."""
    for name in (grammar, grammar.replace("_", "-")):
        _languages.pop(name, None)
        _failures.pop(name, None)
        for key in [key for key in _queries if key[0] == name]:
            del _queries[key]


def failure(grammar: str) -> str:
    return _failures.get(grammar, "")


def query(grammar: str, kind: str) -> Any:
    """The compiled query of KIND ("highlights", "textobjects") for GRAMMAR, or None."""
    key = (grammar, kind)
    if key not in _queries:
        found = None
        path = QUERIES / grammar / f"{kind}.scm"
        lang = _languages.get(grammar)
        if lang is not None and path.exists():
            binding = importlib.import_module("tree_sitter")
            try:
                found = binding.Query(lang, path.read_text(encoding="utf-8"))
            except Exception as exc:
                # A query written for another version of the grammar.  Do
                # without it rather than fail every command that asks.
                _failures[f"{grammar}/{kind}"] = f"{type(exc).__name__}: {exc}"
        _queries[key] = found
    return _queries[key]


# One language inside another (doc/GRAMMARS.md, section 9).  A grammar's
# `injections.scm` captures the text that is in another language as
# `@injection.content`, and names the language with `(#set!
# injection.language "name")` or by capturing the text that names it as
# `@injection.language`.  `(#set! injection.embedded "yes")` says the text is
# code set apart, to be put back in the default face under its own faces.
INNER_DEPTH = 3  # a tree inside a tree inside a tree, and no further
INNER_MAX = 512 * 1024  # bytes: text longer than this inside another language is left plain
INNER_SKIP = frozenset({"block_continuation"})  # in the text, and not of it: a quotation's `> `


def grammar_named(name: str) -> str | None:
    """The grammar for what a document calls NAME (the word after a fence's
    marks): a grammar's own name, a mode's, or the ending of a file's name."""
    name = name.strip().strip("{}.").lower()
    if (
        not name
        or not name.replace("_", "").replace("-", "").replace("+", "").replace("#", "").isalnum()
    ):
        return None
    if (QUERIES / name.replace("-", "_") / "highlights.scm").exists():
        return name.replace("-", "_")
    from rig import modes

    cls = modes.lookup(name) or modes.mode_for(f"x.{name}")
    found = getattr(cls, "grammar", None)
    return str(found) if found else None


class BufferTree:
    """One buffer's parse tree, kept in step with its text."""

    def __init__(self, buffer: Buffer, grammar: str, lang: Any) -> None:
        binding = importlib.import_module("tree_sitter")
        self.buffer = buffer
        self.grammar = grammar
        self.language = lang
        self._binding = binding
        self._parser = binding.Parser(lang)
        self._tree: Any = None
        self._stale = True  # the text has changed since the tree was parsed
        self._edited: tuple[int, int] | None = None  # lines edited since the last parse
        self._background: threading.Thread | None = None
        self._since_snapshot: list[dict[str, Any]] = []
        self.generation = 0  # goes up with every parse
        # Trees of the text that is in another language, for the tree as it is now.
        self._inner: dict[tuple[str, int, int], Any] = {}
        self._inner_generation = -1
        self.inner_parses = 0
        self.parses = 0
        self.background_parses = 0
        buffer.add_listener(self._changed)
        # Reparse before a view works out what to send, so that lines whose
        # structure changed go out in the same update as the edit.
        buffer.display_preparers.append(self._prepare)
        if len(buffer) > BACKGROUND_SIZE:
            self._start_background()

    def close(self) -> None:
        self.buffer.remove_listener(self._changed)
        if self._prepare in self.buffer.display_preparers:
            self.buffer.display_preparers.remove(self._prepare)

    def _prepare(self) -> None:
        if self._stale:
            self.ensure()

    # -- positions --------------------------------------------------------------

    def byte(self, pos: int) -> int:
        return self.buffer.store.byte_of(pos)

    def pos(self, byte: int) -> int:
        return self.buffer.store.pos_of_byte(min(byte, self.buffer.store.byte_of(len(self.buffer))))

    def _point(self, pos: int) -> tuple[int, int]:
        buffer = self.buffer
        line = buffer.line_of(pos)
        return line - 1, self.byte(pos) - self.byte(buffer.line_start(line))

    def span(self, node: Any) -> tuple[int, int]:
        """A node's extent as editor positions."""
        return self.pos(node.start_byte), self.pos(node.end_byte)

    # -- keeping in step ----------------------------------------------------------

    def _changed(self, change: Change) -> None:
        if not change.text_changed:
            return
        removed = change.removed
        start_byte = self.byte(change.start)
        row, column = self._point(change.start)
        removed_bytes = len(removed.encode("utf-8"))
        newlines = removed.count("\n")
        if newlines:
            tail = len(removed.rsplit("\n", 1)[1].encode("utf-8"))
            old_end = (row + newlines, tail)
        else:
            old_end = (row, column + removed_bytes)
        edit = {
            "start_byte": start_byte,
            "old_end_byte": start_byte + removed_bytes,
            "new_end_byte": self.byte(change.new_end),
            "start_point": (row, column),
            "old_end_point": old_end,
            "new_end_point": self._point(change.new_end),
        }
        if self._background is not None:
            self._since_snapshot.append(edit)
        if self._tree is not None:
            self._tree.edit(**edit)
        self._stale = True
        first, last = change.line, change.line + change.new_newlines
        if self._edited is not None:
            first, last = min(first, self._edited[0]), max(last, self._edited[1])
        self._edited = (first, last)

    def _read(self, byte: int, _point: Any) -> bytes:
        store = self.buffer.store
        if byte >= store.byte_of(len(store)):
            return b""
        start = store.pos_of_byte(byte)
        return store.slice(start, min(len(store), start + CHUNK)).encode("utf-8")

    def _start_background(self) -> None:
        """Parse a snapshot on another thread; the scanner answers meanwhile."""
        from rig.editor import current

        try:
            editor = current()
        except LookupError:
            return  # no editor running: the first query will parse in place
        if editor.loop is None:
            return
        data = self.buffer.text.encode("utf-8")
        parser = self._binding.Parser(self.language)
        self._since_snapshot = []

        def work() -> None:
            tree = parser.parse(data)
            editor.call_from_thread(self._adopt, tree)

        self._background = threading.Thread(target=work, name="rig-first-parse", daemon=True)
        self._background.start()

    def _adopt(self, tree: Any) -> None:
        """On the owner thread: take the tree the worker made, brought up to date."""
        self._background = None
        self.background_parses += 1
        for edit in self._since_snapshot:
            tree.edit(**edit)
        stale = bool(self._since_snapshot)
        self._since_snapshot = []
        self._tree, self._stale = tree, stale
        self._edited = None
        self.generation += 1
        if stale:
            self.ensure()
        self.buffer.invalidate(0, len(self.buffer))  # everything can be shown properly now

    @property
    def parsing(self) -> bool:
        """Whether the first parse is still running, on another thread."""
        return self._background is not None

    def ensure(self) -> Any:
        """The tree, reparsed if the text has changed.  None while the first parse is running."""
        if self._background is not None:
            return None
        if self._tree is not None and not self._stale:
            return self._tree
        old = self._tree
        new = (
            self._parser.parse(self._read, old)
            if old is not None
            else self._parser.parse(self._read)
        )
        self.parses += 1
        self.generation += 1
        edited, self._edited = self._edited, None
        self._tree, self._stale = new, False
        if old is not None and new is not None and edited is not None:
            self._invalidate_inner(new, edited)
        if old is not None and new is not None:
            # Structure may have changed beyond the lines that were edited, and
            # those lines look different now though their text is the same.
            for changed in old.changed_ranges(new):
                first, last = changed.start_point[0] + 1, changed.end_point[0] + 1
                self.buffer.after_notify(lambda a=first, b=last: self.buffer.invalidate_lines(a, b))
            if not self.buffer.in_notify:
                self.buffer.run_after_notify()
        return new

    # -- looking things up ----------------------------------------------------------

    def node_at(self, pos: int, *, named: bool = False) -> Any:
        """The smallest node containing the character at POS."""
        tree = self.ensure()
        if tree is None:
            return None
        byte = self.byte(pos)
        end = self.byte(min(len(self.buffer), pos + 1))
        root = tree.root_node
        if named:
            return root.named_descendant_for_byte_range(byte, max(byte, end))
        return root.descendant_for_byte_range(byte, max(byte, end))

    def broken_near(self, start: int, end: int) -> bool:
        """Whether the code around [START, END) did not parse, so that an
        answer from the tree there cannot be trusted."""
        tree = self.ensure()
        if tree is None:
            return True
        root = tree.root_node
        if not root.has_error:
            return False
        buffer = self.buffer
        a = self.byte(buffer.line_start(buffer.line_of(start)))
        b = self.byte(buffer.line_end(buffer.line_of(end)))
        node = root.descendant_for_byte_range(a, b)
        while node is not None and node.parent is not None and node.parent.parent is not None:
            node = node.parent  # up to the top-level statement
        return node is None or node.has_error or node.is_missing or node is root

    def captures(self, kind: str, start: int, end: int) -> list[tuple[int, int, str, int]]:
        """(start, end, capture name, pattern number) for KIND's query within
        [START, END): the grammar's own, and those of each language inside it,
        whose patterns are numbered after its own so that they win."""
        tree = self.ensure()
        if tree is None:
            return []
        found: list[tuple[int, int, str, int]] = []
        self._collect(self.grammar, tree.root_node, kind, start, end, 0, 0, found)
        return found

    def matches(self, kind: str) -> list[dict[str, list[Any]]] | None:
        """Every match of KIND's query in the whole tree, each as its nodes
        by the name they were captured under.  The grammar's own only, and
        not those of a language inside it.  None if the grammar has no such
        query, or while the first parse is running."""
        tree = self.ensure()
        compiled = query(self.grammar, kind)
        if tree is None or compiled is None:
            return None
        cursor = self._binding.QueryCursor(compiled)
        return [captured for _pattern, captured in cursor.matches(tree.root_node)]

    def _collect(
        self, grammar: str, root: Any, kind: str, start: int, end: int, base: int, depth: int,
        found: list[tuple[int, int, str, int]],
    ) -> None:  # fmt: skip
        compiled = query(grammar, kind)
        first, last = self.byte(start), self.byte(end)
        patterns = 0
        if compiled is not None:
            patterns = compiled.pattern_count
            cursor = self._binding.QueryCursor(compiled)
            cursor.set_byte_range(first, last)
            for pattern, captured in cursor.matches(root):
                for name, nodes in captured.items():
                    for node in nodes:
                        a, b = self.span(node)
                        if a < end and b > start:
                            found.append((a, b, name, base + pattern))
        if depth >= INNER_DEPTH:
            return
        for inner, node, embedded in self._injections(grammar, root, first, last):
            tree = self._inner_tree(inner, node)
            if tree is None:
                continue
            if embedded and kind == "highlights":
                # All of it, not what is asked for of it: what is in it is
                # known to be in it by lying within these bounds.
                found.append((*self.span(node), "embedded", base + patterns))
            self._collect(
                inner, tree.root_node, kind, start, end, base + patterns + 1, depth + 1, found
            )

    def _injections(
        self, grammar: str, root: Any, first: int, last: int
    ) -> list[tuple[str, Any, bool]]:
        """(grammar, node, set apart) for each stretch of another language
        that ROOT's tree has within the bytes [FIRST, LAST)."""
        compiled = query(grammar, "injections")
        if compiled is None:
            return []
        cursor = self._binding.QueryCursor(compiled)
        cursor.set_byte_range(first, last)
        found: list[tuple[str, Any, bool]] = []
        for pattern, captured in cursor.matches(root):
            settings = compiled.pattern_settings(pattern)
            named = settings.get("injection.language")
            if named is None and captured.get("injection.language"):
                named = captured["injection.language"][0].text.decode("utf-8", "replace")
            inner = grammar_named(named) if named else None
            if inner is None:
                continue
            for node in captured.get("injection.content", ()):
                if node.start_byte < last and node.end_byte > first:
                    found.append((inner, node, "injection.embedded" in settings))
        return found

    def _inner_tree(self, grammar: str, node: Any) -> Any:
        """NODE's text parsed as GRAMMAR, or None if that cannot be done.
        Kept until the tree it is in is parsed again."""
        if self._inner_generation != self.generation:
            self._inner, self._inner_generation = {}, self.generation
        key = (grammar, node.start_byte, node.end_byte)
        if key not in self._inner:
            self._inner[key] = self._parse_inner(grammar, node)
        return self._inner[key]

    def _parse_inner(self, grammar: str, node: Any) -> Any:
        if node.end_byte - node.start_byte > INNER_MAX:
            return None
        lang = language(grammar, "always")  # the parser is loaded already: this tree is its
        if lang is None:
            return None
        # The node's text, less what is in it and not of it.
        ranges: list[Any] = []
        at_byte, at_point = node.start_byte, node.start_point
        for child in [*(c for c in node.children if c.type in INNER_SKIP), None]:
            stop_byte, stop_point = (
                (node.end_byte, node.end_point)
                if child is None
                else (child.start_byte, child.start_point)
            )
            if stop_byte > at_byte:
                ranges.append(self._binding.Range(at_point, stop_point, at_byte, stop_byte))
            if child is not None:
                at_byte, at_point = child.end_byte, child.end_point
        if not ranges:
            return None
        parser = self._binding.Parser(lang)
        try:
            parser.included_ranges = ranges
            tree = parser.parse(self._read)
        except Exception:  # ranges the parser will not take
            return None
        self.inner_parses += 1
        return tree

    def _invalidate_inner(self, tree: Any, edited: tuple[int, int]) -> None:
        """Lines EDITED (first, last) were changed.  If they are in a stretch
        of another language, or say what language one is (the word after a
        fence's marks), the rest of it may look different now though its
        text is the same: have all of it drawn again."""
        compiled = query(self.grammar, "injections")
        if compiled is None:
            return
        buffer = self.buffer
        first = max(1, min(edited[0], buffer.line_count))
        last = max(first, min(edited[1], buffer.line_count))
        a, b = self.byte(buffer.line_start(first)), self.byte(buffer.line_end(last))
        cursor = self._binding.QueryCursor(compiled)
        cursor.set_byte_range(a, max(b, a + 1))
        # Whether or not the language named is one there is a grammar for:
        # it may have been a moment ago.
        for _pattern, captured in cursor.matches(tree.root_node):
            for node in captured.get("injection.content", ()):
                top, bottom = node.start_point[0] + 1, node.end_point[0] + 1
                if bottom > top or not (first <= top <= last):
                    buffer.after_notify(lambda x=top, y=bottom: buffer.invalidate_lines(x, y))

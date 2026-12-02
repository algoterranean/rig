"""`buf.syntax`: one interface over the syntax table and, later, a parse tree."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, cast

from rig.options import options
from rig.stability import provisional
from rig.syntax import outline
from rig.syntax.outline import Fold, Symbol
from rig.syntax.scan import Scanner
from rig.syntax.table import DEFAULT, Syntax
from rig.syntax.tree import BufferTree

if TYPE_CHECKING:
    from rig.text.buffer import Buffer


# What a node of a parse tree says of the text in it, by the names grammars
# give their nodes.  Code inside a string (what is computed in a template, a
# command in a shell's string) is code again.
_CODE_NODES = frozenset(
    {
        "interpolation",
        "template_substitution",
        "command_substitution",
        "process_substitution",
        "string_interpolation",  # Julia
        "interpolated_expression",  # Kotlin, Swift
        "sub_expression",  # PowerShell
    }
)
# Nodes whose name ends as a string's does and are not one: a word of a
# Dockerfile that is not in quotes.
_NOT_STRINGS = frozenset({"string_scalar", "unquoted_string"})
_COMMENT_NODES = frozenset({"comment", "Comment", "haddock", "pod", "marginalia"})
# Nodes that are a string only when they start with a quotation mark: SQL
# has one kind of node for 'text', 31 and TRUE.
_QUOTED_NODES = frozenset({"literal"})
_STRING_NODES = frozenset(
    {
        "string",
        "regex",
        "heredoc_body",
        "char_literal",
        "rune_literal",
        "system_lib_string",
        "double_quote_scalar",
        "single_quote_scalar",
        "block_scalar",
        "quoted_attribute_value",
        # What other grammars call a string, a character or a regular expression.
        "interpolated_string_expression",
        "encapsed_string",
        "nowdoc",
        "character_literal",
        "character",
        "char",
        "charlist",
        "sigil",
        "str_lit",
        "char_lit",
        "regex_lit",
        "quoted_argument",
        "bracket_argument",
        "command_literal",
        "AttValue",
        "CDSect",
        "match_regexp",
        "quoted_regexp",
        "substitution_regexp",
    }
)


def _kind_of(node_type: str) -> str | None:
    """ "comment", "string" or "code" if a node of this type settles what is
    inside it; None if its parent is to be asked."""
    if node_type in _NOT_STRINGS:  # YAML's plain text, too, which is not in quotes
        return None
    if node_type in _COMMENT_NODES or node_type.endswith("_comment"):
        return "comment"
    if node_type in _CODE_NODES:
        return "code"
    if (
        node_type in _STRING_NODES
        or node_type.startswith("string_")
        or node_type.endswith(("_string", "string_literal"))
    ):
        return "string"
    return None


@provisional("0.1")
class BufferSyntax:
    def __init__(self, buffer: Buffer) -> None:
        self.buffer = buffer
        self._tree: BufferTree | None = None
        self._tree_looked_for = False
        self._scanner: Scanner | None = None
        # The folds and the symbols, each with what they were worked out for.
        self._folds: tuple[Any, list[Fold]] | None = None
        self._symbols: tuple[Any, list[Symbol]] | None = None

    @property
    @provisional("0.1")
    def tree(self) -> BufferTree | None:
        """The parse tree, if the buffer's mode names a grammar that can be loaded."""
        if not self._tree_looked_for:
            self._tree_looked_for = True
            grammar = getattr(self.buffer.mode, "grammar", None)
            if grammar:
                from rig.syntax import tree as tree_module

                policy = str(self.buffer.options.get("tree_sitter", "auto"))
                lang = tree_module.language(grammar, policy)
                if lang is not None:
                    self._tree = BufferTree(self.buffer, grammar, lang)
                elif policy != "never":  # with "never" there is nothing to explain
                    _note_once(
                        f"No parse tree for {grammar} ({tree_module.failure(grammar)}); "
                        "the syntax table is used instead"
                    )
        return self._tree

    @property
    @provisional("0.1")
    def parsing(self) -> bool:
        """Whether the first parse of a large buffer is still running on
        another thread.  Until it ends the tree answers nothing, and what is
        asked is answered from the syntax table, which for the whole of a
        large buffer is slow: what can wait for the tree should.  Everything
        is drawn again when the tree arrives."""
        tree = self.tree
        return tree is not None and tree.parsing

    @provisional("0.1")
    def tree_state(self) -> tuple[str, str]:
        """Whether the buffer is read from a parse tree, and a word about it.

        ("on", the grammar) if it is.  ("off", why not) if its mode names a
        grammar and there is no tree: the option `tree_sitter` says not to
        have one, or the parser or the grammar could not be loaded.
        ("none", why) if its mode names no grammar, so that there is nothing
        to turn on."""
        grammar = getattr(self.buffer.mode, "grammar", None)
        if not grammar:
            return "none", "its mode has no grammar"
        if self.tree is not None:
            return "on", str(grammar)
        from rig.syntax import tree as tree_module

        policy = str(self.buffer.options.get("tree_sitter", "auto"))
        why = tree_module.why_not(policy) or tree_module.failure(grammar)
        return "off", why or "its grammar could not be loaded"

    def reconsider_tree(self) -> None:
        """The `tree_sitter` option changed: decide again whether to have a tree."""
        if self._tree is not None:
            self._tree.close()
            self._tree = None
        self._tree_looked_for = False
        self.buffer.invalidate(0, len(self.buffer))

    def close(self) -> None:
        if self._tree is not None:
            self._tree.close()
            self._tree = None
        if self._scanner is not None:
            self.buffer.remove_listener(self._scanner._changed)  # pyright: ignore[reportPrivateUsage]

    def _trusted_tree(self, start: int, end: int) -> BufferTree | None:
        """The tree, if there is one and the code around [START, END) parsed.
        While code is being typed it often has not, and the scanner answers."""
        tree = self.tree
        if tree is None or tree.ensure() is None or tree.broken_near(start, end):
            return None
        return tree

    @property
    @provisional("0.1")
    def table(self) -> Syntax:
        """The syntax table: the buffer's mode's, or the default."""
        table = getattr(self.buffer.mode, "syntax", None)
        return table if isinstance(table, Syntax) else DEFAULT

    @property
    def scanner(self) -> Scanner:
        table = self.table
        if self._scanner is None or self._scanner.table is not table:
            if self._scanner is not None:
                self.buffer.remove_listener(self._scanner._changed)  # pyright: ignore[reportPrivateUsage]
            self._scanner = Scanner(self.buffer, table)
        return self._scanner

    # -- words: from the table alone ----------------------------------------

    def _is_word_at(self, pos: int) -> bool:
        return pos < len(self.buffer) and self.table.is_word(self.buffer[pos])

    @provisional("0.1")
    def next_word_end(self, pos: int) -> int:
        """The end of the word at or after POS."""
        buf = self.buffer
        size = len(buf)
        while pos < size and not self._is_word_at(pos):
            pos = buf.next_boundary(pos)
        while pos < size and self._is_word_at(pos):
            pos = buf.next_boundary(pos)
        return pos

    @provisional("0.1")
    def prev_word_start(self, pos: int) -> int:
        """The start of the word at or before POS."""
        buf = self.buffer
        while pos > 0 and not self._is_word_at(buf.prev_boundary(pos)):
            pos = buf.prev_boundary(pos)
        while pos > 0 and self._is_word_at(buf.prev_boundary(pos)):
            pos = buf.prev_boundary(pos)
        return pos

    @provisional("0.1")
    def word_at(self, pos: int) -> tuple[int, int] | None:
        """The word containing or touching POS, as (start, end)."""
        buf = self.buffer
        if not self._is_word_at(pos) and not (pos > 0 and self._is_word_at(buf.prev_boundary(pos))):
            return None
        start = pos
        while start > 0 and self._is_word_at(buf.prev_boundary(start)):
            start = buf.prev_boundary(start)
        end = pos
        while end < len(buf) and self._is_word_at(end):
            end = buf.next_boundary(end)
        return start, end

    # -- structure: the scanner (a tree will take these over when there is one) --

    @provisional("0.1")
    def kind_at(self, pos: int) -> str:
        """ "code", "string" or "comment"."""
        pos = self.buffer.clamp(pos)
        tree = self._trusted_tree(pos, pos)
        if tree is not None and pos < len(self.buffer):
            node = tree.node_at(pos)
            while node is not None:
                # A token that is only spelled like a kind of node (the type
                # `string` in TypeScript) says nothing: named nodes do.
                kind = _kind_of(node.type) if node.is_named else None
                if kind is not None:
                    return kind
                if node.is_named and node.type in _QUOTED_NODES:
                    if self.buffer[tree.pos(node.start_byte)] in "'\"":
                        return "string"
                node = node.parent
            return "code"
        return self.scanner.kind_at(pos)

    @provisional("0.1")
    def beyond_limit(self, pos: int) -> bool:
        """Whether POS is in the part of a very long line that is not
        highlighted and whose brackets are not matched (ENGINE 8.3)."""
        limit = self.scanner.limit()
        return limit > 0 and self.buffer.line_offset(pos)[1] >= limit

    @provisional("0.1")
    def matching_bracket(self, pos: int) -> int | None:
        if not 0 <= pos < len(self.buffer) or self.beyond_limit(pos):
            return None
        tree = self._trusted_tree(pos, pos) if 0 <= pos < len(self.buffer) else None
        if tree is not None:
            pairs = dict(self.table.brackets)
            closers = {c: o for o, c in pairs.items()}
            ch = self.buffer[pos]
            node = tree.node_at(pos)
            if node is not None and node.type == ch and node.parent is not None:
                siblings = node.parent.children
                if ch in pairs:
                    partner = next((n for n in reversed(siblings) if n.type == pairs[ch]), None)
                elif ch in closers:
                    partner = next((n for n in siblings if n.type == closers[ch]), None)
                else:
                    partner = None
                if partner is not None:
                    found = tree.pos(partner.start_byte)
                    # The tree has read all of every line, so its answer is
                    # right across a line that is cut.  One that is beyond
                    # the limit is still not given: no bracket there is matched.
                    return None if self.beyond_limit(found) else found
            if ch not in pairs and ch not in closers:
                return None
        return self.scanner.matching_bracket(pos)

    @provisional("0.1")
    def enclosing(self, start: int, end: int) -> tuple[int, int] | None:
        """The next larger range around [START, END): a bracket pair, then the
        line, then the paragraph."""
        buf = self.buffer
        tree = self._trusted_tree(start, end)
        if tree is not None:
            a, b = tree.byte(start), tree.byte(end)
            root = tree.ensure().root_node
            node = root.named_descendant_for_byte_range(a, max(a, b))
            while node is not None and tree.span(node) == (start, end):
                node = node.parent
            if node is not None and node.parent is not None:
                return tree.span(node)
            return (0, len(buf)) if (start, end) != (0, len(buf)) else None
        found = self.scanner.enclosing_brackets(start, end)
        if found is not None:
            return found
        line1, line2 = buf.line_of(start), buf.line_of(end)
        whole = (buf.line_start(line1), buf.line_end(line2))
        if whole != (start, end) and whole[0] <= start and whole[1] >= end:
            return whole
        first, last = line1, line2
        while first > 1 and buf.line_text(first - 1).strip():
            first -= 1
        while last < buf.line_count and buf.line_text(last + 1).strip():
            last += 1
        paragraph = (buf.line_start(first), buf.line_end(last))
        return paragraph if paragraph != (start, end) else None

    @provisional("0.1")
    def expression_at(self, pos: int, direction: int = 1) -> tuple[int, int] | None:
        """The expression after POS (DIRECTION 1) or before it (-1): a bracketed
        group, a string, or a run of identifier characters."""
        buf = self.buffer
        size = len(buf)
        table = self.table
        scanner = self.scanner
        if direction >= 0:
            while pos < size and buf[pos].isspace():
                pos += 1
            if pos >= size:
                return None
            other = scanner.matching_bracket(pos)
            if other is not None and other > pos:
                return pos, other + 1
            if scanner.kind_at(pos) == "string":
                end = pos + 1
                while end < size and scanner.kind_at(end) == "string":
                    end += 1
                return pos, end
            end = pos
            while end < size and table.is_symbol(buf[end]):
                end += 1
            return (pos, end) if end > pos else (pos, buf.next_boundary(pos))
        while pos > 0 and buf[pos - 1].isspace():
            pos -= 1
        if pos <= 0:
            return None
        other = scanner.matching_bracket(pos - 1)
        if other is not None and other < pos - 1:
            return other, pos
        if scanner.kind_at(pos - 1) == "string":
            start = pos - 1
            while start > 0 and scanner.kind_at(start - 1) == "string":
                start -= 1
            return start, pos
        start = pos
        while start > 0 and table.is_symbol(buf[start - 1]):
            start -= 1
        return (start, pos) if start < pos else (buf.prev_boundary(pos), pos)

    @provisional("0.1")
    def indentation(self, line: int) -> int:
        """The width of LINE's leading whitespace, a tab advancing to the next tab stop."""
        width = 0
        tab = int(self.buffer.options.tab_width)
        for ch in self.buffer.line_text(line):
            if ch == " ":
                width += 1
            elif ch == "\t":
                width += tab - width % tab
            else:
                break
        return width

    @provisional("0.1")
    def indent_for(self, line: int) -> int | None:
        """A suggested indentation for LINE: the mode's, or failing that the
        previous line's, adjusted by bracket depth."""
        buf = self.buffer
        mode = buf.mode
        if mode is not None:
            mode_class = cast(Any, type(mode))
            wanted: int | None = mode_class.indent_for(buf, line)
            if wanted is not None:
                return wanted
        previous = line - 1
        while previous >= 1 and not buf.line_text(previous).strip():
            previous -= 1
        if previous < 1:
            return 0
        opens = {o for o, _ in self.table.brackets}
        closes = {c for _, c in self.table.brackets}
        unit = int(buf.options.tab_width)
        depth = 0
        for _, bracket in self.scanner.line(previous).brackets:
            depth += 1 if bracket in opens else -1
        indent = self.indentation(previous) + (unit if depth > 0 else 0)
        if buf.line_text(line).lstrip()[:1] in closes:
            indent -= unit
        return max(0, indent)

    # -- named units: need a tree ---------------------------------------------

    @provisional("0.1")
    def unit_at(self, pos: int, name: str) -> tuple[int, int] | None:
        """The innermost function, class or other named unit containing POS.
        None without a grammar, or where the code does not parse."""
        tree = self._trusted_tree(pos, pos)
        if tree is None:
            return None
        end = min(len(self.buffer), pos + 1)
        found = [
            (a, b) for a, b, capture, _ in tree.captures("textobjects", pos, end)
            if capture == name and a <= pos <= b
        ]  # fmt: skip
        if not found:
            return None
        start, stop = min(found, key=lambda r: r[1] - r[0])
        # With its decorators, when it has them.
        return min((r for r in found if r[1] == stop and r[0] <= start), key=lambda r: r[0])

    @provisional("0.1")
    def units(self, name: str, start: int, end: int) -> list[tuple[int, int]]:
        """Every unit called NAME that intersects [START, END), outermost form
        of each, in order.  Empty without a grammar."""
        tree = self.tree
        if tree is None or tree.ensure() is None:
            return []
        by_end: dict[int, int] = {}
        for a, b, capture, _ in tree.captures("textobjects", start, end):
            if capture == name:
                by_end[b] = min(a, by_end.get(b, a))
        return sorted((a, b) for b, a in by_end.items())

    # -- the outline: a tree's queries, or indentation, brackets and definers ----

    def _outline_stamp(self) -> Any:
        """What the folds and the symbols were worked out for: they are
        worked out again when any of it is different."""
        tree = self._tree
        # A tree that is behind the text is parsed again when it is asked, so
        # its generation says nothing until then: the tick says the text changed.
        return (self.buffer.tick, type(self.buffer.mode), tree is not None and tree.generation)

    @provisional("0.1")
    def folds(self) -> list[Fold]:
        """Every range that can be folded, in the order of their first
        lines, an outer range before the ranges inside it."""
        _ = self.tree  # looked for, so that the stamp says whether there is one
        stamp = self._outline_stamp()
        if self._folds is None or self._folds[0] != stamp:
            found = outline.folds_of(self.buffer)
            self._folds = (self._outline_stamp(), found)
        return list(self._folds[1])

    @provisional("0.1")
    def symbols(self) -> list[Symbol]:
        """The symbols, in the order of the text: functions, classes and
        types of code, the headings of a document."""
        _ = self.tree
        stamp = self._outline_stamp()
        if self._symbols is None or self._symbols[0] != stamp:
            found = outline.symbols_of(self.buffer)
            self._symbols = (self._outline_stamp(), found)
        return list(self._symbols[1])


def _note_once(text: str) -> None:
    from rig.editor import _current  # pyright: ignore[reportPrivateUsage]

    editor = _current.get(None)
    if editor is not None:
        editor.note_once(text)


def _tree_option_changed(value: Any, buffer: Any = None) -> None:
    from rig.editor import _current  # pyright: ignore[reportPrivateUsage]

    editor = _current.get(None)
    targets = [buffer] if buffer is not None else list(editor.buffers) if editor else []
    for target in targets:
        syntax = target.locals.get("_syntax")
        if isinstance(syntax, BufferSyntax):
            syntax.reconsider_tree()


options["tree_sitter"].on_change.add(_tree_option_changed)


def _limit_option_changed(value: Any, buffer: Any = None) -> None:
    """`long_line_limit` changed: what the scanner read of each line is of
    the old limit, and so is what every view was sent (ENGINE 8.3)."""
    from rig.editor import _current  # pyright: ignore[reportPrivateUsage]

    editor = _current.get(None)
    targets = [buffer] if buffer is not None else list(editor.buffers) if editor else []
    for target in targets:
        syntax = target.locals.get("_syntax")
        if isinstance(syntax, BufferSyntax):
            syntax.scanner.reset()
        target.invalidate(0, len(target))


options["long_line_limit"].on_change.add(_limit_option_changed)

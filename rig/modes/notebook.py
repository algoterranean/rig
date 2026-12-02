"""The mode of a Jupyter notebook that is shown as cells (doc/NOTEBOOKS.md).

A buffer has it by being opened as a notebook, not by the pattern of its
name: the same file opened as text is JSON.  Each cell is coloured in its
own language by the notebook (`rig/notebook/notebook.py`), so the mode has
no highlighting of its own.  Everything else is as in a mode for a program:
a new line is indented, pairs are closed, and brackets, comments and words
are those of the notebook's language.
"""

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING, Any, ClassVar

from rig.keymap import Keymap
from rig.modes import Mode, ProgMode, headings
from rig.notebook.cells import PREFIX

if TYPE_CHECKING:
    from rig.text.buffer import Buffer

# What a marker line begins with.  A string or a comment that a cell leaves
# open ends there (`Syntax.barrier`).
BARRIER = PREFIX + " ["


class NotebookMode(ProgMode):
    """Major mode for a Jupyter notebook."""

    name = "notebook"
    label = "Notebook"
    interactive = False
    keymap = Keymap("notebook")
    # Spaces at the end of a line are part of a cell: two of them break a
    # line in Markdown, and taking them away changes cells that nobody edited.
    defaults = {"trim_trailing_whitespace": False}
    syntax = replace(ProgMode.syntax, barrier=BARRIER)
    # The mode of the language of the code cells.  `for_language` makes a
    # class of this mode for each language, with that language's table.
    language: ClassVar[type[Mode] | None] = None

    def enable(self, buffer: Buffer) -> None:
        # No highlighter is installed: the notebook is the buffer's provider.
        if buffer.options.get("auto_pair", True):
            from rig.std.structure import AutoPairMode

            buffer.enable_minor(AutoPairMode)

    def disable(self, buffer: Buffer) -> None:
        pass

    @classmethod
    def indent_for(cls, buffer: Buffer, line: int) -> int | None:
        from rig.notebook import notebook

        found = notebook.of(buffer)
        index = found.cell_at(line) if found is not None else None
        if found is None or index is None:
            return None
        cell = found.cells()[index]
        if line <= cell.first:
            return 0  # the first line of a cell, or its marker
        if cell.kind != "code" or cls.language is None:
            # Text, not a program: as the line above, whatever brackets it has.
            previous = line - 1
            while previous > cell.first and not buffer.line_text(previous).strip():
                previous -= 1
            return buffer.syntax.indentation(previous)
        return cls.language.indent_for(buffer, line)

    def status(self, buffer: Buffer) -> list[dict[str, Any]]:
        """The kernel of the notebook, and whether it is busy."""
        from rig.notebook import notebook

        found = notebook.of(buffer)
        text = found.runner.status() if found is not None and found.runner is not None else ""
        if not text:
            return []
        return [{"text": text, "command": "notebook.select_kernel", "title": "Kernel"}]

    def headings(self, buffer: Buffer) -> list[tuple[int, int, str]]:
        """The headings of the Markdown cells, which are the notebook's outline."""
        from rig.notebook import notebook

        found = notebook.of(buffer)
        if found is None:
            return []
        every: list[tuple[int, int, str]] = []
        for cell in found.cells():
            if cell.kind == "markdown" and cell.last >= cell.first:
                inside = headings.markdown(cell.source.split("\n"))
                every.extend((cell.first + line - 1, level, text) for line, level, text in inside)
        return every


_made: dict[type[Mode], type[NotebookMode]] = {}


def for_language(language: type[Mode] | None) -> type[NotebookMode]:
    """The notebook mode for a notebook whose code cells are in LANGUAGE, a
    mode: its syntax table with the barrier, and its defaults (the width of
    an indentation, say) under the notebook's own."""
    if language is None:
        return NotebookMode
    made = _made.get(language)
    if made is None:
        defaults: dict[str, Any] = {}
        for cls in reversed(language.__mro__):
            defaults.update(vars(cls).get("defaults") or {})
        defaults.update(NotebookMode.defaults)
        # It has no `name` of its own, so it is not registered as a mode:
        # it is the notebook mode, for one language.
        made = type(
            "NotebookMode",
            (NotebookMode,),
            {
                "__module__": __name__,
                "__doc__": NotebookMode.__doc__,
                "language": language,
                "syntax": replace(language.syntax, barrier=BARRIER),
                "defaults": defaults,
            },
        )
        _made[language] = made
    return made


assert NotebookMode.keymap is not None
for _key, _command in {
    "C-c C-v": "notebook.as_json",
    "C-c C-e": "notebook.show_output",
    "C-c C-n": "notebook.next_cell",
    "C-c C-p": "notebook.previous_cell",
    "C-c C-a": "notebook.add_above",
    "C-c C-b": "notebook.add_below",
    "C-c C-d": "notebook.delete_cell",
    "C-c C-<up>": "notebook.move_up",
    "C-c C-<down>": "notebook.move_down",
    "C-c C-s": "notebook.split_cell",
    "C-c C-j": "notebook.join_cell",
    "C-c C-t": "notebook.set_kind",
    "C-c C-o": "notebook.clear_output",
    "C-c M-o": "notebook.clear_all_outputs",
    "C-c C-c": "notebook.run_cell",
    "C-<return>": "notebook.run_cell",
    "S-<return>": "notebook.run_and_advance",
    "C-c C-r": "notebook.run_all",
    "C-c C-u": "notebook.run_above",
    "C-c C-k": "notebook.interrupt",
    "C-c C-z": "notebook.restart",
    "C-M-i": "notebook.complete",
    "C-c C-h": "notebook.help",
}.items():
    NotebookMode.keymap.bind(_key, _command)

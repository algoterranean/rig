"""The mode of a Jupyter notebook that is shown as cells (doc/NOTEBOOKS.md).

A buffer has it by being opened as a notebook, not by the pattern of its
name: the same file opened as text is JSON.  Each cell is coloured in its
own language by the notebook (`rig/notebook/notebook.py`), so the mode has
no highlighting of its own.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from rig.keymap import Keymap
from rig.modes import Mode

if TYPE_CHECKING:
    from rig.text.buffer import Buffer


class NotebookMode(Mode):
    """Major mode for a Jupyter notebook."""

    name = "notebook"
    label = "Notebook"
    interactive = False
    keymap = Keymap("notebook")
    # Spaces at the end of a line are part of a cell: two of them break a
    # line in Markdown, and taking them away changes cells that nobody edited.
    defaults = {"trim_trailing_whitespace": False}

    def enable(self, buffer: Buffer) -> None:
        self.take_table(buffer)

    def take_table(self, buffer: Buffer) -> None:
        """Brackets, comments and words are those of the notebook's language.
        The notebook calls this again when a file that is read again names
        another language."""
        from rig.notebook import notebook

        found = notebook.of(buffer)
        mode = found.mode_of("code") if found is not None else None
        # On the instance: the table is this notebook's, not every notebook's.
        # The scanner is made again for a table that is another (`BufferSyntax.scanner`).
        if mode is not None:
            vars(self)["syntax"] = mode.syntax
        else:
            vars(self).pop("syntax", None)


assert NotebookMode.keymap is not None
for _key, _command in {
    "C-c C-v": "notebook.as_json",
    "C-c C-e": "notebook.show_output",
}.items():
    NotebookMode.keymap.bind(_key, _command)

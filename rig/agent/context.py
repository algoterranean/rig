"""What a prompt carries beside its words (doc/ACP.md 12.1).

A prompt is text.  A token in it, such as `@rig/git.py`, names a file of the
project, and becomes a link to that file when the prompt is sent.  A token
such as `@rig/git.py:10-20` stands for text that was selected, which was kept
when it was attached.  An agent that takes whole resources is sent the text
as one, and any other agent is sent it as a fenced block of text.

Everything here is a function of its arguments and of which files exist, so
that the blocks of a prompt can be tested with no engine and no agent.
"""

from __future__ import annotations

import base64
import re
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from rig.agent.acp import text_block

# A token is an `@` at the start of a word, and the rest of the word.  A
# name with white space in it is between double quotes: `@"my notes.txt"`.
TOKEN = re.compile(r'(?<!\S)@(?:"([^"\n]+)"|(\S+))')
# A command of the agent's: a `/` at the very start, and the rest of the word.
COMMAND = re.compile(r"/(\S+)")
# What may end a sentence after a token, and is not part of the file's name.
AFTER = ".,;:!?)]}'\""
# A picture that is sent with its bytes, by the ending of its name (doc/ACP.md AT3).
PICTURES = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".webp": "image/webp",
}
# The most bytes of a picture that is sent with them: 5 MiB as base64.
PICTURE_LIMIT = 5 * 1024 * 1024 * 3 // 4


@dataclass(frozen=True)
class Selection:
    """Text that was selected in a buffer.  NAME is what the buffer's file
    is called in the conversation: its path from the project's root.  URI is
    the address of the file, or of a buffer that has none.  FIRST and LAST
    are the lines that the text is in."""

    name: str
    uri: str
    first: int
    last: int
    text: str

    @property
    def token(self) -> str:
        """What stands for the selection in a prompt."""
        lines = str(self.first) if self.first == self.last else f"{self.first}-{self.last}"
        return named(f"{self.name}:{lines}")

    @property
    def lines(self) -> str:
        """The lines, in words: `line 4`, or `lines 4 to 9`."""
        if self.first == self.last:
            return f"line {self.first}"
        return f"lines {self.first} to {self.last}"

    @property
    def address(self) -> str:
        """The address, which names the file and the lines."""
        return f"{self.uri}#L{self.first}-L{self.last}"


@dataclass(frozen=True)
class Prompt:
    """One prompt, as it was submitted.

    TEXT is what was typed.  SELECTIONS are the selections that were
    attached, each by the token that stands for it in the text.  FILES and
    EXTRA are what the option `agent_context` attaches without being asked
    to: files that are linked, and selections.  RESTORED are the files
    that the user restored since the last prompt, which the agent is told
    before anything else (doc/ACP.md 27.5).  ATTACHED are the files that
    were attached with no token: chosen, pasted or added, and shown as
    previews over the input cell (doc/ACP.md 31.6).  NAMES are what some
    of them are called, such as a picture that was pasted, which is not a
    file of the project."""

    text: str
    selections: Mapping[str, Selection] = field(default_factory=dict[str, Selection])
    files: tuple[Path, ...] = ()
    extra: tuple[Selection, ...] = ()
    restored: tuple[str, ...] = ()
    attached: tuple[Path, ...] = ()
    names: Mapping[Path, str] = field(default_factory=dict[Path, str])

    def blocks(
        self, root: Path, *, embedded: bool = False, images: bool = False
    ) -> list[dict[str, Any]]:
        """The content blocks of `session/prompt`.  ROOT is the directory
        that a file's name is read from.  EMBEDDED is whether the agent has
        the capability `embeddedContext`, and IMAGES whether it has `image`."""
        found: list[dict[str, Any]] = []
        if self.restored:
            found.append(text_block(restored_text(self.restored)))
        linked: set[Path] = set()
        # What was attached comes first, as a picture does best before the
        # words about it.
        for path in self.attached:
            if path not in linked:
                linked.add(path)
                found.append(file_block(path, self.name(path, root), images=images))
        at = 0

        def words(until: int) -> None:
            piece = self.text[at:until]
            if piece.strip():
                found.append(text_block(piece))

        for start, end, named_by in self.references(root):
            if isinstance(named_by, Path) and named_by in linked:
                continue  # a file that is sent already is named in the words
            words(start)
            if isinstance(named_by, Selection):
                found.append(selection_block(named_by, embedded=embedded))
            else:
                linked.add(named_by)
                found.append(file_block(named_by, name_of(named_by, root), images=images))
            at = end
        words(len(self.text))
        for path in self.files:
            if path not in linked:
                linked.add(path)
                found.append(link_block(path, name_of(path, root)))
        found += [selection_block(selection, embedded=embedded) for selection in self.extra]
        return found

    def references(self, root: Path) -> list[tuple[int, int, Selection | Path]]:
        """The tokens of the text that name something, in order: where each
        starts and ends, and the selection or the file that it names.  An
        `@` that names nothing is a part of the words, and is not here.
        What ends a sentence after a token is not a part of it."""
        found: list[tuple[int, int, Selection | Path]] = []
        for match in TOKEN.finditer(self.text):
            start, end = match.span()
            quoted, word = match.group(1), match.group(2)
            what = self._named(root, quoted, exact=True) if quoted else self._named(root, word)
            if what is None:
                continue
            named_by, length = what
            found.append((start, end if quoted else start + 1 + length, named_by))
        return found

    def _named(
        self, root: Path, name: str, *, exact: bool = False
    ) -> tuple[Selection | Path, int] | None:
        """What NAME names: a selection that was attached, or a file.  The
        number is how much of NAME is the name, because a sentence may end
        just after a token.  With EXACT, all of NAME is the name."""
        tried = name
        while tried:
            selection = self.selections.get(named(tried))
            if selection is not None:
                return selection, len(tried)
            path = _file(root, tried)
            if path is not None:
                return path, len(tried)
            if exact or tried[-1] not in AFTER:
                return None
            tried = tried[:-1]
        return None

    def name(self, path: Path, root: Path) -> str:
        """What the file PATH is called in the conversation."""
        return self.names.get(path) or name_of(path, root)

    def pictures(self) -> tuple[Path, ...]:
        """The pictures that were attached with no token, which the
        conversation shows in miniature (doc/ACP.md AT16)."""
        return tuple(path for path in self.attached if path.suffix.lower() in PICTURES)

    def shown(self, root: Path, *, pictured: Collection[Path] = ()) -> str:
        """What the conversation shows of the prompt: its words, and a line
        for what was attached with no token in the words, so that nothing
        is sent that is not shown.  The files in PICTURED are shown as
        pictures, and the line does not name them (doc/ACP.md AT16)."""
        unasked = [self.name(path, root) for path in self.attached if path not in pictured]
        unasked += [name_of(path, root) for path in self.files]
        unasked += [f"{selection.lines} of {selection.name}" for selection in self.extra]
        lines: list[str] = []
        if self.restored:
            lines.append(f"Restored: {', '.join(self.restored)}")
        if unasked:
            lines.append(f"Attached: {', '.join(unasked)}")
        if not lines:
            return self.text
        if not self.text.strip():
            return "\n".join(lines)
        return "\n".join([self.text, "", *lines])


def attached_files(text: str, root: Path) -> list[tuple[str, Path]]:
    """The files that the tokens of TEXT name, in order and each once, each
    with its token as it is written: what the previews above the input cell
    show for words that name a file (doc/ACP.md 31.5).  A selection's token
    is not a file's."""
    found: list[tuple[str, Path]] = []
    seen: set[Path] = set()
    for start, end, path in Prompt(text).references(root):
        if not isinstance(path, Path) or path in seen:
            continue  # a selection, or a file listed already
        seen.add(path)
        found.append((text[start:end], path))
    return found


def marked(
    text: str, root: Path, selections: Mapping[str, Selection], commands: Collection[str]
) -> list[tuple[int, int]]:
    """The parts of TEXT that stand for something, which are drawn in a face
    of their own (doc/ACP.md 10.4): a command of the agent's, one of
    COMMANDS, that the text starts with, and each token that names a file
    of the project in ROOT or one of SELECTIONS.  A `/` or an `@` that
    names nothing is sent as words, and is not here.  The tokens are read
    as `Prompt.blocks` reads them, so what is drawn is what is sent."""
    found: list[tuple[int, int]] = []
    command = COMMAND.match(text)
    if command is not None and command.group(1) in commands:
        found.append(command.span())
    found += [(start, end) for start, end, _ in Prompt(text, selections).references(root)]
    return found


def restored_text(names: Sequence[str]) -> str:
    """What an agent is told of files that the user restored.  Restoring a
    file does not change what the agent remembers of it."""
    return (
        "I restored these files to an earlier state, so they no longer hold your changes: "
        f"{', '.join(names)}. Read them again before you change them."
    )


def name_of(path: Path, root: Path) -> str:
    """What PATH is called in a conversation of the project in ROOT."""
    try:
        return path.relative_to(root).as_posix()
    except ValueError:
        return str(path)


def named(name: str) -> str:
    """The token that stands for NAME, which is what `TOKEN` then finds: a
    name with white space in it is between double quotes."""
    return f'@"{name}"' if any(char.isspace() for char in name) else f"@{name}"


def token(path: Path, root: Path) -> str:
    """The token that names the file PATH in a prompt."""
    return named(name_of(path, root))


def _file(root: Path, name: str) -> Path | None:
    """The file that NAME names, or None if no file has that name."""
    path = Path(name).expanduser()
    if not path.is_absolute():
        path = root / path
    try:
        return path if path.is_file() else None
    except OSError:
        return None


def link_block(path: Path, name: str) -> dict[str, Any]:
    """A link to the file PATH, which every agent must accept."""
    return {"type": "resource_link", "uri": path.as_uri(), "name": name}


def file_block(path: Path, name: str, *, images: bool) -> dict[str, Any]:
    """The file PATH as one block: a picture with its bytes, for an agent
    that takes pictures, when it is not too big; otherwise a link, which
    the agent reads itself (doc/ACP.md AT3)."""
    mime = PICTURES.get(path.suffix.lower())
    if images and mime is not None:
        try:
            if path.stat().st_size <= PICTURE_LIMIT:
                data = base64.b64encode(path.read_bytes()).decode("ascii")
                return {"type": "image", "data": data, "mimeType": mime, "uri": path.as_uri()}
        except OSError:
            pass
    return link_block(path, name)


def selection_block(selection: Selection, *, embedded: bool) -> dict[str, Any]:
    """SELECTION as one block: a resource for an agent that takes one, and
    otherwise text, fenced, after a line that names the file and the lines."""
    if embedded:
        return {
            "type": "resource",
            "resource": {"uri": selection.address, "text": selection.text},
        }
    # A fence is longer than any run of its character in what it holds.
    longest = max((len(run) for run in re.findall(r"`+", selection.text)), default=0)
    fence = "`" * max(3, longest + 1)
    body = selection.text if selection.text.endswith("\n") else selection.text + "\n"
    return text_block(f"\n{selection.name}, {selection.lines}:\n{fence}\n{body}{fence}\n")

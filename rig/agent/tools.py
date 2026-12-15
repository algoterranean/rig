"""The tools that an agent has for buffers, and their socket (doc/ACP.md 28).

An agent of an ACP session is told of an MCP server, `rig/agent/mcp.py`,
which it starts.  That program sends each MCP request to the socket that
`Server` serves, with the token of its session.  The socket takes four MCP
requests and nothing else: `initialize`, `ping`, `tools/list` and
`tools/call`.  It is not the engine's own socket, which can evaluate code
(ENGINE 4.1), and no tool here evaluates anything or runs a command.

The tools read and edit the files under the root of the session's project.
For a file that a buffer visits they work on the buffer, so an agent sees
text that is not saved, and its edit is one step in the buffer's undo tree.
"""

from __future__ import annotations

import asyncio
import atexit
import codecs
import contextlib
import json
import os
import re
import secrets
import stat
import sys
import tempfile
import threading
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

import rig
from rig import safeio
from rig.agent import mcp
from rig.text.buffer import decode
from rig.text.undo import invocation

if TYPE_CHECKING:
    from rig.agent.session import Session
    from rig.text.buffer import Buffer

PROGRAM = Path(__file__).with_name("mcp.py")
NAME = "rig"  # of the MCP server, which an agent puts before the name of each tool
# The versions of MCP that are answered as they are asked for, newest first.
VERSIONS = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")
METHOD_NOT_FOUND, INVALID_PARAMS, INTERNAL_ERROR = -32601, -32602, mcp.INTERNAL_ERROR

LINES = 2_000  # of a text that a read gives when it is not told how many
MAX_READ = 400_000  # characters that one read gives
MAX_FILE = 8 * 1024 * 1024  # bytes of a file that no buffer visits

INSTRUCTIONS = (
    "These tools belong to Rig, the editor that the user is working in. The user may have "
    "a file of the project open in Rig with changes that are not saved, and those changes "
    "are not on disk. For a file of the project, use read_buffer in place of your own tool "
    "that reads a file, and edit_buffer in place of your own tool that edits one: you then "
    "see what the user sees, and the user can undo your edit in the editor. Use your own "
    "tools for a path outside the project, to replace a whole file, and to run commands."
)

_PATH = {
    "type": "string",
    "description": "The file: an absolute path, or one relative to the project's root.",
}

TOOLS: list[dict[str, Any]] = [
    {
        "name": "read_buffer",
        "title": "Read a file as Rig holds it",
        "description": (
            "Read a file of the project as the editor holds it. If the user has the file "
            "open with changes that are not saved, this gives the text with those changes, "
            "which your own file-reading tool cannot see. Prefer it to your own tool for "
            "every file of the project. The answer first says whether the file is open and "
            "whether it has unsaved changes, and then gives the text."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": _PATH,
                "line": {
                    "type": "integer",
                    "minimum": 1,
                    "description": "The first line to give, counted from 1. Default: 1.",
                },
                "limit": {
                    "type": "integer",
                    "minimum": 1,
                    "description": f"How many lines to give. Default: {LINES}.",
                },
            },
            "required": ["path"],
        },
        "annotations": {"readOnlyHint": True, "openWorldHint": False},
    },
    {
        "name": "edit_buffer",
        "title": "Edit a file through Rig",
        "description": (
            "Replace text in a file of the project, through the editor. If the user has the "
            "file open, the edit is made in the editor's buffer, where the user sees it at "
            "once and can undo it as one step. Prefer it to your own editing tool for every "
            "file of the project. `old_text` must be in the file exactly once, unless "
            "`replace_all` is true. The edit is saved to disk at once, unless the user's "
            "buffer already had unsaved changes: the answer says which. An empty `old_text` "
            "is accepted only for a file that does not exist or is empty, which is then "
            "made with `new_text` as its text."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": _PATH,
                "old_text": {"type": "string", "description": "The text to replace."},
                "new_text": {"type": "string", "description": "The text to put in its place."},
                "replace_all": {
                    "type": "boolean",
                    "description": "Replace every occurrence of `old_text`. Default: false.",
                },
            },
            "required": ["path", "old_text", "new_text"],
        },
        "annotations": {
            "readOnlyHint": False,
            "destructiveHint": False,
            "idempotentHint": False,
            "openWorldHint": False,
        },
    },
    {
        "name": "unsaved_buffers",
        "title": "List the files with unsaved changes",
        "description": (
            "List the files of the project that the user has open in the editor with "
            "changes that are not saved. For each of them the file on disk is older than "
            "what the user sees, and read_buffer gives the newer text."
        ),
        "inputSchema": {"type": "object", "properties": {}},
        "annotations": {"readOnlyHint": True, "openWorldHint": False},
    },
    {
        "name": "diagnostics",
        "title": "What the language servers say of a file",
        "description": (
            "Give the errors and warnings that the editor's language servers report for a "
            "file of the project that is open in the editor, each with its line. They are "
            "for the text as the editor holds it, and they follow an edit after a moment."
        ),
        "inputSchema": {"type": "object", "properties": {"path": _PATH}, "required": ["path"]},
        "annotations": {"readOnlyHint": True, "openWorldHint": False},
    },
]

OWN_TOOLS = "Use your own tools for it."

# Held while a file that no buffer visits is read, changed and written.  Two
# agents may edit one file at once, each in a worker thread, and the second
# must read what the first wrote.
_REWRITING = threading.Lock()


class Refused(Exception):
    """A tool cannot do what it was asked, with a sentence for the agent."""


class _NoMethod(Exception):
    """A request names a method, or a tool, that is not offered."""


def command(python: str | None = None) -> list[str]:
    """The command that starts the program: the engine's own Python, which
    looks at neither the environment nor the user's packages, and the file."""
    return [python or sys.executable, "-I", str(PROGRAM)]


def entry(socket_path: Path, token: str, python: str | None = None) -> dict[str, Any]:
    """The server as `session/new` names it (doc/ACP.md 28.2)."""
    argv = command(python)
    return {
        "name": NAME,
        "command": argv[0],
        "args": argv[1:],
        "env": [
            {"name": mcp.SOCKET, "value": str(socket_path)},
            {"name": mcp.TOKEN, "value": token},
        ],
    }


# -- the text of an answer ----------------------------------------------------------------


def said(*texts: str, error: bool = False) -> dict[str, Any]:
    """The result of a tool call that gives TEXTS, each as a block."""
    return {"content": [{"type": "text", "text": text} for text in texts], "isError": error}


def pieces(text: str) -> list[str]:
    """The lines of TEXT, each with its end."""
    return re.findall(r"[^\n]*\n|[^\n]+", text)


def selected(name: str, state: str, text: str, line: int, limit: int) -> dict[str, Any]:
    """The answer to a read of the file NAME, whose text is TEXT: LIMIT
    lines from LINE, and at most `MAX_READ` characters.  STATE says where
    the text is from."""
    rows = pieces(text)
    if not rows:
        return said(f"{name}: {state}. It has no text.")
    if line > len(rows):
        raise Refused(f"{name} has {len(rows)} lines, so it has no line {line}.")
    chosen: list[str] = []
    size = 0
    for row in rows[line - 1 : line - 1 + limit]:
        if chosen and size + len(row) > MAX_READ:
            break
        chosen.append(row)
        size += len(row)
    given = "".join(chosen)
    last = line + len(chosen) - 1
    note = f"{name}: {state}. Lines {line} to {last} of {len(rows)} follow."
    if len(given) > MAX_READ:
        given = given[:MAX_READ]
        note += f" Line {last} is longer than {MAX_READ} characters and is cut."
    if last < len(rows):
        note += f" Ask for the next with `line`: {last + 1}."
    return said(note, given)


def occurrences(name: str, text: str, old: str, replace_all: bool) -> list[int]:
    """Where OLD starts in TEXT, which is the text of the file NAME: one
    place, or every place with REPLACE_ALL.  Raises `Refused` otherwise."""
    if not old:
        if text:
            raise Refused(
                f"`old_text` is empty and {name} has text. An empty `old_text` makes a file "
                "that does not exist or is empty. Give the text to replace."
            )
        return [0]
    found: list[int] = []
    start = text.find(old)
    while start >= 0:
        found.append(start)
        start = text.find(old, start + len(old))
    if not found:
        raise Refused(
            f"`old_text` was not found in {name}. Read the file again with read_buffer: "
            "the text must match exactly, with its spaces and line ends."
        )
    if len(found) > 1 and not replace_all:
        raise Refused(
            f"`old_text` was found {len(found)} times in {name}. Give more of the text "
            "around the place, or set `replace_all` to replace every one."
        )
    return found


def _line_ends(text: str) -> str:
    """TEXT with the line ends that a buffer holds."""
    return text.replace("\r\n", "\n").replace("\r", "\n")


# -- a file that no buffer visits ----------------------------------------------------------


def _read_file(path: Path, name: str) -> tuple[str, str, bool, str] | None:
    """What the file at PATH holds: (text, encoding, byte order mark, line
    end).  None if no file is there.  Runs in a worker thread."""
    try:
        data = safeio.read_regular(path, MAX_FILE + 1)
    except FileNotFoundError:
        return None
    except OSError as exc:
        what = "a directory" if path.is_dir() else f"not a file that can be read ({exc.strerror})"
        raise Refused(f"{name} is {what}.") from None
    if len(data) > MAX_FILE:
        raise Refused(f"{name} is larger than {MAX_FILE >> 20} MiB. {OWN_TOOLS}")
    if b"\0" in data:
        raise Refused(f"{name} is not a text file. {OWN_TOOLS}")
    text, encoding, bom, newline, _ = decode(data)
    return text, encoding, bom, newline


def _write_file(path: Path, data: bytes) -> None:
    """Write DATA to PATH as `Buffer.save` does: to a temporary file in the
    same directory, which is renamed over the target."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        with contextlib.suppress(OSError):
            os.chmod(tmp, stat.S_IMODE(path.stat().st_mode))
        os.replace(tmp, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise


def _rewrite(path: Path, name: str, old: str, new: str, replace_all: bool) -> tuple[int, bool]:
    """Replace OLD with NEW in the file at PATH, and give the number of
    places and whether the file was made.  Runs in a worker thread."""
    with _REWRITING:
        held = _read_file(path, name)
        if held is None and old:
            raise Refused(
                f"{name} does not exist. To make it, call edit_buffer with an empty `old_text`."
            )
        text, encoding, bom, newline = held if held is not None else ("", "utf-8", False, "\n")
        places = occurrences(name, text, old, replace_all)
        for start in reversed(places):
            text = text[:start] + new + text[start + len(old) :]
        if newline != "\n":
            text = text.replace("\n", newline)
        data = text.encode(encoding, errors="surrogateescape")
        try:
            _write_file(path, codecs.BOM_UTF8 + data if bom else data)
        except OSError as exc:
            raise Refused(f"{name} could not be written: {exc.strerror or exc}.") from None
        return len(places), held is None


# -- the tools ------------------------------------------------------------------------------


def _text(arguments: Mapping[str, Any], key: str) -> str:
    value = arguments.get(key)
    if not isinstance(value, str):
        raise Refused(f"`{key}` must be a string.")
    return value


def _count(arguments: Mapping[str, Any], key: str, default: int) -> int:
    value = arguments.get(key, default)
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise Refused(f"`{key}` must be a whole number, 1 or more.")
    return value


def place(session: Session, arguments: Mapping[str, Any]) -> tuple[Path, str]:
    """The file that `path` of ARGUMENTS names, and what an answer calls
    it: its path from the root of SESSION's project.  The path is resolved
    with its symbolic links first.  One outside the root is refused."""
    given = _text(arguments, "path")
    if not given.strip():
        raise Refused("`path` must name a file.")
    root = session.root.resolve()
    file = Path(given).expanduser()
    resolved = (file if file.is_absolute() else root / file).resolve()
    if resolved == root or not resolved.is_relative_to(root):
        raise Refused(
            f"{given} is not a file of the project, whose root is {root}. Rig's tools work "
            f"on the files of the project only. {OWN_TOOLS}"
        )
    return resolved, resolved.relative_to(root).as_posix()


def _buffer(session: Session, path: Path, name: str) -> Buffer | None:
    """The buffer that holds the text of the file at PATH, or None if no
    buffer visits it.  A buffer that shows the file and does not hold its
    text is refused."""
    buffer = session.editor.buffers.find_file(path)
    if buffer is None:
        return None
    if buffer.media is not None or buffer.format is not None:
        raise Refused(
            f"Rig shows {name} and does not hold it as text, so these tools cannot work on "
            f"it. {OWN_TOOLS}"
        )
    return buffer


async def _fresh(session: Session, path: Path, name: str) -> Buffer | None:
    """`_buffer`, after a buffer with nothing unsaved was brought up to
    date with its file (`rig/disk.py`)."""
    buffer = _buffer(session, path, name)
    disk = session.editor.disk
    if buffer is None or buffer.modified or disk is None:
        return buffer
    await disk.check([buffer])
    return _buffer(session, path, name)  # it may have been killed meanwhile


async def read_buffer(session: Session, arguments: Mapping[str, Any]) -> dict[str, Any]:
    path, name = place(session, arguments)
    line = _count(arguments, "line", 1)
    limit = _count(arguments, "limit", LINES)
    buffer = await _fresh(session, path, name)
    if buffer is not None:
        state = "open in Rig, with "
        state += "changes that are not saved" if buffer.modified else "nothing unsaved"
        if buffer.changed_on_disk():
            state += ", and the file on disk differs from what Rig last read"
        return selected(name, state, buffer.store.snapshot(), line, limit)
    held = await session.editor.in_thread(_read_file, path, name)
    if held is None:
        raise Refused(f"{name} does not exist.")
    return selected(name, "not open in Rig, so this is the file on disk", held[0], line, limit)


def _times(count: int) -> str:
    return "1 place" if count == 1 else f"{count} places"


async def edit_buffer(session: Session, arguments: Mapping[str, Any]) -> dict[str, Any]:
    from rig import filetree

    path, name = place(session, arguments)
    old = _line_ends(_text(arguments, "old_text"))
    new = _line_ends(_text(arguments, "new_text"))
    replace_all = arguments.get("replace_all") is True
    if old == new:
        raise Refused("`old_text` and `new_text` are the same, so there is nothing to change.")
    editor = session.editor
    buffer = await _fresh(session, path, name)
    if buffer is None:
        count, made = await editor.in_thread(_rewrite, path, name, old, new, replace_all)
        # A buffer that was opened meanwhile is brought up to date too.
        filetree.changed(editor)
        if made:
            return said(f"{name} was made. It is on disk.")
        return said(f"Replaced {_times(count)} in {name}. The file is not open in Rig.")
    if buffer.read_only:
        raise Refused(f"{name} is read-only in Rig, so it was not changed.")
    unsaved = buffer.modified
    if not unsaved and buffer.changed_on_disk():
        # With `auto_revert` off the buffer is older than the file, and
        # saving it would write over what another program wrote.
        raise Refused(
            f"{name} changed on disk and Rig has not read it again, so the edit was not "
            f"made. {OWN_TOOLS}"
        )
    places = occurrences(name, buffer.store.snapshot(), old, replace_all)
    # No command is running for this edit, so it is an undo step of its own.
    token = invocation.set(None)
    try:
        with buffer.undo.group():
            for start in reversed(places):  # from the end: positions hold
                buffer.replace(start, start + len(old), new)
    finally:
        invocation.reset(token)
    done = f"Replaced {_times(len(places))} in {name}, in Rig's buffer."
    if unsaved:
        editor.update_frames()
        return said(
            f"{done} The buffer already had changes of the user's that are not saved, so "
            "it was not saved: the edit is not on disk, and your own tools and the commands "
            "that you run do not see it. read_buffer gives the text with the edit."
        )
    try:
        buffer.save()
    except OSError as exc:
        editor.update_frames()
        return said(
            f"{done} The buffer could not be saved ({exc.strerror or exc}), so the edit is "
            "not on disk. read_buffer gives the text with the edit."
        )
    filetree.changed(editor, buffers=False)
    return said(f"{done} The buffer was saved, so the edit is on disk.")


async def unsaved_buffers(session: Session, arguments: Mapping[str, Any]) -> dict[str, Any]:
    root = session.root.resolve()
    names = sorted(
        buffer.file.relative_to(root).as_posix()
        # Every buffer, and not the project's alone: the files of a worktree that
        # was made a project are that project's buffers (doc/ACP.md 29.6).  Not
        # one that was made for a moment's use, such as a side of a diff.
        for buffer in session.editor.buffers
        if buffer.file is not None
        and buffer.modified
        and not buffer.locals.get("unlisted")
        and buffer.file.is_relative_to(root)
    )
    if not names:
        return said("No file of the project has unsaved changes in Rig.")
    return said(
        "These files have changes in Rig that are not saved. read_buffer gives their text:",
        "\n".join(names),
    )


SEVERITIES = {1: "error", 2: "warning", 3: "information", 4: "hint"}


async def diagnostics(session: Session, arguments: Mapping[str, Any]) -> dict[str, Any]:
    from rig.lsp import diagnostics as found

    path, name = place(session, arguments)
    buffer = _buffer(session, path, name)
    if buffer is None:
        return said(f"{name} is not open in Rig, so no language server has looked at it.")
    rows = [
        f"line {buffer.line_of(pos)}: {SEVERITIES.get(item.severity, 'note')}: {item.summary}"
        for pos, item in found.places(buffer)
    ]
    if not rows:
        return said(f"No language server reports anything for {name}.")
    return said(f"The language servers report this for {name}:", "\n".join(rows))


Tool = Callable[["Session", Mapping[str, Any]], Any]
CALLS: dict[str, Tool] = {
    "read_buffer": read_buffer,
    "edit_buffer": edit_buffer,
    "unsaved_buffers": unsaved_buffers,
    "diagnostics": diagnostics,
}


# -- MCP ------------------------------------------------------------------------------------


def _table(value: Any) -> dict[str, Any]:
    return cast("dict[str, Any]", value) if isinstance(value, dict) else {}


def initialized(params: Mapping[str, Any]) -> dict[str, Any]:
    """The answer to `initialize`: the version that was asked for if it is
    one of `VERSIONS`, and the newest of them otherwise."""
    asked = params.get("protocolVersion")
    return {
        "protocolVersion": asked if asked in VERSIONS else VERSIONS[0],
        "capabilities": {"tools": {}},
        "serverInfo": {"name": NAME, "title": "Rig", "version": rig.__version__},
        "instructions": INSTRUCTIONS,
    }


async def call(session: Session, params: Mapping[str, Any]) -> dict[str, Any]:
    """The result of `tools/call`.  A tool that cannot do what it was asked
    gives a result that is an error, with a sentence for the agent."""
    tool = CALLS.get(params.get("name", ""))
    if tool is None:
        raise _NoMethod(f"Rig has no tool {params.get('name')!r}")
    try:
        return await tool(session, _table(params.get("arguments")))
    except Refused as exc:
        return said(str(exc), error=True)
    except OSError as exc:
        return said(f"Rig could not do this: {exc.strerror or exc}.", error=True)


async def respond(session: Session, request: Mapping[str, Any]) -> dict[str, Any]:
    """The answer to REQUEST, which is an MCP request of the agent of SESSION."""
    ident, method = request.get("id"), request.get("method")
    params = _table(request.get("params"))

    def error(code: int, text: str) -> dict[str, Any]:
        return {"jsonrpc": "2.0", "id": ident, "error": {"code": code, "message": text}}

    try:
        if method == "initialize":
            result = initialized(params)
        elif method == "ping":
            result = {}
        elif method == "tools/list":
            # The agent has started the server and offers its tools (28.6).
            session.has_tools = True
            # The connections panel says so (doc/WORKSPACE.md 5.6).
            for frame in getattr(getattr(session, "editor", None), "frames", {}).values():
                frame.schedule_update()
            result = {"tools": TOOLS}
        elif method == "tools/call":
            result = await call(session, params)
        else:
            return error(METHOD_NOT_FOUND, f"Rig's server has no method {method!r}")
    except _NoMethod as exc:
        return error(INVALID_PARAMS, str(exc))
    except Exception as exc:  # noqa: BLE001 - the agent gets an answer whatever fails
        return error(INTERNAL_ERROR, f"Rig failed: {exc!r}")
    return {"jsonrpc": "2.0", "id": ident, "result": result}


# -- the socket -----------------------------------------------------------------------------


class Server:
    """The socket that the agents' MCP servers send their requests to, and
    the sessions that may."""

    def __init__(self) -> None:
        self.sessions: dict[str, Any] = {}  # by token
        self.path: Path | None = None
        # Called with a session and the method of each request of its agent's.
        self.asked: Callable[[Any, str], Any] | None = None
        self._server: asyncio.Server | None = None

    def add(self, session: Any) -> str:
        """The token of SESSION: 16 random bytes, as text.  A session keeps
        its token while it lives, and those that have ended lose theirs."""
        for token, found in list(self.sessions.items()):
            if found is session:
                return token
            if found.state == "ended":
                del self.sessions[token]
        token = secrets.token_hex(16)
        self.sessions[token] = session
        return token

    def remove(self, session: Any) -> None:
        for token, found in list(self.sessions.items()):
            if found is session:
                del self.sessions[token]

    async def answer(self, line: bytes) -> bytes | None:
        """The line that answers LINE, which the program sent.  None if
        LINE is not a request of a session that lives: it is then dropped,
        and nothing is answered."""
        try:
            sent = json.loads(line)
        except ValueError:
            return None
        token: Any = _table(sent).get("token")
        request: Any = _table(sent).get("request")
        session = self.sessions.get(token) if isinstance(token, str) else None
        if session is None or not session.alive or not isinstance(request, dict):
            return None
        request = cast("dict[str, Any]", request)
        if self.asked is not None:
            self.asked(session, str(request.get("method")))
        return json.dumps(await respond(session, request)).encode() + b"\n"

    async def start(self, path: Path) -> None:
        """Serve the socket at PATH, on the loop that is running.  Nothing
        is done if it is served already."""
        if self._server is not None:
            return
        with contextlib.suppress(OSError):
            path.unlink()  # of a process that had this number before
        self._server = await asyncio.start_unix_server(self._serve, path=str(path), limit=mcp.MOST)
        # The directory is the user's alone already (`paths.runtime_dir`).
        path.chmod(0o600)
        self.path = path
        atexit.register(self.close)

    def close(self) -> None:
        if self._server is not None:
            # At the end of the process the loop is closed already.
            with contextlib.suppress(RuntimeError):
                self._server.close()
            self._server = None
        if self.path is not None:
            with contextlib.suppress(OSError):
                self.path.unlink()
        self.path = None

    async def _serve(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            line = await asyncio.wait_for(reader.readline(), mcp.LIMIT)
            reply = await self.answer(line)
            if reply is not None:
                writer.write(reply)
                await writer.drain()
        except TimeoutError, OSError, ValueError:
            pass  # a line that is too long, or a program that went away
        finally:
            writer.close()

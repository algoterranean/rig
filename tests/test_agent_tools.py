"""The buffer tools that an agent has over MCP (doc/ACP.md 28): the program
that the agent starts, the socket, and each tool, under `HeadlessUI` with the
scripted agent.  The scripted agent starts no MCP server, so a test sends
the requests that an agent's server would send."""

from __future__ import annotations

import json
import os
import subprocess
import threading
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from test_agent import (
    NOTES,
    QUESTION,
    WORKBENCH,
    S,
    make_project,
    open_notes,
    prepare,
    prompts,
    recorded,
    send,
    start,
    text,
    type_in_notes,
    until,
    value,
    wait_for,
)

from rig.agent import connections, mcp, tools
from rig.testing import running_engine
from rig.testing.headless import HeadlessUI


@pytest.fixture
def engine(tmp_path: Path) -> Iterator[Any]:
    env = {"RIG_DATA_DIR": str(tmp_path / "data"), "SHELL": "/bin/sh"}
    with running_engine(env=env) as path:
        yield path


@pytest.fixture
def project(tmp_path: Path) -> Path:
    return make_project(tmp_path, "alpha")


@pytest.fixture
def ui(engine: Any, project: Path) -> Iterator[HeadlessUI]:
    with HeadlessUI(engine, rows=24, cols=90, attach=WORKBENCH) as session:
        prepare(session)
        session.eval("from rig.agent import tools as _tools")
        session.call("project.add", str(project))
        yield session


def server_of(ui: HeadlessUI) -> dict[str, Any]:
    """Rig's server as the agent of the newest session was told of it."""
    return value(ui, f"_tools.entry(_agent.tool_server().path, _agent.tool_server().add({S}))")


def reach(ui: HeadlessUI) -> tuple[str, str]:
    """The socket and the token that the agent's server was given."""
    env = {item["name"]: item["value"] for item in server_of(ui)["env"]}
    return env[mcp.SOCKET], env[mcp.TOKEN]


def ask(ui: HeadlessUI, method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
    """What the socket answers to a request, as the program sends it."""
    path, token = reach(ui)
    request = {"jsonrpc": "2.0", "id": 7, "method": method, "params": params or {}}
    reply = mcp.answer(path, token, request)
    ui.idle()
    return reply


def call(ui: HeadlessUI, name: str, **arguments: Any) -> tuple[bool, list[str]]:
    """Whether a call of the tool NAME is an error, and the texts that it gives."""
    reply = ask(ui, "tools/call", {"name": name, "arguments": arguments})
    result = reply["result"]
    return result["isError"], [block["text"] for block in result["content"]]


# -- the program and the pure parts -----------------------------------------------------------


def test_the_program_passes_on_requests_only() -> None:
    assert mcp.request_of(b'{"jsonrpc": "2.0", "id": 1, "method": "ping"}\n') == {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "ping",
    }
    # A notification, an answer, and what is not a message.
    assert mcp.request_of(b'{"jsonrpc": "2.0", "method": "notifications/initialized"}') is None
    assert mcp.request_of(b'{"jsonrpc": "2.0", "id": 1, "result": {}}') is None
    assert mcp.request_of(b"[1, 2]") is None
    assert mcp.request_of(b"not json") is None
    assert mcp.request_of(b"\n") is None


def test_the_program_answers_itself_when_rig_cannot_be_reached(tmp_path: Path) -> None:
    request: dict[str, object] = {"jsonrpc": "2.0", "id": "a", "method": "tools/list"}
    for path in ("", str(tmp_path / "no.sock")):
        reply = mcp.answer(path, "token", request)
        assert reply["id"] == "a"
        assert reply["error"]["code"] == mcp.INTERNAL_ERROR  # type: ignore[index]
    # The program itself, with no socket: a request is answered, and a
    # notification is not.
    lines = (
        b'{"jsonrpc": "2.0", "method": "notifications/initialized"}\n'
        b'{"jsonrpc": "2.0", "id": 3, "method": "tools/list"}\n'
    )
    env = {name: value for name, value in os.environ.items() if name != mcp.SOCKET}
    done = subprocess.run(
        tools.command(), input=lines, capture_output=True, env=env, timeout=30, check=True
    )
    (answer,) = [json.loads(line) for line in done.stdout.splitlines()]
    assert (answer["id"], answer["error"]["code"]) == (3, mcp.INTERNAL_ERROR)


def test_the_entry_names_the_program_the_socket_and_the_token() -> None:
    entry = tools.entry(Path("/run/rig/agent-mcp-1.sock"), "abc", python="/usr/bin/python3")
    assert entry == {
        "name": "rig",
        "command": "/usr/bin/python3",
        "args": ["-I", str(tools.PROGRAM)],
        "env": [
            {"name": "RIG_MCP_SOCKET", "value": "/run/rig/agent-mcp-1.sock"},
            {"name": "RIG_MCP_TOKEN", "value": "abc"},
        ],
    }
    assert tools.PROGRAM.is_file()
    # The program imports nothing of Rig's, which would be the whole editor.
    assert "rig" not in [
        line.split()[1].split(".")[0]
        for line in tools.PROGRAM.read_text().splitlines()
        if line.startswith(("import ", "from "))
    ]


def test_initialize_answers_with_a_version_that_it_has() -> None:
    assert tools.initialized({"protocolVersion": "2025-03-26"})["protocolVersion"] == "2025-03-26"
    assert tools.initialized({"protocolVersion": "2031-01-01"})["protocolVersion"] == "2025-11-25"
    found = tools.initialized({})
    assert found["capabilities"] == {"tools": {}}
    assert found["serverInfo"]["name"] == "rig"
    assert "read_buffer" in found["instructions"]


def test_a_read_gives_the_lines_that_were_asked_for() -> None:
    text = "".join(f"line {n}\n" for n in range(1, 6))
    result = tools.selected("a.txt", "open", text, 2, 2)
    assert [block["text"] for block in result["content"]] == [
        "a.txt: open. Lines 2 to 3 of 5 follow. Ask for the next with `line`: 4.",
        "line 2\nline 3\n",
    ]
    # The last line may have no end, and a text may have no lines.
    assert tools.selected("a.txt", "open", "one\ntwo", 2, 9)["content"][1]["text"] == "two"
    assert tools.selected("a.txt", "open", "", 1, 9)["content"] == [
        {"type": "text", "text": "a.txt: open. It has no text."}
    ]
    with pytest.raises(tools.Refused, match="has 2 lines, so it has no line 3"):
        tools.selected("a.txt", "open", "one\ntwo", 3, 1)


def test_a_read_gives_no_more_than_its_limit_of_characters(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(tools, "MAX_READ", 10)
    result = tools.selected("a.txt", "open", "12345\n12345\n12345\n", 1, 9)
    assert result["content"][1]["text"] == "12345\n"
    assert (
        "Lines 1 to 1 of 3 follow. Ask for the next with `line`: 2."
        in (result["content"][0]["text"])
    )
    # One line that is longer than the limit is cut, and the note says so.
    result = tools.selected("a.txt", "open", "x" * 25 + "\n", 1, 9)
    assert result["content"][1]["text"] == "x" * 10
    assert "Line 1 is longer than 10 characters and is cut." in result["content"][0]["text"]


def test_a_file_that_no_buffer_visits_keeps_its_line_ends_and_its_mark(tmp_path: Path) -> None:
    file = tmp_path / "dos.txt"
    file.write_bytes(b"\xef\xbb\xbfone\r\ntwo\r\none\r\n")
    assert tools._rewrite(file, "dos.txt", "one\n", "1\n", True) == (2, False)  # pyright: ignore[reportPrivateUsage]
    assert file.read_bytes() == b"\xef\xbb\xbf1\r\ntwo\r\n1\r\n"
    assert [path.name for path in tmp_path.iterdir()] == ["dos.txt"]  # no temporary file is left
    with pytest.raises(tools.Refused, match="found 2 times"):
        tools._rewrite(file, "dos.txt", "1", "one", False)  # pyright: ignore[reportPrivateUsage]
    (tmp_path / "data.bin").write_bytes(b"a\0b")
    with pytest.raises(tools.Refused, match="not a text file"):
        tools._rewrite(tmp_path / "data.bin", "data.bin", "a", "b", False)  # pyright: ignore[reportPrivateUsage]


def test_two_edits_of_one_file_at_once_are_both_made(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    file = tmp_path / "both.txt"
    file.write_text("one two\n")
    write = tools._write_file  # pyright: ignore[reportPrivateUsage]

    def slow(path: Path, data: bytes) -> None:
        time.sleep(0.2)  # the other edit has read the file by now, if it can
        write(path, data)

    monkeypatch.setattr(tools, "_write_file", slow)
    edits = [
        threading.Thread(target=tools._rewrite, args=(file, "both.txt", old, new, False))  # pyright: ignore[reportPrivateUsage]
        for old, new in (("one", "1"), ("two", "2"))
    ]
    for edit in edits:
        edit.start()
    for edit in edits:
        edit.join()
    assert file.read_text() == "1 2\n"


# -- the tools, in a running engine -----------------------------------------------------------


def test_a_read_gives_text_that_is_not_saved(ui: HeadlessUI, project: Path) -> None:
    type_in_notes(ui, project)
    start(ui, project)
    assert call(ui, "read_buffer", path="notes.txt") == (
        False,
        [
            "notes.txt: open in Rig, with changes that are not saved. Lines 1 to 1 of 1 follow.",
            "new hello\n",
        ],
    )
    assert (project / "notes.txt").read_text() == "hello\n"
    # An absolute path names the same file.
    assert call(ui, "read_buffer", path=str(project / "notes.txt"))[1][1] == "new hello\n"
    assert call(ui, "unsaved_buffers") == (
        False,
        [
            "These files have changes in Rig that are not saved. read_buffer gives their text:",
            "notes.txt",
        ],
    )


def test_a_read_of_a_file_that_is_not_open_gives_the_file(ui: HeadlessUI, project: Path) -> None:
    start(ui, project)
    (project / "src").mkdir()
    (project / "src" / "five.txt").write_text("".join(f"line {n}\n" for n in range(1, 6)))
    assert call(ui, "read_buffer", path="src/five.txt", line=4, limit=5) == (
        False,
        [
            "src/five.txt: not open in Rig, so this is the file on disk. Lines 4 to 5 of 5 follow.",
            "line 4\nline 5\n",
        ],
    )
    assert value(ui, "[b.name for b in ed.buffers if b.file is not None]") == []
    assert call(ui, "read_buffer", path="src/none.txt") == (True, ["src/none.txt does not exist."])
    assert call(ui, "read_buffer", path="src") == (True, ["src is a directory."])
    assert call(ui, "read_buffer", path="notes.txt", line=0)[0] is True
    assert call(ui, "unsaved_buffers") == (
        False,
        ["No file of the project has unsaved changes in Rig."],
    )
    assert call(ui, "diagnostics", path="notes.txt") == (
        False,
        ["notes.txt is not open in Rig, so no language server has looked at it."],
    )


def test_a_read_of_a_saved_buffer_is_never_older_than_the_file(
    ui: HeadlessUI, project: Path
) -> None:
    open_notes(ui, project)
    start(ui, project)
    ui.eval(f"_notes = {str(project / 'notes.txt')!r}")
    # The agent's own tool, or any other program, has written the file.
    (project / "notes.txt").write_text("written by another program\n")
    assert call(ui, "read_buffer", path="notes.txt") == (
        False,
        [
            "notes.txt: open in Rig, with nothing unsaved. Lines 1 to 1 of 1 follow.",
            "written by another program\n",
        ],
    )
    assert value(ui, f"{NOTES}.text") == "written by another program\n"
    assert call(ui, "diagnostics", path="notes.txt") == (
        False,
        ["No language server reports anything for notes.txt."],
    )
    # What a language server says is given with the line that it is on, from 1.
    ui.eval(
        "from rig.lsp import diagnostics as _d\n"
        f"_b = {NOTES}; _b.insert(len(_b), 'second line\\n'); _b.locals[_d.MARKED] = True\n"
        "_b.layer(_d.LAYER).add(0, 7, diagnostic=_d.Diagnostic({}, _d.ERROR, 'bad word', 'kit'))\n"
        "_b.layer(_d.LAYER).add(27, 33, diagnostic=_d.Diagnostic({}, _d.WARNING, 'odd', 'kit'))"
    )
    assert call(ui, "diagnostics", path="notes.txt") == (
        False,
        [
            "The language servers report this for notes.txt:",
            "line 1: error: bad word  (kit)\nline 2: warning: odd  (kit)",
        ],
    )


def test_an_edit_of_a_saved_buffer_is_one_undo_step_and_is_saved(
    ui: HeadlessUI, project: Path
) -> None:
    (project / "notes.txt").write_text("hello and hello\n")
    open_notes(ui, project)
    start(ui, project)
    ui.eval(f"_notes = {str(project / 'notes.txt')!r}")
    assert call(ui, "edit_buffer", path="notes.txt", old_text="hello", new_text="bye") == (
        True,
        [
            "`old_text` was found 2 times in notes.txt. Give more of the text around the "
            "place, or set `replace_all` to replace every one."
        ],
    )
    assert call(
        ui, "edit_buffer", path="notes.txt", old_text="hello", new_text="bye", replace_all=True
    ) == (
        False,
        [
            "Replaced 2 places in notes.txt, in Rig's buffer. "
            "The buffer was saved, so the edit is on disk."
        ],
    )
    assert value(ui, f"({NOTES}.text, {NOTES}.modified)") == ("bye and bye\n", False)
    assert (project / "notes.txt").read_text() == "bye and bye\n"
    # A look at the disk finds nothing to read: the buffer wrote the file.
    assert value(ui, f"{NOTES}.changed_on_disk()") is False
    # One undo takes the whole edit back, and nothing else.
    ui.eval(f"{NOTES}.undo.undo()")
    assert value(ui, f"({NOTES}.text, {NOTES}.undo.can_undo)") == ("hello and hello\n", False)


def test_an_edit_of_a_buffer_with_unsaved_text_is_not_saved(ui: HeadlessUI, project: Path) -> None:
    type_in_notes(ui, project)
    start(ui, project)
    error, said = call(ui, "edit_buffer", path="notes.txt", old_text="new hello", new_text="bye")
    assert error is False
    assert said[0].startswith(
        "Replaced 1 place in notes.txt, in Rig's buffer. The buffer already had changes of "
        "the user's that are not saved, so it was not saved: the edit is not on disk"
    )
    assert value(ui, f"({NOTES}.text, {NOTES}.modified)") == ("bye\n", True)
    assert (project / "notes.txt").read_text() == "hello\n"
    # The user's own change is a step of its own.
    ui.eval(f"{NOTES}.undo.undo()")
    assert value(ui, f"{NOTES}.text") == "new hello\n"
    # Text that is not there is not replaced.
    error, said = call(ui, "edit_buffer", path="notes.txt", old_text="absent", new_text="x")
    assert error is True and said[0].startswith("`old_text` was not found in notes.txt.")
    ui.eval(f"{NOTES}.read_only = True")
    assert call(ui, "edit_buffer", path="notes.txt", old_text="new", new_text="x") == (
        True,
        ["notes.txt is read-only in Rig, so it was not changed."],
    )


def test_an_edit_of_a_file_that_is_not_open_writes_the_file(ui: HeadlessUI, project: Path) -> None:
    start(ui, project)
    assert call(ui, "edit_buffer", path="notes.txt", old_text="hello", new_text="bye") == (
        False,
        ["Replaced 1 place in notes.txt. The file is not open in Rig."],
    )
    assert (project / "notes.txt").read_text() == "bye\n"
    assert value(ui, "[b.name for b in ed.buffers if b.file is not None]") == []
    # A file that is not there is made by an empty `old_text`, and by nothing else.
    error, said = call(ui, "edit_buffer", path="new/made.txt", old_text="x", new_text="y")
    assert error is True and said[0].startswith("new/made.txt does not exist.")
    assert call(ui, "edit_buffer", path="new/made.txt", old_text="", new_text="one\n") == (
        False,
        ["new/made.txt was made. It is on disk."],
    )
    assert (project / "new" / "made.txt").read_text() == "one\n"
    error, said = call(ui, "edit_buffer", path="new/made.txt", old_text="", new_text="two\n")
    assert error is True and said[0].startswith("`old_text` is empty and new/made.txt has text.")
    assert (project / "new" / "made.txt").read_text() == "one\n"


def test_a_path_outside_the_project_is_refused(
    ui: HeadlessUI, project: Path, tmp_path: Path
) -> None:
    start(ui, project)
    outside = tmp_path / "outside.txt"
    outside.write_text("secret\n")
    (project / "link.txt").symlink_to(outside)
    for path in (str(outside), "../outside.txt", "link.txt", ".", ""):
        for name, more in (
            ("read_buffer", {}),
            ("edit_buffer", {"old_text": "secret", "new_text": "x"}),
            ("diagnostics", {}),
        ):
            error, said = call(ui, name, path=path, **more)
            assert error is True, (name, path)
            assert "secret" not in said[0]
    assert outside.read_text() == "secret\n"
    error, said = call(ui, "read_buffer", path=str(outside))
    assert said[0].startswith(f"{outside} is not a file of the project, whose root is {project}.")


def test_the_socket_answers_a_session_that_lives_and_nothing_else(
    ui: HeadlessUI, project: Path
) -> None:
    start(ui, project)
    path, token = reach(ui)
    request: dict[str, object] = {"jsonrpc": "2.0", "id": 1, "method": "ping"}
    assert mcp.answer(path, token, request) == {"jsonrpc": "2.0", "id": 1, "result": {}}
    # A wrong token gets no answer, so the program says that Rig did not answer.
    wrong = json.dumps({"token": "0" * 32, "request": request}).encode() + b"\n"
    assert mcp.exchange(path, wrong) == b""
    assert mcp.answer(path, "0" * 32, request)["error"]["message"].startswith(  # type: ignore[index]
        "Rig did not answer"
    )
    assert mcp.exchange(path, b"not json\n") == b""
    # It has four methods and four tools, and it evaluates nothing.
    assert ask(ui, "rig/eval", {"code": "1"})["error"]["code"] == tools.METHOD_NOT_FOUND
    assert ask(ui, "resources/list")["error"]["code"] == tools.METHOD_NOT_FOUND
    assert ask(ui, "tools/call", {"name": "eval"})["error"]["code"] == tools.INVALID_PARAMS
    assert [tool["name"] for tool in ask(ui, "tools/list")["result"]["tools"]] == [
        "read_buffer",
        "edit_buffer",
        "unsaved_buffers",
        "diagnostics",
    ]
    # A session that has ended is answered no more.
    ui.eval(f"_gone = {S}; _gone.close()")
    until(ui, lambda: value(ui, "_gone.state") == "ended")
    assert "error" in mcp.answer(path, token, request)


def test_an_agent_that_starts_the_server_has_the_tools_and_is_not_asked(
    ui: HeadlessUI, project: Path, tmp_path: Path
) -> None:
    record = tmp_path / "record"
    type_in_notes(ui, project)
    # The scripted agent starts the program that it is told of, as a vendor's does.
    start(ui, project, "tools", record=record)
    new = next(m for m in recorded(record) if m.get("method") == "session/new")
    assert new["params"]["mcpServers"] == [server_of(ui)]
    assert value(ui, f"{S}.has_tools") is True
    # The agent reads the unsaved text itself, so a prompt is sent with no question.
    send(ui, "one")
    until(ui, lambda: len(prompts(record)) == 1)
    wait_for(ui, "idle")
    assert value(ui, f"{NOTES}.modified") is True
    # A call goes from the agent to the program, to the socket, and to the buffer.
    arguments = json.dumps({"path": "notes.txt", "old_text": "hello", "new_text": "bye"})
    ui.eval(f"{S}.send({'call edit_buffer ' + arguments!r})")
    wait_for(ui, "idle")
    assert value(ui, f"{NOTES}.text") == "new bye\n"
    shown = text(ui)
    assert "rig: edit_buffer" in shown
    assert "Replaced 1 place in notes.txt, in Rig's buffer." in shown
    ui.eval(f'{S}.send(\'call read_buffer {{"path": "notes.txt"}}\')')
    wait_for(ui, "idle")
    assert "notes.txt: open in Rig, with changes that are not saved." in text(ui)


def test_an_agent_that_does_not_start_the_server_is_still_asked(
    ui: HeadlessUI, project: Path, tmp_path: Path
) -> None:
    record = tmp_path / "record"
    type_in_notes(ui, project)
    start(ui, project, record=record)
    assert value(ui, f"{S}.has_tools") is False
    send(ui, "one")
    assert ui.prompt_label() == f"1 buffer has {QUESTION}"
    assert prompts(record) == []


def test_the_option_keeps_the_tools_from_an_agent(
    ui: HeadlessUI, project: Path, tmp_path: Path
) -> None:
    record = tmp_path / "record"
    ui.eval("ed.options.agent_buffer_tools = False")
    start(ui, project, record=record)
    new = next(m for m in recorded(record) if m.get("method") == "session/new")
    assert new["params"] == {"cwd": str(project), "mcpServers": []}
    assert value(ui, "ed.kept.get('agent tool server')") is None


# -- the connections panel (doc/WORKSPACE.md 5.6) ---------------------------------------------


def rig_row(ui: HeadlessUI) -> dict[str, Any]:
    ui.idle()
    assert ui.model.connections is not None
    (group,) = ui.model.connections["groups"]
    assert group["title"] == "Scripted agent"
    return next(row for row in group["rows"] if row["name"] == "rig")


def test_the_connections_panel_says_that_the_agent_took_rig_s_tools(
    ui: HeadlessUI, project: Path, tmp_path: Path
) -> None:
    ui.idle()
    # Nothing is worked out while the options sidebar is hidden.
    assert ui.model.connections is None
    ui.call("view.toggle_options_sidebar")
    ui.idle()
    assert ui.model.connections == {"groups": [], "empty": connections.EMPTY}
    start(ui, project, "tools", record=tmp_path / "record")
    row = rig_row(ui)
    count = len(tools.TOOLS)
    assert (row["state"], row["detail"]) == ("connected", f"Rig · connected · {count} tools")
    assert "command" not in row
    ui.call("view.toggle_options_sidebar")
    ui.idle()
    assert ui.model.connections is None


def test_a_server_that_the_agent_says_failed_is_failed_and_says_why(
    ui: HeadlessUI, project: Path
) -> None:
    ui.call("view.toggle_options_sidebar")
    start(ui, project)
    assert rig_row(ui)["state"] == "starting"
    send(ui, "mcpfail rig")
    wait_for(ui, "idle")
    row = rig_row(ui)
    assert (row["state"], row["detail"]) == ("failed", "Rig · failed")
    # A click runs the command that the row names, which says what the agent said.
    ui.call(row["command"], *row["args"])
    ui.idle()
    said = [text for text, _ in ui.model.messages if "Connection closed" in text]
    assert said and said[-1].startswith("Scripted agent: Rig's server of buffer tools")
    # A session that is started again has not been told yet.
    ui.eval(f"{S}.restart()")
    wait_for(ui, "idle")
    assert rig_row(ui)["state"] == "starting"

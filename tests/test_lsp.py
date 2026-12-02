"""The language server client (doc/LSP.md 3): frames, positions, the table of
servers, and a server's life with a buffer."""

from __future__ import annotations

import json
import random
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from lspkit import FakeServer, value, wait, wait_value

from rig.lsp import framing, positions, servers
from rig.testing import running_engine
from rig.testing.headless import HeadlessUI

# -- frames: no engine ------------------------------------------------------------------


def test_a_frame_counts_its_body_in_bytes() -> None:
    data = framing.encode({"text": "naïve 😀"})
    header, _, body = data.partition(b"\r\n\r\n")
    assert header == b"Content-Length: %d" % len(body)
    assert json.loads(body) == {"text": "naïve 😀"}


def test_frames_arrive_in_pieces_and_several_at_once() -> None:
    first, second = framing.encode({"id": 1, "é": "😀"}), framing.encode({"id": 2})
    data = first + second
    for size in (1, 2, 7, len(first), len(data)):
        decoder = framing.Decoder()
        found: list[Any] = []
        for at in range(0, len(data), size):
            found.extend(decoder.feed(data[at : at + size]))
        assert found == [{"id": 1, "é": "😀"}, {"id": 2}], size


def test_other_headers_are_passed_over() -> None:
    body = b'{"a":1}'
    data = b"Content-Type: application/vscode-jsonrpc; charset=utf-8\r\ncontent-length: 7\r\n\r\n"
    assert framing.Decoder().feed(data + body) == [{"a": 1}]


@pytest.mark.parametrize(
    "data",
    [
        b"Content-Type: x\r\n\r\n{}",  # no length
        b"Content-Length: many\r\n\r\n{}",
        b"Content-Length: -4\r\n\r\n{}",
        b"what is this\r\n\r\n",
        b"Content-Length: 3\r\n\r\n{]}",  # not JSON
        b"x" * (framing.MAX_HEADER + 1),
    ],
)
def test_what_is_not_a_frame_is_an_error_that_keeps_what_came_before(data: bytes) -> None:
    good = framing.encode({"id": 1})
    with pytest.raises(framing.FramingError) as caught:
        framing.Decoder().feed(good + data)
    assert caught.value.messages == [{"id": 1}]


def test_text_with_half_a_surrogate_pair_can_be_sent() -> None:
    data = framing.encode({"text": "a\ud83db"})
    assert framing.Decoder().feed(data) == [{"text": "a\ud83db"}]


# -- positions: no engine ---------------------------------------------------------------

ASTRAL = "a😀b𝒳c"  # the second and the fourth are outside the Basic Multilingual Plane


def test_a_character_outside_the_bmp_is_two_units_of_utf16() -> None:
    assert positions.units(ASTRAL) == 7
    assert positions.units(ASTRAL, positions.UTF32) == 5
    assert [positions.to_units(ASTRAL, n) for n in range(6)] == [0, 1, 3, 4, 6, 7]
    assert [positions.to_units(ASTRAL, n, positions.UTF32) for n in range(6)] == [0, 1, 2, 3, 4, 5]
    assert positions.units("é中") == 2  # in the plane: one each


def test_units_back_to_offsets() -> None:
    assert [positions.from_units(ASTRAL, n) for n in range(9)] == [0, 1, 1, 2, 3, 3, 4, 5, 5]
    # A count inside a pair is the start of the character; one past the end is the end.
    assert positions.from_units(ASTRAL, 2) == 1 and positions.from_units(ASTRAL, 99) == 5
    assert positions.from_units(ASTRAL, -1) == 0
    assert positions.from_units(ASTRAL, 3, positions.UTF32) == 3
    assert positions.from_units("plain", 3) == 3 and positions.from_units("plain", 9) == 5


def test_every_offset_goes_there_and_back() -> None:
    for line in ("", "plain", ASTRAL, "😀😀", "é😀\t中"):
        for encoding in positions.ENCODINGS:
            for at in range(len(line) + 1):
                units = positions.to_units(line, at, encoding)
                assert positions.from_units(line, units, encoding) == at


class Text:
    """What `positions` needs of a buffer, over a string."""

    def __init__(self, text: str) -> None:
        self.text = text
        self.lines = text.split("\n")

    def __len__(self) -> int:
        return len(self.text)

    def __getitem__(self, index: slice) -> str:
        return self.text[index]

    @property
    def line_count(self) -> int:
        return len(self.lines)

    def line_start(self, line: int) -> int:
        return sum(len(part) + 1 for part in self.lines[: line - 1])

    def line_text(self, line: int) -> str:
        return self.lines[line - 1]

    def line_offset(self, pos: int) -> tuple[int, int]:
        line = self.text.count("\n", 0, pos) + 1
        return line, pos - self.line_start(line)


def test_positions_in_a_text() -> None:
    text = Text("one\nx😀y\n\nlast")
    at = text.text.index("y")
    assert positions.position(text, at) == {"line": 1, "character": 3}
    assert positions.position(text, at, positions.UTF32) == {"line": 1, "character": 2}
    assert positions.offset(text, {"line": 1, "character": 3}) == at
    assert positions.offset(text, {"line": 1, "character": 2}) == at - 1  # inside the pair
    assert positions.offset(text, {"line": 1, "character": 50}) == at + 1  # the end of the line
    assert positions.offset(text, {"line": 9, "character": 0}) == len(text)
    assert positions.offset(text, {"line": 2, "character": 0}) == text.text.index("\n\n") + 1
    assert positions.span(text, positions.range_of(text, 2, at)) == (2, at)
    for pos in range(len(text) + 1):
        for encoding in positions.ENCODINGS:
            where = positions.position(text, pos, encoding)
            assert positions.offset(text, where, encoding) == pos


def _apply(text: str, where: Any, new: str, encoding: str) -> str:
    """TEXT with the range WHERE replaced by NEW, as a server would do it."""
    old = Text(text)
    start, end = positions.span(old, where, encoding)
    return text[:start] + new + text[end:]


def test_the_range_of_a_change_is_in_the_text_as_it_was() -> None:
    rng = random.Random(42)
    alphabet = "ab😀\n𝒳é"
    for _ in range(400):
        old = "".join(rng.choice(alphabet) for _ in range(rng.randrange(0, 14)))
        start = rng.randrange(0, len(old) + 1)
        end = rng.randrange(start, len(old) + 1)
        new = "".join(rng.choice(alphabet) for _ in range(rng.randrange(0, 5)))
        after = old[:start] + new + old[end:]
        line = old.count("\n", 0, start) + 1
        before = old[old.rfind("\n", 0, start) + 1 : start]
        for encoding in positions.ENCODINGS:
            where = positions.change_range(line, before, old[start:end], encoding)
            assert _apply(old, where, new, encoding) == after, (old, start, end, new, encoding)


# -- the table: no engine ---------------------------------------------------------------


def test_the_servers_of_a_mode() -> None:
    from rig import modes

    python = modes.lookup("python")
    tsx = modes.lookup("tsx")
    assert [(s.name, lang) for s, lang in servers.for_mode(python)] == [
        ("pyright", "python"),
        ("ruff", "python"),
    ]
    assert [(s.name, lang) for s, lang in servers.for_mode(tsx)] == [
        ("typescript", "typescriptreact")
    ]
    assert servers.for_mode(modes.lookup("text")) == []
    # The option names the servers of a mode, in the order in which they are asked.
    chosen = {"python": ["ruff", "no-such-server"], "text": ["clangd"]}
    assert [s.name for s, _ in servers.for_mode(python, chosen)] == ["ruff"]
    assert [(s.name, lang) for s, lang in servers.for_mode(modes.lookup("text"), chosen)] == [
        ("clangd", "text")
    ]
    assert servers.for_mode(python, {"python": []}) == []
    assert [s.name for s, _ in servers.for_mode(tsx, chosen)] == ["typescript"]


def test_the_first_command_that_is_installed_is_run(monkeypatch: pytest.MonkeyPatch) -> None:
    server = servers.Server("x", commands=[["absent", "--a"], ["present", "--b"]], modes={})
    monkeypatch.setattr(
        servers, "_which", lambda program: program if "present" in program else None
    )
    assert servers.command_line(server) == ["present", "--b"]
    assert servers.command_line(server, {"x": ["absent"]}) is None
    assert servers.command_line(server, {"x": ["present-too", "-v"]}) == ["present-too", "-v"]
    assert servers.command_line(servers.Server("y", commands=[["absent"]], modes={})) is None


# -- with a running engine and a fake server ----------------------------------------------


@pytest.fixture(scope="module")
def engine() -> Iterator[Path]:
    with running_engine() as path:
        yield path


@pytest.fixture
def ui(engine: Path, tmp_path: Path) -> Iterator[HeadlessUI]:
    with HeadlessUI(engine, rows=20, cols=70) as session:
        session.eval(f"_w = ed.frames[{session.frame_id}].window; _f = _w.frame")
        session.eval("from rig import lsp as _lsp; _m = _lsp.manager()")
        yield session
        session.eval(
            "[ed.buffers.kill(b) for b in list(ed.buffers) if b.file is not None]; "
            "_w.show(ed.buffers.get('*scratch*')); _m.stop_all(); _m.missing.clear(); "
            "ed.options.lsp_enabled = False; ed.options.lsp_servers = {}"
        )
        wait_value(session, "not [p for p in ed.tasks if p.name.startswith('language server')]")
        session.client.notify("ui.detach")


def open_file(ui: HeadlessUI, path: Path, text: str = "") -> None:
    if not path.exists():
        path.write_text(text, encoding="utf-8")
    ui.open(path)
    ui.eval(f"_b = ed.buffers.visit({str(path)!r})")


def has_mode(ui: HeadlessUI) -> bool:
    return value(ui, "'lsp' in [m.name for m in _b.minor_modes]")


def test_a_server_starts_when_its_buffer_is_shown(ui: HeadlessUI, tmp_path: Path) -> None:
    fake = FakeServer(tmp_path, stderr="hello from the server\n")
    fake.install(ui)
    open_file(ui, tmp_path / "a.py", "import os\n")
    wait_value(ui, "[c.state for c in _lsp.clients(_b)] == ['running']")
    greeting = fake.received("initialize")[0]
    assert greeting["rootUri"] == tmp_path.resolve().as_uri()
    assert greeting["capabilities"]["general"]["positionEncodings"] == ["utf-32", "utf-16"]
    opened = fake.wait_for("textDocument/didOpen")[0]["textDocument"]
    assert opened == {
        "uri": (tmp_path / "a.py").resolve().as_uri(),
        "languageId": "python",
        "version": 1,
        "text": "import os\n",
    }
    assert fake.methods()[:3] == ["initialize", "initialized", "textDocument/didOpen"]
    # The buffer has the mode, and the modeline says so.
    assert has_mode(ui)
    # A second file of the same directory is told to the same server.
    open_file(ui, tmp_path / "b.py", "x = 1\n")
    fake.wait_for("textDocument/didOpen", 2)
    assert value(ui, "len(_m.running)") == 1 and len(fake.received("initialize")) == 1
    # A file of a mode with no server has none.
    open_file(ui, tmp_path / "notes.txt", "words\n")
    assert value(ui, "_lsp.clients(_b)") == [] and not has_mode(ui)
    # What it wrote to standard error is its log.
    ui.eval("_w.show(ed.buffers.get('a.py')); _b = _w.buffer")
    ui.call("lsp.log")
    log = wait_value(ui, "ed.buffers.get('*lsp-log*').text")
    assert "[fake] " in log and "hello from the server" in log and "running" in log


def test_a_buffer_that_is_not_shown_starts_nothing(ui: HeadlessUI, tmp_path: Path) -> None:
    fake = FakeServer(tmp_path)
    fake.install(ui)
    (tmp_path / "hidden.py").write_text("x = 1\n")
    ui.eval(f"_h = ed.buffers.visit({str(tmp_path / 'hidden.py')!r})")
    ui.idle()
    assert value(ui, "len(_m.running)") == 0 and fake.entries() == []
    ui.eval("_w.show(_h); _b = _h")
    wait_value(ui, "[c.state for c in _lsp.clients(_b)] == ['running']")


def test_changes_are_kept_in_step(ui: HeadlessUI, tmp_path: Path) -> None:
    fake = FakeServer(tmp_path)
    fake.install(ui)
    open_file(ui, tmp_path / "a.py", "one\ntwo 😀 three\nfour\n")
    wait_value(ui, "[c.state for c in _lsp.clients(_b)] == ['running']")
    fake.wait_for("textDocument/didOpen")
    # Typing: after the character outside the plane, where the units differ.
    ui.eval("_p = _b.text.index('three'); _w.selections.set([(_p, _p)])")
    ui.type("𝒳y ")
    # Several changes of one command: every line is changed, and lines are joined.
    ui.eval("_b.replace(0, 3, 'ONE\\nand'); _b.delete(_b.text.index('\\nfour'), len(_b) - 1)")
    ui.eval("_b.insert(len(_b), 'end 😀')")
    text = value(ui, "_b.text")
    assert text == "ONE\nand\ntwo 😀 𝒳y threeend 😀" or text.endswith("end 😀")
    wait(lambda: fake.text() == text, what="the server to have the text")
    changes = fake.received("textDocument/didChange")
    # Each change names a range and not the whole text, and the versions go up by one.
    assert all("range" in c for message in changes for c in message["contentChanges"])
    versions = [message["textDocument"]["version"] for message in changes]
    assert versions == list(range(2, 2 + len(versions)))
    # Undo is a change like any other.
    ui.keys("C-/", "C-/")
    text = value(ui, "_b.text")
    wait(lambda: fake.text() == text, what="the server to have the text after undo")


def test_a_server_that_takes_whole_documents_and_utf32(ui: HeadlessUI, tmp_path: Path) -> None:
    fake = FakeServer(tmp_path, capabilities={"textDocumentSync": 1, "positionEncoding": "utf-32"})
    fake.install(ui)
    open_file(ui, tmp_path / "a.py", "a😀b\n")
    wait_value(ui, "[c.state for c in _lsp.clients(_b)] == ['running']")
    assert value(ui, "_lsp.clients(_b)[0].encoding") == "utf-32"
    ui.eval("_b.insert(2, 'X'); _b.insert(0, 'Y')")
    wait(lambda: fake.text() == "Ya😀Xb\n", what="the whole text")
    changes = fake.received("textDocument/didChange")
    assert len(changes) == 1 and changes[0]["contentChanges"] == [{"text": "Ya😀Xb\n"}]


def test_saving_closing_and_changing_mode(ui: HeadlessUI, tmp_path: Path) -> None:
    fake = FakeServer(
        tmp_path,
        capabilities={
            "textDocumentSync": {"openClose": True, "change": 2, "save": {"includeText": True}}
        },
    )
    fake.install(ui)
    open_file(ui, tmp_path / "a.py", "x = 1\n")
    uri = (tmp_path / "a.py").resolve().as_uri()
    fake.wait_for("textDocument/didOpen")
    ui.type("y")
    ui.keys("C-x", "C-s")
    saved = fake.wait_for("textDocument/didSave")[0]
    assert saved == {"textDocument": {"uri": uri}, "text": "yx = 1\n"}
    # The change was sent before the save was told of.
    methods = fake.methods()
    assert methods.index("textDocument/didChange") < methods.index("textDocument/didSave")
    # Another mode: the document is closed.  The mode back: it is opened again.
    ui.eval("_b.set_mode('text')")
    assert fake.wait_for("textDocument/didClose")[0] == {"textDocument": {"uri": uri}}
    assert not has_mode(ui)
    ui.eval("_b.set_mode('python')")
    assert fake.wait_for("textDocument/didOpen", 2)[1]["textDocument"]["text"] == "yx = 1\n"
    # Turning the mode off detaches the buffer, and it stays so.
    ui.call("lsp_mode")
    fake.wait_for("textDocument/didClose", 2)
    ui.eval("_b.set_mode('python')")
    ui.idle()
    assert value(ui, "_lsp.clients(_b)") == []
    ui.call("lsp_mode")
    fake.wait_for("textDocument/didOpen", 3)
    # Killing the buffer closes the document; the server of a file that is in
    # no project then has nothing to serve, and is stopped.
    ui.eval("ed.buffers.kill(_b)")
    fake.wait_for("textDocument/didClose", 3)
    fake.wait_for("shutdown")
    fake.wait_for("exit")
    assert value(ui, "len(_m.running)") == 0


def test_a_file_that_is_renamed_is_another_document(ui: HeadlessUI, tmp_path: Path) -> None:
    fake = FakeServer(tmp_path)
    fake.install(ui)
    open_file(ui, tmp_path / "a.py", "x = 1\n")
    fake.wait_for("textDocument/didOpen")
    # Renamed in the file tree: closed under the old name, opened under the new.
    ui.keys("M-x")
    ui.type("files.rename")
    ui.keys("<return>")
    ui.keys("C-a", "C-k")
    ui.type("b.py")
    ui.keys("<return>")
    closed = fake.wait_for("textDocument/didClose")[0]
    assert closed == {"textDocument": {"uri": (tmp_path / "a.py").resolve().as_uri()}}
    opened = fake.wait_for("textDocument/didOpen", 2)[1]["textDocument"]
    assert opened["uri"] == (tmp_path / "b.py").resolve().as_uri() and opened["text"] == "x = 1\n"
    # Saved under another name: the same.
    ui.call("files.save_as", str(tmp_path / "c.py"))
    assert fake.wait_for("textDocument/didOpen", 3)[2]["textDocument"]["uri"] == (
        (tmp_path / "c.py").resolve().as_uri()
    )
    assert len(fake.wait_for("textDocument/didClose", 2)) == 2


def test_a_server_that_is_not_installed_is_reported_once(ui: HeadlessUI, tmp_path: Path) -> None:
    ui.eval(
        "_lsp.register(_lsp.Server('absent', commands=[['no-such-language-server', '--stdio']], "
        "modes={'python': 'python'}, install='pip install it'))"
    )
    ui.eval("ed.options.lsp_servers = {'python': ['absent']}; ed.options.lsp_enabled = True")
    said = "The language server no-such-language-server is not installed: pip install it"
    open_file(ui, tmp_path / "a.py", "x\n")
    wait_value(ui, f"{said!r} in ed.messages")
    open_file(ui, tmp_path / "b.py", "y\n")
    ui.idle()
    assert value(ui, f"ed.messages.count({said!r})") == 1
    assert not has_mode(ui)
    # `lsp.restart` looks for it again, and says so again.
    ui.call("lsp.restart")
    assert value(ui, f"ed.messages.count({said!r})") == 2
    assert ui.message == "No language server for Python mode is installed"
    ui.eval("del _lsp.servers.servers['absent']")


def test_a_server_that_dies(ui: HeadlessUI, tmp_path: Path) -> None:
    fake = FakeServer(tmp_path, die_on="textDocument/hover", stderr="about to fail\n")
    fake.install(ui)
    open_file(ui, tmp_path / "a.py", "x = 1\n")
    wait_value(ui, "[c.state for c in _lsp.clients(_b)] == ['running']")
    ui.eval(
        "_r = []\n"
        "async def _ask():\n"
        "    try:\n"
        "        await _lsp.clients(_b)[0].request('textDocument/hover', {})\n"
        "    except Exception as exc:\n"
        "        _r.append(f'{type(exc).__name__}: {exc}')\n"
        "_t = ed.start_task(_ask())"
    )
    # The question fails, the user is told, and the buffer keeps its mode.
    assert wait_value(ui, "_r") == ["LspError: fake has stopped"]
    assert value(ui, "[(c.state, c.failure) for c in _lsp.clients(_b)]") == [
        ("stopped", "it exited with status 3")
    ]
    assert "The language server fake stopped (it exited with status 3)" in ui.message
    assert "lsp:fake stopped" in ui.modeline
    # It had not run for long, so it is not started again by itself.
    assert len(fake.received("initialize")) == 1
    # A question to it now fails at once.
    ui.eval("_r.clear(); _t = ed.start_task(_ask())")
    assert wait_value(ui, "_r") == ["LspError: fake is not running: it exited with status 3"]
    # `lsp.restart` starts it, and the document is opened again from the buffer.
    ui.eval("_b.insert(0, '# typed while it was down\\n')")
    fake.set(die_on=None)
    ui.call("lsp.restart")
    wait_value(ui, "[c.state for c in _lsp.clients(_b)] == ['running']")
    opened = fake.wait_for("textDocument/didOpen", 2)[1]["textDocument"]
    assert opened["text"] == "# typed while it was down\nx = 1\n"
    assert len(fake.received("initialize")) == 2


def test_a_server_that_ran_for_a_while_is_started_again_once(
    ui: HeadlessUI, tmp_path: Path
) -> None:
    fake = FakeServer(tmp_path, die_on="textDocument/hover")
    fake.install(ui)
    open_file(ui, tmp_path / "a.py", "x = 1\n")
    wait_value(ui, "[c.state for c in _lsp.clients(_b)] == ['running']")
    # As if it had been started a minute ago.
    ui.eval("_c = _lsp.clients(_b)[0]; _c.started -= 60")
    ui.eval("_t = ed.start_task(_c.request('textDocument/hover', {}))")
    fake.wait_for("initialize", 2)
    wait_value(ui, "_c.state == 'running'")
    fake.wait_for("textDocument/didOpen", 2)
    # The second death is not answered with a third start.
    ui.eval("_c.started -= 60; _t = ed.start_task(_c.request('textDocument/hover', {}))")
    wait_value(ui, "_c.state == 'stopped'")
    ui.idle()
    assert len(fake.received("initialize")) == 2


def test_questions_answers_errors_and_silence(ui: HeadlessUI, tmp_path: Path) -> None:
    fake = FakeServer(
        tmp_path,
        # An empty object says that the server answers, as `true` does.
        capabilities={"textDocumentSync": 2, "hoverProvider": {}, "renameProvider": False},
        answers={"textDocument/hover": {"contents": "about $uri", "uri": "$uri"}},
        errors={"textDocument/definition": {"code": -32000, "message": "no such thing"}},
        ignore=["textDocument/references"],
    )
    fake.install(ui)
    open_file(ui, tmp_path / "a.py", "x = 1\n")
    wait_value(ui, "[c.state for c in _lsp.clients(_b)] == ['running']")
    uri = (tmp_path / "a.py").resolve().as_uri()
    assert value(ui, "_lsp.client_for(_b, 'textDocument/hover').name") == "fake"
    assert value(ui, "_lsp.client_for(_b, 'textDocument/rename')") is None
    ui.eval(
        "_r = []\n"
        "async def _ask(method, **kw):\n"
        "    try:\n"
        "        _r.append(await _lsp.clients(_b)[0].request(method, {'textDocument': {'uri': "
        "_lsp.uri_of(_b.file)}}, **kw))\n"
        "    except Exception as exc:\n"
        "        _r.append(f'{type(exc).__name__}: {exc}')\n"
    )
    # A change that waits is sent before the question.
    ui.eval("_b.insert(0, '#'); _t = ed.start_task(_ask('textDocument/hover'))")
    assert wait_value(ui, "_r") == [{"contents": "about $uri", "uri": uri}]
    methods = fake.methods()
    assert methods.index("textDocument/didChange") < methods.index("textDocument/hover")
    ui.eval("_r.clear(); _t = ed.start_task(_ask('textDocument/definition'))")
    assert wait_value(ui, "_r") == ["LspError: fake: no such thing"]
    # One that is not answered is given up, and the server is told so.
    ui.eval("_r.clear(); _t = ed.start_task(_ask('textDocument/references', timeout=0.2))")
    assert wait_value(ui, "_r") == [
        "LspError: fake did not answer textDocument/references in 0.2 seconds"
    ]
    asked = next(e["id"] for e in fake.entries() if e.get("method") == "textDocument/references")
    assert fake.wait_for("$/cancelRequest")[0] == {"id": asked}
    # So is one whose asker is cancelled.
    ui.eval("_t = ed.start_task(_ask('textDocument/references', timeout=30))")
    fake.wait_for("textDocument/references", 2)
    ui.eval("_t.cancel()")
    assert len(fake.wait_for("$/cancelRequest", 2)) == 2


def test_what_a_server_asks_of_the_client(ui: HeadlessUI, tmp_path: Path) -> None:
    fake = FakeServer(
        tmp_path,
        after={
            "initialized": [
                {"id": "$next", "method": "workspace/configuration",
                 "params": {"items": [{"section": "fake.level"}, {"section": "none"}, {}]}},
                {"id": "$next", "method": "client/registerCapability",
                 "params": {"registrations": [{"id": "r1", "method": "textDocument/formatting"}]}},
                {"id": "$next", "method": "window/workDoneProgress/create", "params": {"token": 1}},
                {"id": "$next", "method": "workspace/workspaceFolders"},
                {"id": "$next", "method": "no/suchMethod"},
                {"method": "window/showMessage", "params": {"type": 2, "message": "watch out"}},
                {"method": "window/logMessage", "params": {"type": 4, "message": "for the log"}},
            ]
        },
    )  # fmt: skip
    ui.eval(
        f"_lsp.register(_lsp.Server('fake', commands=[{fake.argv!r}], modes={{'python': 'python'}}, "
        "settings={'fake': {'level': 3}}))"
    )
    ui.eval("ed.options.lsp_servers = {'python': ['fake']}; ed.options.lsp_enabled = True")
    open_file(ui, tmp_path / "a.py", "x = 1\n")
    wait_value(ui, "[c.state for c in _lsp.clients(_b)] == ['running']")
    answers = wait(
        lambda: (
            (found := [e for e in fake.entries() if "method" not in e and "id" in e])
            and len(found) >= 5
            and found
        ),
        what="the client's answers",
    )
    by_id = {e["id"]: e for e in answers}
    assert by_id[1001]["result"] == [3, None, {"fake": {"level": 3}}]
    assert by_id[1002]["result"] is None and by_id[1003]["result"] is None
    assert by_id[1004]["result"] == [{"uri": tmp_path.resolve().as_uri(), "name": tmp_path.name}]
    assert by_id[1005]["error"]["code"] == -32601
    # What was registered later counts as something that the server can do.
    assert value(ui, "_lsp.client_for(_b, 'textDocument/formatting').name") == "fake"
    assert wait_value(ui, "'fake: watch out' in ed.messages")
    assert value(ui, "[line[9:] for line in _lsp.clients(_b)[0].log][-2:]") == [
        "watch out",
        "for the log",
    ] or value(ui, "any('for the log' in line for line in _lsp.clients(_b)[0].log)")
    # The settings were sent once the server was running.
    assert fake.received("workspace/didChangeConfiguration") == [
        {"settings": {"fake": {"level": 3}}}
    ]


def test_closing_a_project_stops_its_servers(ui: HeadlessUI, tmp_path: Path) -> None:
    fake = FakeServer(tmp_path)
    fake.install(ui)
    root = tmp_path / "proj"
    (root / "pkg").mkdir(parents=True)
    ui.eval(f"_p = ed.workspaces.add({str(root)!r})")
    open_file(ui, root / "pkg" / "a.py", "x = 1\n")
    wait_value(ui, "[c.state for c in _lsp.clients(_b)] == ['running']")
    # The server runs in the project's root, and not in the file's directory.
    assert fake.received("initialize")[0]["rootUri"] == root.resolve().as_uri()
    # Killing its last buffer does not stop the server of a project.
    ui.eval("ed.buffers.kill(_b)")
    fake.wait_for("textDocument/didClose")
    ui.idle()
    assert value(ui, "[c.state for c in _m.running.values()]") == ["running"]
    ui.eval("ed.workspaces.remove(_p)")
    fake.wait_for("exit")
    assert value(ui, "len(_m.running)") == 0


def test_stopping_and_the_option(ui: HeadlessUI, tmp_path: Path) -> None:
    fake = FakeServer(tmp_path)
    fake.install(ui)
    open_file(ui, tmp_path / "a.py", "x = 1\n")
    wait_value(ui, "[c.state for c in _lsp.clients(_b)] == ['running']")
    ui.call("lsp.status")
    assert ui.message == f"fake: running, in {tmp_path.resolve()}"
    ui.call("lsp.stop")
    assert ui.message == "Stopped fake"
    assert fake.methods()[-2:] == ["shutdown", "exit"]
    assert value(ui, "[c.state for c in _lsp.clients(_b)]") == ["stopped"]
    ui.call("lsp.restart")
    wait_value(ui, "[c.state for c in _lsp.clients(_b)] == ['running']")
    # With the option off, no buffer has a server and none runs.
    ui.eval("ed.options.lsp_enabled = False")
    fake.wait_for("exit", 2)
    assert value(ui, "(_lsp.clients(_b), len(_m.running))") == ([], 0)
    assert not has_mode(ui)
    ui.call("lsp.status")
    assert ui.message == "Language servers are turned off (the option lsp_enabled)"
    # And on again: the buffer on show has its server again.
    ui.eval("ed.options.lsp_enabled = True")
    wait_value(ui, "[c.state for c in _lsp.clients(_b)] == ['running']")


# -- diagnostics (doc/LSP.md 4) -----------------------------------------------------------

from rig.lsp import diagnostics  # noqa: E402


def diagnostic(
    line: int, start: int, end: int, message: str, severity: int | None = 1, **more: Any
) -> dict[str, Any]:
    found: dict[str, Any] = {
        "range": {
            "start": {"line": line, "character": start},
            "end": {"line": line, "character": end},
        },
        "message": message,
        **more,
    }
    if severity is not None:
        found["severity"] = severity
    return found


def test_a_diagnostic_as_it_is_sent() -> None:
    found = diagnostics.parse(
        diagnostic(2, 0, 3, "first line\nsecond line", 2, code=401, source="checker"), "fake"
    )
    assert (found.severity, found.line, found.source, found.code) == (2, 3, "checker", "401")
    assert found.summary == "first line  (checker 401)"
    assert found.help == "first line\nsecond line\n(checker 401)"
    # With no severity it is an error, and with no source it has the server's name.
    bare = diagnostics.parse(diagnostic(0, 0, 1, "bad", None), "fake")
    assert (bare.severity, bare.source, bare.summary) == (1, "fake", "bad  (fake)")
    assert diagnostics.parse("nonsense").message == ""


def test_an_empty_range_is_widened_so_that_it_can_be_seen() -> None:
    assert diagnostics.widen("x = value + 1", 4) == (4, 9)  # the word there
    assert diagnostics.widen("x = value + 1", 6) == (4, 9)  # from inside it
    assert diagnostics.widen("x = value + 1", 9) == (9, 10)  # after it: one character
    assert diagnostics.widen("x = value", 9) == (8, 9)  # the end of the line: the last
    assert diagnostics.widen("x = (", 4) == (4, 5)
    assert diagnostics.widen("", 0) == (0, 0)
    assert diagnostics.widen("ab", 99) == (1, 2)


def test_diagnostics_are_placed_in_the_buffers_own_positions() -> None:
    text = Text("a = 😀😀 + bad\nnext\n")
    found = [
        diagnostics.parse(diagnostic(0, 11, 14, "after the pairs", 2)),
        diagnostics.parse(diagnostic(1, 0, 0, "empty", 1)),
        diagnostics.parse(diagnostic(7, 0, 4, "past the end", 3)),
    ]
    placed = diagnostics.spans(text, found, positions.UTF16)
    # The most severe first.  Units of UTF-16 are converted: `bad` is at 9 in code points.
    assert [(start, end, item.message) for start, end, item in placed] == [
        (13, 17, "empty"),
        (9, 12, "after the pairs"),
        (len(text), len(text), "past the end"),
    ]
    assert text.text[9:12] == "bad" and text.text[13:17] == "next"
    in_utf32 = diagnostics.spans(text, found[:1], positions.UTF32)
    assert [(start, end) for start, end, _ in in_utf32] == [(11, 12)]


def marked(ui: HeadlessUI) -> list[tuple[str, str, str]]:
    """The diagnostics marked in the buffer: the text, the face and the server of each."""
    return value(
        ui,
        "[(_b[s.start:s.end], s.get('face'), s.get('server')) for s in _b.layer('diagnostics')]",
    )


def publish(uri: str, *found: dict[str, Any], **more: Any) -> dict[str, Any]:
    return {
        "method": "textDocument/publishDiagnostics",
        "params": {"uri": uri, "diagnostics": list(found), **more},
    }


def test_diagnostics_are_marked_in_the_buffer(ui: HeadlessUI, tmp_path: Path) -> None:
    source = "import os\nvalue = 😀 + undefined\nprint(value)\n"
    fake = FakeServer(
        tmp_path,
        after={
            "textDocument/didOpen": [
                publish(
                    "$uri",
                    diagnostic(0, 7, 9, "os is not used", 2, source="fake", code="W1"),
                    diagnostic(1, 13, 22, "undefined is not defined", 1),
                    diagnostic(1, 0, 5, "a hint", 4),
                    diagnostic(2, 5, 5, "an empty one", 3),
                )
            ]
        },
    )
    fake.install(ui)
    open_file(ui, tmp_path / "a.py", source)
    wait_value(ui, "len(_b.layer('diagnostics')) == 4")
    assert marked(ui) == [
        ("os", "diagnostic-warning", "fake"),
        ("value", "diagnostic-hint", "fake"),
        ("undefined", "diagnostic-error", "fake"),
        ("(", "diagnostic-info", "fake"),
    ]
    assert value(ui, "[s.get('help') for s in _b.layer('diagnostics')][:1]") == [
        "os is not used\n(fake W1)"
    ]
    # The faces underline, and the lines sent to a frontend carry them.
    assert value(ui, "ed.faces.attrs(ed.faces.id_for('diagnostic-error'))").get("underline")
    ui.idle()
    names = value(ui, "['+'.join(n) for n in ed.faces._names]")

    def faces_of(number: int) -> list[str]:
        runs = (ui.view.line(number) or [{}, []])[1]
        return [names[run[2]] for run in runs if len(run) == 3 and run[2]]

    assert any("diagnostic-warning" in face for face in faces_of(1))
    assert any("diagnostic-error" in face for face in faces_of(2))

    # A mark in the gutter for each line, in the face of the most severe there; none for a hint.
    def mark_of(number: int) -> tuple[str, str] | None:
        mark = ((ui.view.line(number) or [{}, []])[0].get("gutter") or {}).get("diagnostics")
        return (mark[0], names[mark[1]]) if mark else None

    assert [mark_of(n) for n in (1, 2, 3)] == [("●", "warning"), ("●", "error"), ("●", "info")]
    assert "diagnostics" in [c["id"] for c in ui.view.info["gutter"]]
    # The status bar counts the project's errors and warnings.
    assert "✕ 1 ⚠ 1" in status_right(ui)
    # Typing before a mark moves it with the text.
    ui.eval("_b.insert(0, '# a comment\\n')")
    assert marked(ui)[2] == ("undefined", "diagnostic-error", "fake")
    # What the server says next takes the place of what it said.
    uri = (tmp_path / "a.py").resolve().as_uri()
    fake.set(after={"textDocument/didSave": [publish(uri, diagnostic(0, 2, 3, "only this", 1))]})
    ui.keys("C-x", "C-s")
    wait_value(ui, "len(_b.layer('diagnostics')) == 1")
    assert marked(ui) == [("a", "diagnostic-error", "fake")]
    assert "✕ 1" in status_right(ui) and "⚠" not in status_right(ui)
    # And nothing, when it says that nothing is wrong.
    fake.set(after={"textDocument/didSave": [publish(uri)]})
    ui.eval("_b.insert(0, ' ')")
    ui.keys("C-x", "C-s")
    wait_value(ui, "len(_b.layer('diagnostics')) == 0")
    assert "✕" not in status_right(ui)


def where(ui: HeadlessUI) -> tuple[int, int]:
    """The line and the offset in it of the cursor of the window with the keyboard."""
    return value(ui, "_f.window.buffer.line_offset(_f.window.cursor.pos)")


def status_right(ui: HeadlessUI) -> str:
    ui.idle()
    return value(
        ui,
        "' | '.join(i['text'] for i in __import__('rig.workbench').workbench.describe_status(_f)[1])",
    )


def test_the_message_at_the_cursor_and_stepping(ui: HeadlessUI, tmp_path: Path) -> None:
    fake = FakeServer(
        tmp_path,
        after={
            "textDocument/didOpen": [
                publish(
                    "$uri",
                    diagnostic(1, 0, 3, "the second line", 2, source="fake"),
                    diagnostic(3, 4, 8, "the fourth line\nwith more to say", 1),
                )
            ]
        },
    )
    fake.install(ui)
    open_file(ui, tmp_path / "a.py", "one\ntwo\nthree\nfour four\n")
    wait_value(ui, "len(_b.layer('diagnostics')) == 2")
    ui.keys("C-c", "l", "n")
    assert where(ui) == (2, 0) and ui.message == "warning: the second line  (fake)"
    ui.keys("C-c", "l", "n")
    assert where(ui) == (4, 4) and ui.message == "error: the fourth line  (fake)"
    ui.keys("C-c", "l", "n")
    assert ui.message == "No more diagnostics" and where(ui) == (4, 4)
    ui.keys("C-c", "l", "p")
    assert where(ui) == (2, 0)
    ui.keys("C-c", "l", "p")
    assert ui.message == "No earlier diagnostics"
    # Moving onto one by any command shows its message, and it is not said twice.
    ui.keys("C-n", "C-n", "C-f", "C-f", "C-f", "C-f")
    assert ui.message == "error: the fourth line  (fake)"
    count = value(ui, "len(_f._messages)")
    ui.keys("C-b")
    assert value(ui, "len(_f._messages)") == count


def test_the_list_of_a_projects_diagnostics(ui: HeadlessUI, tmp_path: Path) -> None:
    root = tmp_path / "proj"
    (root / "pkg").mkdir(parents=True)
    other = (root / "pkg" / "closed.py").resolve().as_uri()
    (root / "pkg" / "closed.py").write_text("a\nb\nc = 1\n")
    fake = FakeServer(
        tmp_path,
        after={
            "textDocument/didOpen": [
                publish("$uri", diagnostic(1, 0, 3, "wrong here", 1), diagnostic(0, 0, 1, "and odd", 2)),
                # A file that is not open has diagnostics too.
                publish(other, diagnostic(2, 0, 1, "in a closed file", 1, source="fake", code=7)),
            ]
        },
    )  # fmt: skip
    fake.install(ui)
    ui.eval(f"_p = ed.workspaces.add({str(root)!r})")
    open_file(ui, root / "a.py", "x\nyyy\n")
    wait_value(ui, "len(_b.layer('diagnostics')) == 2")
    assert "✕ 2 ⚠ 1" in status_right(ui)
    ui.keys("C-c", "l", "d")
    listed = value(ui, "ed.buffers.get('*diagnostics*').text")
    assert listed == (
        "3 diagnostics, of which 2 are errors in proj\n"
        "\n"
        "a.py\n"
        "    1: warning: and odd  (fake)\n"
        "    2: error: wrong here  (fake)\n"
        "\n"
        "pkg/closed.py\n"
        "    3: error: in a closed file  (fake 7)\n"
    )
    # `next_result` goes through them from any window, and opens the file that is closed.
    ui.eval("_w.frame.focus_view(_w)")
    ui.keys("M-g", "n")
    assert (value(ui, "ed.window.buffer.name"), where(ui)) == ("a.py", (1, 0))
    ui.keys("M-g", "n", "M-g", "n")
    assert (value(ui, "ed.window.buffer.name"), where(ui)) == ("closed.py", (3, 0))
    # The file that was opened has its mark, though it was sent before the file was open.
    wait_value(ui, "len(ed.window.buffer.layer('diagnostics')) == 1")
    ui.keys("M-g", "p")
    assert (value(ui, "ed.window.buffer.name"), where(ui)) == ("a.py", (2, 0))
    # The list is written again when what it lists changes, and keeps its place.
    uri = (root / "a.py").resolve().as_uri()
    fake.set(after={"textDocument/didSave": [publish(uri, diagnostic(1, 0, 3, "wrong here", 1))]})
    ui.eval("_b.insert(len(_b), '#')")
    ui.keys("C-x", "C-s")
    wait_value(ui, "'and odd' not in ed.buffers.get('*diagnostics*').text")
    assert value(ui, "ed.buffers.get('*diagnostics*').text.split(chr(10))[0]") == (
        "2 diagnostics, of which 2 are errors in proj"
    )
    ui.keys("M-g", "n")
    assert (value(ui, "ed.window.buffer.name"), where(ui)) == ("closed.py", (3, 0))
    # When the server stops, what it said is gone from the buffers and from the count.
    ui.eval("_w.show(_b)")
    ui.call("lsp.stop")
    assert marked(ui) == [] and "✕" not in status_right(ui)
    ui.eval("ed.workspaces.remove(_p)") if not value(
        ui, "bool(ed.workspaces.unsaved(_p))"
    ) else None


def test_diagnostics_of_text_that_has_changed_are_not_shown(ui: HeadlessUI, tmp_path: Path) -> None:
    fake = FakeServer(tmp_path)
    fake.install(ui)
    open_file(ui, tmp_path / "a.py", "abc\n")
    wait_value(ui, "[c.state for c in _lsp.clients(_b)] == ['running']")
    uri = (tmp_path / "a.py").resolve().as_uri()
    ui.eval("_b.insert(0, 'x')")
    fake.wait_for("textDocument/didChange")
    # The document is at version 2.  What is said of version 1 is passed over.
    fake.set(
        after={
            "textDocument/hover": [
                publish(uri, diagnostic(0, 0, 3, "of the old text", 1), version=1),
            ]
        }
    )
    ui.eval("_t = ed.start_task(_lsp.clients(_b)[0].request('textDocument/hover', {}))")
    fake.wait_for("textDocument/hover")
    ui.idle()
    assert marked(ui) == []
    fake.set(
        after={
            "textDocument/hover": [publish(uri, diagnostic(0, 1, 4, "of this text", 1), version=2)]
        }
    )
    ui.eval("_t = ed.start_task(_lsp.clients(_b)[0].request('textDocument/hover', {}))")
    wait_value(ui, "len(_b.layer('diagnostics')) == 1")
    assert marked(ui) == [("abc", "diagnostic-error", "fake")]


# -- definitions, references and hover (doc/LSP.md 5 to 7) --------------------------------

from rig.frontends.session import doc_rows  # noqa: E402
from rig.lsp import answers  # noqa: E402


def test_documentation_as_text() -> None:
    assert answers.plain("plain *text*") == "plain *text*"
    assert answers.plain({"kind": "plaintext", "value": "as\\_it_is\n"}) == "as\\_it_is"
    markdown = (
        "```python\ndef f(a_b: int) -> None\n```\n\n\n\nDoes a\\_thing with `x`\\.&nbsp;Really."
    )
    assert answers.plain({"kind": "markdown", "value": markdown}) == (
        "def f(a_b: int) -> None\n\nDoes a_thing with `x`. Really."
    )
    # What is inside a fence is code, and is left as it is.
    assert answers.plain("~~~\na \\_ b\n~~~") == "a \\_ b"
    assert answers.plain({"language": "python", "value": "x: int"}) == "x: int"
    assert answers.plain(["one", {"language": "c", "value": "int x;"}, "", "two"]) == (
        "one\n\nint x;\n\ntwo"
    )
    assert answers.plain(None) == "" and answers.plain({}) == ""


def test_the_places_of_an_answer() -> None:
    where = {"start": {"line": 1, "character": 2}, "end": {"line": 1, "character": 5}}
    other = {"start": {"line": 4, "character": 0}, "end": {"line": 4, "character": 1}}
    assert answers.locations(None) == [] and answers.locations([]) == []
    assert answers.locations({"uri": "file:///a", "range": where}) == [("file:///a", where)]
    assert answers.locations(
        [
            {"uri": "file:///a", "range": where},
            {"uri": "file:///a", "range": where},  # twice: given once
            {"targetUri": "file:///b", "targetRange": where, "targetSelectionRange": other},
            {"uri": 3},
            "nonsense",
        ]
    ) == [("file:///a", where), ("file:///b", other)]


def test_text_for_a_popup_in_a_terminal() -> None:
    assert doc_rows("def f(a, b)\n\nAdds the two.", 20, 5) == ["def f(a, b)", "", "Adds the two."]
    assert doc_rows("one two three four five six", 10, 5) == ["one two", "three four", "five six"]
    # What does not fit ends with an ellipsis.
    assert doc_rows("a\nb\nc\nd", 10, 2) == ["a", "b…"]
    assert doc_rows("  indented line that is long", 14, 9) == [
        "  indented",
        "  line that is",
        "  long",
    ]
    assert doc_rows("x", 10, 0) == []


def at(line: int, start: int, end: int) -> dict[str, Any]:
    return {"start": {"line": line, "character": start}, "end": {"line": line, "character": end}}


NAVIGATION = {
    "textDocumentSync": 2,
    "definitionProvider": True,
    "referencesProvider": True,
    "hoverProvider": True,
}


def test_going_to_a_definition_and_back(ui: HeadlessUI, tmp_path: Path) -> None:
    (tmp_path / "lib.py").write_text("# 😀 first\ndef 😀helper():\n    pass\n")
    lib = (tmp_path / "lib.py").resolve().as_uri()
    fake = FakeServer(
        tmp_path,
        capabilities=NAVIGATION,
        # In units of UTF-16: `helper` is after `def `, and a character that counts as two.
        answers={"textDocument/definition": [{"uri": lib, "range": at(1, 6, 12)}]},
    )
    fake.install(ui)
    open_file(ui, tmp_path / "a.py", "from lib import helper\nx = 😀 + helper()\n")
    wait_value(ui, "[c.state for c in _lsp.clients(_b)] == ['running']")
    ui.eval("_p = _b.text.rindex('helper') + 2; _f.window.selections.set([(_p, _p)])")
    ui.keys("M-.")
    # What was asked: the cursor, in the server's units.
    asked = fake.wait_for("textDocument/definition")[0]
    assert asked["position"] == {"line": 1, "character": 11}
    assert asked["textDocument"] == {"uri": (tmp_path / "a.py").resolve().as_uri()}
    # The file was opened, and the cursor is on the name.
    assert value(ui, "_f.window.buffer.name") == "lib.py"
    assert where(ui) == (2, 5)
    assert value(ui, "_f.window.buffer[_f.window.cursor.pos:][:6]") == "helper"
    # The jump list brings the cursor back.
    ui.keys("M-,")
    assert value(ui, "(_f.window.buffer.name, _f.window.cursor.pos == _p)") == ("a.py", True)
    # Nothing found is said, and nothing moves.
    fake.set(answers={"textDocument/definition": None})
    ui.keys("M-.")
    assert ui.message == "No definition of helper was found"
    # Several places are listed, as references are.
    fake.set(
        answers={
            "textDocument/definition": [
                {"uri": lib, "range": at(1, 6, 12)},
                {"targetUri": lib, "targetSelectionRange": at(0, 0, 1), "targetRange": at(0, 0, 9)},
            ]
        }
    )
    ui.keys("M-.")
    listed = value(ui, "ed.buffers.get('*references*').text")
    assert listed.startswith("2 definitions of helper\n")
    assert "    1: # 😀 first\n    2: def 😀helper():\n" in listed


def test_m_dot_elsewhere_is_still_find_source(ui: HeadlessUI, tmp_path: Path) -> None:
    open_file(ui, tmp_path / "notes.txt", "words\n")
    ui.keys("M-.")
    assert ui.prompt is not None and "Find source of command" in ui.prompt
    ui.keys("C-g")


def test_references_are_listed_and_stepped_through(ui: HeadlessUI, tmp_path: Path) -> None:
    root = tmp_path / "proj"
    (root / "pkg").mkdir(parents=True)
    (root / "pkg" / "other.py").write_text("import a\n    😀 = a.helper(a.helper)\n")
    here = (root / "a.py").resolve().as_uri()
    other = (root / "pkg" / "other.py").resolve().as_uri()
    fake = FakeServer(
        tmp_path,
        capabilities=NAVIGATION,
        answers={
            "textDocument/references": [
                {"uri": other, "range": at(1, 11, 17)},
                {"uri": other, "range": at(1, 20, 26)},
                {"uri": here, "range": at(0, 4, 10)},
            ]
        },
    )
    fake.install(ui)
    ui.eval(f"_p = ed.workspaces.add({str(root)!r})")
    open_file(ui, root / "a.py", "def helper():\n    pass\n")
    wait_value(ui, "[c.state for c in _lsp.clients(_b)] == ['running']")
    ui.eval("_f.window.selections.set([(6, 6)])")
    ui.keys("M-?")
    asked = fake.wait_for("textDocument/references")[0]
    assert asked["context"] == {"includeDeclaration": True}
    listed = value(ui, "ed.buffers.get('*references*').text")
    assert listed == (
        "3 references to helper in 2 files\n"
        "\n"
        "pkg/other.py\n"
        "    2: 😀 = a.helper(a.helper)\n"
        "    2: 😀 = a.helper(a.helper)\n"
        "\n"
        "a.py\n"
        "    1: def helper():\n"
    )
    # Each use is marked in its line, by the server's range in the buffer's own counting.
    matches = value(
        ui,
        "[(lambda b: b[s.start:s.end])(ed.buffers.get('*references*')) "
        "for s in ed.buffers.get('*references*').layer('results') if s.get('face') == 'match']",
    )
    assert matches == ["helper", "helper", "helper"]
    ui.eval("_f.focus_view(_f.window)")
    ui.keys("M-g", "n")
    assert (value(ui, "_f.window.buffer.name"), where(ui)) == ("other.py", (2, 10))
    ui.keys("M-g", "n")
    assert where(ui) == (2, 19)
    ui.keys("M-g", "n")
    assert (value(ui, "_f.window.buffer.name"), where(ui)) == ("a.py", (1, 4))
    fake.set(answers={"textDocument/references": []})
    ui.keys("M-?")
    assert ui.message == "No reference to helper was found"
    ui.eval("ed.workspaces.remove(_p)")


def test_what_a_server_cannot_do_is_said(ui: HeadlessUI, tmp_path: Path) -> None:
    fake = FakeServer(tmp_path)
    fake.install(ui)
    open_file(ui, tmp_path / "a.py", "x = 1\n")
    wait_value(ui, "[c.state for c in _lsp.clients(_b)] == ['running']")
    ui.keys("M-.")
    assert ui.message == "No language server of this buffer can find a definition"
    ui.keys("M-?")
    assert ui.message == "No language server of this buffer can find references"
    ui.call("lsp.stop")
    ui.keys("M-.")
    assert ui.message == "The language server fake is not running (lsp.restart)"


def test_hover_shows_what_is_known_in_a_popup(ui: HeadlessUI, tmp_path: Path) -> None:
    fake = FakeServer(
        tmp_path,
        capabilities=NAVIGATION,
        answers={
            "textDocument/hover": {
                "contents": {"kind": "markdown", "value": "```python\ndef helper() -> int\n```\nGives a number."},
                "range": at(0, 4, 10),
            }
        },
        after={"textDocument/didOpen": [publish("$uri", diagnostic(0, 4, 10, "never used", 2))]},
    )  # fmt: skip
    fake.install(ui)
    open_file(ui, tmp_path / "a.py", "x = helper()\n")
    wait_value(ui, "len(_b.layer('diagnostics')) == 1")
    ui.eval("_f.window.selections.set([(7, 7)])")
    ui.keys("C-c", "l", "h")
    shown = ui.model.popup
    assert shown is not None and shown["items"] == [] and shown["view"] == ui.view.id
    # What is wrong there comes first, and then the documentation, without its fence.
    assert shown["doc"] == "warning: never used\n(fake)\n\ndef helper() -> int\nGives a number."
    # It is at the start of the range that the server named.
    assert (shown["line"], shown["offset"]) == (1, 4)
    hover = fake.received("textDocument/hover")[0]
    assert hover["position"] == {"line": 0, "character": 7}
    # The next command closes it.
    ui.keys("C-f")
    assert ui.model.popup is None
    # With nothing to say, that is said.
    fake.set(answers={"textDocument/hover": None})
    ui.eval("_f.window.selections.set([(1, 1)])")
    ui.keys("C-c", "l", "h")
    assert ui.message == "Nothing is known of this place" and ui.model.popup is None


def test_hover_by_the_mouse(ui: HeadlessUI, tmp_path: Path) -> None:
    fake = FakeServer(
        tmp_path,
        capabilities=NAVIGATION,
        answers={"textDocument/hover": {"contents": "about helper"}},
    )
    fake.install(ui)
    open_file(ui, tmp_path / "a.py", "x = helper()\n")
    wait_value(ui, "[c.state for c in _lsp.clients(_b)] == ['running']")
    view = ui.view.id

    def popup() -> dict[str, Any] | None:
        ui.idle()
        return ui.model.popup

    # The pointer rests on the name: the popup comes, at the start of the word.
    ui.client.notify("input.hover", view, 1, 6)
    shown = wait(popup, what="the popup of the mouse")
    assert (shown["doc"], shown["line"], shown["offset"]) == ("about helper", 1, 4)
    # It moves away: the popup goes.  No command ran, and the cursor did not move.
    ui.client.notify("input.hover", view, 0, 0)
    wait(lambda: popup() is None, what="the popup to go")
    assert where(ui) == (1, 0)
    # Nothing is asked about a space.
    asked = len(fake.received("textDocument/hover"))
    ui.client.notify("input.hover", view, 1, 2)
    ui.idle()
    assert len(fake.received("textDocument/hover")) == asked and ui.model.popup is None
    # An answer for a place that the pointer has left is not shown.
    ui.client.notify("input.hover", view, 1, 6)
    ui.client.notify("input.hover", view, 0, 0)
    fake.wait_for("textDocument/hover", asked + 1)
    assert popup() is None
    # A list that a command opened is neither replaced nor hidden by the mouse.
    ui.eval(
        "from rig.completion import Candidate as _C; "
        "_own = _f.show_popup(_f.window, 0, [_C('mine')], 0, owner='mine')"
    )
    ui.client.notify("input.hover", view, 1, 6)
    ui.client.notify("input.hover", view, 0, 0)
    ui.idle()
    assert ui.model.popup is not None and ui.model.popup["items"] == [["mine", ""]]
    ui.eval("_f.hide_popup()")
    # A view that the frame does not have is passed over.
    ui.client.notify("input.hover", 99999, 1, 6)
    ui.idle()


# -- text edits (doc/LSP.md 9.1): no engine -----------------------------------------------

from rig.lsp import edits  # noqa: E402


def test_edits_are_applied_from_the_end_and_keep_the_order_given() -> None:
    assert edits.ordered([(0, 1, "a"), (5, 6, "b"), (3, 3, "c")]) == [
        (5, 6, "b"),
        (3, 3, "c"),
        (0, 1, "a"),
    ]
    # Two inserted at one place stay in the order in which they were given.
    assert edits.apply_to_text("abcdef", [(1, 1, "X"), (1, 1, "Y"), (3, 5, "--")]) == "aXYbc--f"
    assert edits.apply_to_text("abc", [(3, 3, "!"), (0, 0, ">"), (1, 2, "")]) == ">ac!"
    # An insertion at the start of what another edit replaces is not an overlap.
    assert edits.apply_to_text("abcdef", [(2, 4, "__"), (2, 2, "+")]) == "ab+__ef"
    assert edits.apply_to_text("abc", []) == "abc"


def test_edits_that_overlap_are_refused() -> None:
    with pytest.raises(edits.EditError):
        edits.ordered([(0, 4, "x"), (2, 6, "y")])
    with pytest.raises(edits.EditError):
        edits.ordered([(3, 5, "y"), (0, 4, "x")])


def test_a_replacement_is_narrowed_to_what_differs() -> None:
    old = "import os\n\n\ndef f( a,b ):\n    return a+b\n\nprint(f(1, 2))\n"
    new = "import os\n\n\ndef f(a, b):\n    return a + b\n\nprint(f(1, 2))\n"
    found = edits.narrowed(old, new, 100)
    assert edits.apply_to_text(old, [(a - 100, b - 100, text) for a, b, text in found]) == new
    # Only the two lines in the middle are touched, and not as one piece with what is between.
    assert all(
        old.index("def") <= a - 100 and b - 100 <= old.index("\n\nprint") for a, b, _ in found
    )
    assert edits.narrowed("same", "same") == []
    assert edits.narrowed("abcXdef", "abcYYdef", 10) == [(13, 14, "YY")]
    assert edits.narrowed("aaa", "aa") == [(2, 3, "")]
    rng = random.Random(7)
    for _ in range(300):
        lines = [rng.choice(["a\n", "b\n", "cc\n", "\n", "d"]) for _ in range(rng.randrange(0, 9))]
        changed = [rng.choice([line, line, "X\n", ""]) for line in lines]
        a, b = "".join(lines), "".join(changed)
        assert edits.apply_to_text(a, edits.narrowed(a, b)) == b


def test_the_edits_of_the_protocol_in_a_texts_positions() -> None:
    text = Text("a😀b\nsecond\n")
    sent = [
        {"range": at(0, 3, 4), "newText": "B"},
        {"range": at(1, 0, 6), "newText": "2nd\r\n!"},
        {"insert": at(0, 0, 0), "replace": at(0, 0, 1), "newText": ">"},
    ]
    assert edits.spans(text, sent, positions.UTF16) == [(2, 3, "B"), (4, 10, "2nd\n!"), (0, 0, ">")]


# -- completion and signature help (doc/LSP.md 8) -----------------------------------------


def test_the_candidates_of_an_answer() -> None:
    found, incomplete = answers.completions(
        {
            "isIncomplete": True,
            "items": [
                {"label": "append", "kind": 2, "detail": "(object) ->  None", "sortText": "b"},
                {"label": "add", "kind": 3, "filterText": "plus", "labelDetails": {"detail": "(a, b)", "description": "maths"}},
                {"label": ""},
                "nonsense",
            ],
        }
    )  # fmt: skip
    assert incomplete and [(c.label, c.note, c.filter, c.sort) for c in found] == [
        ("append", "method  (object) -> None", "append", "b"),
        ("add(a, b)", "function  maths", "plus", "add"),
    ]
    assert answers.completions([{"label": "x"}])[1] is False
    assert answers.completions(None) == ([], False)


def test_candidates_are_matched_against_what_is_typed() -> None:
    found, _ = answers.completions(
        [{"label": name, "sortText": sort} for name, sort in
         [("Path", "2"), ("path", "1"), ("parse_path", "0"), ("append", "0"), ("PATH", "3")]]
    )  # fmt: skip

    def names(typed: str) -> list[str]:
        return [c.label for c in answers.matching(found, typed)]

    # As it is written first, then whatever the case, then with its characters in order.
    assert names("pa") == ["parse_path", "path", "Path", "PATH"]
    assert names("Pa") == ["Path", "parse_path", "path", "PATH"]
    assert names("pth") == ["parse_path", "path", "Path", "PATH"]
    assert names("zz") == []
    # With nothing typed, all of them, in the server's order.
    assert names("") == ["parse_path", "append", "path", "Path", "PATH"]


def test_what_accepting_a_candidate_puts_in_the_text() -> None:
    assert answers.insertion({"label": "name"}) == ("name", False, None)
    assert answers.insertion({"label": "f()", "insertText": "f($1)", "insertTextFormat": 2}) == (
        "f($1)",
        True,
        None,
    )
    assert answers.insertion(
        {"label": "x", "textEdit": {"range": at(0, 1, 2), "newText": "xy"}}
    ) == (
        "xy",
        False,
        at(0, 1, 2),
    )
    both = {"insert": at(0, 1, 2), "replace": at(0, 1, 5), "newText": "xy"}
    assert answers.insertion({"label": "x", "textEdit": both})[2] == at(0, 1, 2)
    assert (
        answers.documentation(
            {
                "detail": "def f() -> int",
                "documentation": {"kind": "markdown", "value": "Gives *one*."},
            }
        )
        == "def f() -> int\n\nGives *one*."
    )
    assert answers.documentation({"label": "x"}) == ""


def test_the_signature_of_a_call() -> None:
    sent = {
        "signatures": [
            {"label": "f(a: int)"},
            {
                "label": "f(😀: int, b: str) -> None",
                "documentation": "Does it.\n\nAt length.",
                "parameters": [
                    {"label": [2, 9]},
                    {"label": "b: str", "documentation": "The name."},
                ],
            },
        ],
        "activeSignature": 1,
        "activeParameter": 0,
    }
    # A parameter named by where it is: counted in units of UTF-16.
    assert answers.signature(sent) == "f([😀: int], b: str) -> None   (2 of 2)\nDoes it."
    sent["activeParameter"] = 1
    assert answers.signature(sent) == "f(😀: int, [b: str]) -> None   (2 of 2)\nThe name."
    sent["activeParameter"] = 7  # past the last: none is marked
    assert answers.signature(sent).startswith("f(😀: int, b: str) -> None")
    assert answers.signature({"signatures": [{"label": "g()"}]}) == "g()"
    assert answers.signature(None) == "" and answers.signature({"signatures": []}) == ""


COMPLETING = {
    "textDocumentSync": 2,
    "completionProvider": {"triggerCharacters": ["."], "resolveProvider": False},
    "signatureHelpProvider": {"triggerCharacters": ["(", ","]},
}


def shown_items(ui: HeadlessUI) -> list[list[str]] | None:
    ui.idle()
    return ui.model.popup["items"] if ui.model.popup is not None else None


def test_completion_lists_narrows_and_accepts(ui: HeadlessUI, tmp_path: Path) -> None:
    fake = FakeServer(
        tmp_path,
        capabilities=COMPLETING,
        answers={
            "textDocument/completion": [
                {"label": "pathlib", "kind": 9, "detail": "module", "documentation": "Paths as objects."},
                {
                    "label": "Path",
                    "kind": 7,
                    "sortText": "0",
                    "documentation": {"kind": "markdown", "value": "A *path*."},
                    # Its own edit, and an import at the top of the file.
                    "textEdit": {"range": at(1, 4, 6), "newText": "Path"},
                    "additionalTextEdits": [{"range": at(0, 0, 0), "newText": "from pathlib import Path\n"}],
                },
                {"label": "print", "kind": 3},
                {"label": "zip", "kind": 3},
            ]
        },
    )  # fmt: skip
    fake.install(ui)
    open_file(ui, tmp_path / "a.py", "import os\nx = pa\n")
    wait_value(ui, "[c.state for c in _lsp.clients(_b)] == ['running']")
    ui.eval("_f.window.selections.set([(16, 16)])")
    ui.keys("C-M-i")
    asked = fake.wait_for("textDocument/completion")[0]
    assert asked["position"] == {"line": 1, "character": 6}
    assert asked["context"] == {"triggerKind": 1}
    # Those that `pa` could be the start of, with the kind and the detail of each.
    assert shown_items(ui) == [["pathlib", "module  module"], ["Path", "class"]]
    shown = ui.model.popup
    assert shown is not None and (shown["line"], shown["offset"], shown["selected"]) == (2, 4, 0)
    assert shown["doc"] == "module\n\nPaths as objects."
    # The keys of the list choose; the documentation is that of the chosen one.
    ui.keys("<down>")
    assert ui.model.popup["selected"] == 1 and ui.model.popup["doc"] == "A *path*."  # type: ignore[index]
    ui.keys("C-p", "<up>")
    assert ui.model.popup["selected"] == 1  # type: ignore[index]
    # Typing narrows the list without asking the server again; deleting widens it.
    ui.type("t")
    assert shown_items(ui) == [["pathlib", "module  module"], ["Path", "class"]]
    ui.type("hl")
    assert shown_items(ui) == [["pathlib", "module  module"]]
    ui.keys("<backspace>", "<backspace>")
    assert len(shown_items(ui) or []) == 2
    assert len(fake.received("textDocument/completion")) == 1
    # Accepting puts the candidate in place of what was typed, and adds the import.
    ui.keys("<down>") if ui.model.popup["selected"] == 0 else None  # type: ignore[index]
    ui.keys("<return>")
    assert value(ui, "_b.text") == "from pathlib import Path\nimport os\nx = Path\n"
    assert ui.model.popup is None and where(ui) == (3, 8)
    # One step undoes the acceptance: the name and the import.
    ui.keys("C-/")
    assert value(ui, "_b.text") == "import os\nx = pat\n"


def test_the_list_is_closed_by_other_commands(ui: HeadlessUI, tmp_path: Path) -> None:
    fake = FakeServer(
        tmp_path,
        capabilities=COMPLETING,
        answers={"textDocument/completion": {"isIncomplete": False, "items": [{"label": "alpha"}, {"label": "also"}]}},
    )  # fmt: skip
    fake.install(ui)
    open_file(ui, tmp_path / "a.py", "al\n")
    wait_value(ui, "[c.state for c in _lsp.clients(_b)] == ['running']")
    ui.eval("_f.window.selections.set([(2, 2)])")
    ui.keys("C-M-i")
    assert shown_items(ui) == [["alpha", ""], ["also", ""]]
    ui.keys("<escape>")
    assert ui.model.popup is None and value(ui, "_b.text") == "al\n"
    # A command that is not typing closes the list and does what it always does.
    ui.keys("C-M-i", "C-a")
    assert ui.model.popup is None and where(ui) == (1, 0)
    # Typing what is not part of a name closes it too.
    ui.keys("C-e", "C-M-i")
    ui.type(" ")
    assert ui.model.popup is None and value(ui, "_b.text") == "al \n"
    # With the list gone, its keys are the buffer's again.
    ui.keys("<backspace>", "C-M-i", "C-g", "<return>")
    assert value(ui, "_b.text") == "al\n\n"
    # <tab> accepts as <return> does.
    ui.keys("<backspace>", "C-M-i", "<down>", "<tab>")
    assert value(ui, "_b.text") == "also\n"
    # No candidates, and none that match, is said.
    ui.type(" zz")
    ui.keys("C-M-i")
    assert ui.message == "No completions" and ui.model.popup is None
    fake.set(answers={"textDocument/completion": None})
    ui.keys("C-M-i")
    assert ui.message == "No completions"


def test_a_snippet_candidate_and_what_is_resolved_later(ui: HeadlessUI, tmp_path: Path) -> None:
    fake = FakeServer(
        tmp_path,
        capabilities={**COMPLETING, "completionProvider": {"resolveProvider": True}},
        answers={
            "textDocument/completion": [
                {"label": "range(…)", "filterText": "range", "insertText": "range(${1:stop})$0",
                 "insertTextFormat": 2, "data": 41},
            ],
            "completionItem/resolve": {
                "label": "range(…)", "detail": "class range", "documentation": "A sequence of numbers.",
                "additionalTextEdits": [{"range": at(0, 0, 0), "newText": "# resolved\n"}],
            },
        },
    )  # fmt: skip
    fake.install(ui)
    open_file(ui, tmp_path / "a.py", "for i in ra\n")
    wait_value(ui, "[c.state for c in _lsp.clients(_b)] == ['running']")
    ui.eval("_f.window.selections.set([(11, 11)])")
    ui.keys("C-M-i")
    # What the list did not have is asked for when the candidate is chosen.
    resolved = fake.wait_for("completionItem/resolve")[0]
    assert resolved["data"] == 41 and "_resolved" not in resolved
    wait(lambda: ui.idle() or (ui.model.popup or {}).get("doc"), what="the documentation")
    assert ui.model.popup["doc"] == "class range\n\nA sequence of numbers."  # type: ignore[index]
    ui.keys("<return>")
    # The snippet is in the text with its first stop selected, and the extra edit was made.
    assert value(ui, "_b.text") == "# resolved\nfor i in range(stop)\n"
    assert value(ui, "[(s.start, s.end) for s in _f.window.selections]") == [(26, 30)]
    ui.type("10")
    ui.keys("<tab>")
    assert value(ui, "_b.text") == "# resolved\nfor i in range(10)\n" and where(ui) == (2, 18)
    assert len(fake.received("completionItem/resolve")) == 1  # not asked twice


def test_completion_at_several_cursors(ui: HeadlessUI, tmp_path: Path) -> None:
    fake = FakeServer(
        tmp_path,
        capabilities=COMPLETING,
        answers={"textDocument/completion": [{"label": "value"}]},
    )
    fake.install(ui)
    open_file(ui, tmp_path / "a.py", "va + va\nother\n")
    wait_value(ui, "[c.state for c in _lsp.clients(_b)] == ['running']")
    ui.eval("_f.window.selections.set([(2, 2), (7, 7), (13, 13)], 1)")
    ui.keys("C-M-i", "<return>")
    # Each cursor that has the same thing typed before it; not the one that does not.
    assert value(ui, "_b.text") == "value + value\nother\n"


def test_the_list_while_typing(ui: HeadlessUI, tmp_path: Path) -> None:
    fake = FakeServer(
        tmp_path,
        capabilities=COMPLETING,
        answers={"textDocument/completion": {"isIncomplete": True, "items": [{"label": "alpha"}, {"label": "also"}]}},
    )  # fmt: skip
    fake.install(ui)
    open_file(ui, tmp_path / "a.py", "\n")
    wait_value(ui, "[c.state for c in _lsp.clients(_b)] == ['running']")
    # With the option off, typing lists nothing.
    ui.type("a")
    ui.idle()
    assert fake.received("textDocument/completion") == [] and ui.model.popup is None
    ui.eval("ed.options.lsp_complete_while_typing = True")
    ui.type("l")
    wait(lambda: shown_items(ui), what="the list")
    assert shown_items(ui) == [["alpha", ""], ["also", ""]]
    assert fake.received("textDocument/completion")[0]["context"] == {"triggerKind": 1}
    # The list was not all of them: typing on asks again, for what is typed now.
    fake.set(answers={"textDocument/completion": [{"label": "alsatian"}, {"label": "also"}]})
    ui.type("s")
    again = fake.wait_for("textDocument/completion", 2)[1]
    assert again["context"] == {"triggerKind": 3} and again["position"]["character"] == 3
    wait(lambda: shown_items(ui) == [["alsatian", ""], ["also", ""]], what="the new list")
    # The candidate that was chosen is still the chosen one in the new list.
    assert ui.model.popup["selected"] == 1  # type: ignore[index]
    ui.keys("<return>")
    assert value(ui, "_b.text") == "also\n"
    # A character that the server named asks too, and says which it was.
    ui.type(".")
    asked = fake.wait_for("textDocument/completion", 3)[2]
    assert asked["context"] == {"triggerKind": 2, "triggerCharacter": "."}
    wait(lambda: shown_items(ui), what="the list after the full stop")
    assert ui.model.popup["offset"] == 5  # type: ignore[index]
    ui.keys("<escape>")
    # An answer that comes when the cursor has gone elsewhere is not shown.
    fake.set(ignore=["textDocument/completion"])
    ui.type("x")
    fake.wait_for("textDocument/completion", 4)
    ui.keys("C-a")
    ui.eval(
        "_c = _lsp.clients(_b)[0]; [f.set_result([{'label': 'late'}]) for f in _c._waiting.values()]"
    )
    ui.idle()
    assert ui.model.popup is None
    ui.eval("ed.options.lsp_complete_while_typing = False")


def test_signature_help_while_a_call_is_typed(ui: HeadlessUI, tmp_path: Path) -> None:
    def signature(active: int) -> dict[str, Any]:
        return {
            "signatures": [{"label": "f(a, b)", "parameters": [{"label": "a"}, {"label": "b"}]}],
            "activeParameter": active,
        }

    fake = FakeServer(
        tmp_path, capabilities=COMPLETING, answers={"textDocument/signatureHelp": signature(0)}
    )
    fake.install(ui)
    open_file(ui, tmp_path / "a.py", "x = f\n")
    wait_value(ui, "[c.state for c in _lsp.clients(_b)] == ['running']")
    ui.eval("_f.window.selections.set([(5, 5)]); ed.options.auto_pair = False")

    def doc() -> str | None:
        ui.idle()
        return (ui.model.popup or {}).get("doc")

    ui.type("(")
    asked = fake.wait_for("textDocument/signatureHelp")[0]
    assert asked["context"] == {"triggerKind": 2, "isRetrigger": False, "triggerCharacter": "("}
    assert wait(doc, what="the signature") == "f([a], b)"
    shown = ui.model.popup
    assert shown is not None and shown["items"] == [] and (shown["line"], shown["offset"]) == (1, 6)
    # It is asked for again as the arguments are typed, and stays where it was.
    fake.set(answers={"textDocument/signatureHelp": signature(1)})
    ui.type("1,")
    wait(lambda: doc() == "f(a, [b])", what="the second parameter")
    assert ui.model.popup["offset"] == 6  # type: ignore[index]
    assert fake.received("textDocument/signatureHelp")[-1]["context"]["isRetrigger"] is True
    # When the server has no signature for the place, it closes.
    fake.set(answers={"textDocument/signatureHelp": None})
    ui.type("2)")
    wait(lambda: doc() is None, what="the signature to close")
    # The command shows it where no character brought it, and C-g closes it.
    fake.set(answers={"textDocument/signatureHelp": signature(0)})
    ui.keys("C-b", "C-c", "l", "s")
    assert doc() == "f([a], b)"
    ui.keys("C-g")
    assert doc() is None
    asked_so_far = len(fake.received("textDocument/signatureHelp"))
    ui.keys("C-b")
    ui.idle()
    assert len(fake.received("textDocument/signatureHelp")) == asked_so_far
    fake.set(answers={"textDocument/signatureHelp": None})
    ui.keys("C-c", "l", "s")
    assert ui.message == "No call is being written here"
    ui.eval("ed.options.unset('auto_pair')")


# -- rename, formatting and code actions (doc/LSP.md 9) -----------------------------------


def test_the_documents_of_a_workspace_edit() -> None:
    one = [{"range": at(0, 0, 1), "newText": "x"}]
    two = [{"range": at(1, 0, 1), "newText": "y"}]
    assert edits.documents({"changes": {"file:///a": one, "file:///b": []}}) == [
        ("file:///a", None, one)
    ]
    sent = {
        "documentChanges": [
            {"textDocument": {"uri": "file:///a", "version": 4}, "edits": one},
            {"textDocument": {"uri": "file:///b", "version": None}, "edits": two},
            {"textDocument": {"uri": "file:///a", "version": 4}, "edits": two},
        ],
        "changes": {"file:///ignored": one},  # `documentChanges` is the one that counts
    }
    assert edits.documents(sent) == [("file:///a", 4, one + two), ("file:///b", None, two)]
    assert edits.documents(None) == [] and edits.documents({}) == []
    with pytest.raises(edits.EditError, match="asked to rename a file"):
        edits.documents(
            {"documentChanges": [{"kind": "rename", "oldUri": "file:///a", "newUri": "file:///b"}]}
        )


def test_the_actions_of_an_answer() -> None:
    found = answers.actions(
        [
            {"title": "Organize imports", "kind": "source.organizeImports"},
            {"title": "Cannot", "disabled": {"reason": "not here"}},
            {"title": "Fix it", "kind": "quickfix", "isPreferred": True},
            {"title": "Run", "command": "server.run", "arguments": [1]},
            {"kind": "quickfix"},
        ]
    )
    # The one that the server prefers is first; the disabled and the nameless are left out.
    assert [(title, kind) for title, kind, _ in found] == [
        ("Fix it", "quickfix"),
        ("Organize imports", "source.organizeImports"),
        ("Run", ""),
    ]
    assert answers.command_of(found[2][2]) == ("server.run", [1])
    assert answers.command_of({"title": "t", "command": {"title": "c", "command": "x"}}) == (
        "x",
        [],
    )
    assert answers.command_of({"title": "t", "edit": {}}) is None
    assert answers.actions(None) == []


EDITING = {
    "textDocumentSync": 2,
    "renameProvider": {"prepareProvider": True},
    "documentFormattingProvider": True,
    "codeActionProvider": {"resolveProvider": True},
    "executeCommandProvider": {"commands": ["fake.fix"]},
}


def answer_prompt(ui: HeadlessUI, text: str) -> None:
    """Put TEXT in place of what the prompt holds, and accept it."""
    assert ui.prompt is not None
    ui.keys("C-a", "C-k")
    ui.type(text)
    ui.keys("<return>")


def test_rename_changes_open_buffers_and_files(ui: HeadlessUI, tmp_path: Path) -> None:
    (tmp_path / "other.py").write_text("from a import helper\nhelper()\n")
    here = (tmp_path / "a.py").resolve().as_uri()
    other = (tmp_path / "other.py").resolve().as_uri()
    fake = FakeServer(
        tmp_path,
        capabilities=EDITING,
        answers={
            "textDocument/prepareRename": {"range": at(0, 4, 10), "placeholder": "helper"},
            "textDocument/rename": {
                "documentChanges": [
                    {
                        "textDocument": {"uri": here, "version": 1},
                        "edits": [
                            {"range": at(0, 4, 10), "newText": "assist"},
                            {"range": at(2, 0, 6), "newText": "assist"},
                        ],
                    },
                    {
                        "textDocument": {"uri": other, "version": None},
                        "edits": [
                            {"range": at(0, 14, 20), "newText": "assist"},
                            {"range": at(1, 0, 6), "newText": "assist"},
                        ],
                    },
                ]
            },
        },
    )
    fake.install(ui)
    open_file(ui, tmp_path / "a.py", "def helper():\n    pass\nhelper()\n")
    wait_value(ui, "[c.state for c in _lsp.clients(_b)] == ['running']")
    ui.eval("_f.window.selections.set([(6, 6)])")
    ui.keys("<f2>")
    # The present name is offered.
    assert ui.prompt is not None and "Rename helper to:" in ui.prompt and "helper" in ui.prompt
    answer_prompt(ui, "assist")
    asked = fake.wait_for("textDocument/rename")[0]
    assert asked["newName"] == "assist" and asked["position"] == {"line": 0, "character": 6}
    assert value(ui, "_b.text") == "def assist():\n    pass\nassist()\n"
    # The file that was not open is open now, changed, and not saved.
    assert value(ui, "(ed.buffers.get('other.py').text, ed.buffers.get('other.py').modified)") == (
        "from a import assist\nassist()\n",
        True,
    )
    assert (tmp_path / "other.py").read_text() == "from a import helper\nhelper()\n"
    assert ui.message == (
        "Renamed helper to assist: 4 places in 2 buffers; 1 was opened for it and is not saved"
    )
    # One step undoes all of it in a buffer.
    ui.keys("C-/")
    assert value(ui, "_b.text") == "def helper():\n    pass\nhelper()\n"
    # The same name, or none, renames nothing.
    ui.keys("C-c", "l", "r")
    ui.keys("<return>")
    assert ui.message == "Not renamed" and len(fake.received("textDocument/rename")) == 1


def test_a_rename_that_cannot_be_made_changes_nothing(ui: HeadlessUI, tmp_path: Path) -> None:
    here = (tmp_path / "a.py").resolve().as_uri()
    gone = (tmp_path / "gone.py").resolve().as_uri()
    change = [{"range": at(0, 0, 1), "newText": "y"}]
    fake = FakeServer(
        tmp_path,
        capabilities={**EDITING, "renameProvider": True},
        answers={
            "textDocument/rename": {
                "documentChanges": [
                    {"textDocument": {"uri": here, "version": 1}, "edits": change},
                    {"textDocument": {"uri": gone, "version": None}, "edits": change},
                ]
            }
        },
    )
    fake.install(ui)
    open_file(ui, tmp_path / "a.py", "x = 1\n")
    wait_value(ui, "[c.state for c in _lsp.clients(_b)] == ['running']")

    def rename() -> str:
        ui.eval("_f.focus_view(_f.window); _f.window.selections.set([(0, 0)])")
        ui.keys("<f2>")
        answer_prompt(ui, "y")
        return ui.message

    # One of the files is not there: the buffer that could be changed is not changed either.
    assert "gone.py, which is not there" in rename()
    assert value(ui, "_b.text") == "x = 1\n"
    # Edits of a version that the buffer is no longer at.
    fake.set(answers={"textDocument/rename": {"documentChanges": [
        {"textDocument": {"uri": here, "version": 7}, "edits": change}]}})  # fmt: skip
    assert rename() == "a.py has changed since the language server looked at it"
    # Edits that overlap, and an edit that would rename a file.
    both = [*change, {"range": at(0, 0, 3), "newText": "z"}]
    fake.set(answers={"textDocument/rename": {"changes": {here: both}}})
    assert rename() == "The language server sent edits that overlap"
    fake.set(
        answers={"textDocument/rename": {"documentChanges": [{"kind": "delete", "uri": here}]}}
    )
    assert rename() == "The language server asked to delete a file, which Rig does not do"
    fake.set(answers={"textDocument/rename": None})
    assert rename() == "The language server found nothing to rename for x"
    assert value(ui, "_b.text") == "x = 1\n"
    # A place that the server says cannot be renamed is refused before the name is asked for.
    fake.set(capabilities=EDITING, answers={"textDocument/prepareRename": None})
    ui.call("lsp.restart")
    wait_value(ui, "[c.state for c in _lsp.clients(_b)] == ['running']")
    ui.keys("<f2>")
    assert ui.message == "What the cursor is on cannot be renamed" and ui.prompt is None


def test_formatting_the_buffer_and_the_selection(ui: HeadlessUI, tmp_path: Path) -> None:
    source = "import os\ndef f( a,b ):\n    return a+b\n\nprint( f(1,2) )\n"
    formatted = "import os\n\n\ndef f(a, b):\n    return a + b\n\n\nprint(f(1, 2))\n"
    fake = FakeServer(
        tmp_path,
        capabilities=EDITING,
        # As many formatters answer: one edit that replaces the whole text.
        answers={"textDocument/formatting": [{"range": at(0, 0, 0) | {"end": {"line": 5, "character": 0}}, "newText": formatted}]},
    )  # fmt: skip
    fake.install(ui)
    open_file(ui, tmp_path / "a.py", source)
    wait_value(ui, "[c.state for c in _lsp.clients(_b)] == ['running']")
    # The cursor is in `return`, in a line that is changed only after it.
    ui.eval("_p = _b.text.index('turn'); _f.window.selections.set([(_p, _p)])")
    ui.keys("C-c", "l", "f")
    assert value(ui, "_b.text") == formatted
    asked = fake.received("textDocument/formatting")[0]
    assert asked["options"] == {"tabSize": 4, "insertSpaces": True}  # Python mode's
    # The cursor is where it was in the text, though the whole text was replaced.
    assert value(ui, "_b[_f.window.cursor.pos:][:4]") == "turn"
    assert ui.message.startswith("Formatted: ")
    ui.keys("C-/")
    assert value(ui, "_b.text") == source  # one step
    ui.keys("M-/")  # redo
    fake.set(answers={"textDocument/formatting": []})
    ui.keys("C-c", "l", "f")
    assert ui.message == "Already formatted"
    # A server that formats a part is given the selection.
    fake.set(
        capabilities={**EDITING, "documentRangeFormattingProvider": True},
        answers={"textDocument/rangeFormatting": [{"range": at(0, 0, 6), "newText": "IMPORT"}]},
    )
    ui.call("lsp.restart")
    wait_value(ui, "[c.state for c in _lsp.clients(_b)] == ['running']")
    ui.eval("_f.window.selections.set([(0, 9)])")
    ui.keys("C-c", "l", "f")
    assert fake.wait_for("textDocument/rangeFormatting")[0]["range"] == at(0, 0, 9)
    assert value(ui, "_b.text").startswith("IMPORT os\n")


def test_formatting_on_save(ui: HeadlessUI, tmp_path: Path) -> None:
    fake = FakeServer(
        tmp_path,
        capabilities=EDITING,
        answers={"textDocument/formatting": [{"range": at(0, 1, 4), "newText": " = "}]},
    )
    fake.install(ui)
    open_file(ui, tmp_path / "a.py", "x   1\n")
    wait_value(ui, "[c.state for c in _lsp.clients(_b)] == ['running']")
    # With the option off, saving formats nothing.
    ui.eval("_b.insert(len(_b), '#\\n')")
    ui.keys("C-x", "C-s")
    assert (tmp_path / "a.py").read_text() == "x   1\n#\n"
    assert fake.received("textDocument/formatting") == []
    ui.eval("ed.options.lsp_format_on_save = True; _b.insert(len(_b), '#\\n')")
    ui.keys("C-x", "C-s")
    assert (tmp_path / "a.py").read_text() == "x = 1\n#\n#\n"
    # The server was told of the text as it was written.
    fake.wait_for("textDocument/didSave", 2)
    assert fake.text() == "x = 1\n#\n#\n"
    # A server that does not answer is not waited for: the file is saved as it is.
    fake.set(ignore=["textDocument/formatting"])
    ui.eval("import rig.std.lsp as _std; _std.SAVE_TIMEOUT = 0.2; _b.insert(len(_b), 'y=2\\n')")
    ui.keys("C-x", "C-s")
    assert (tmp_path / "a.py").read_text() == "x = 1\n#\n#\ny=2\n"
    assert value(ui, "any('Saved without formatting' in m for m in ed.messages)")
    ui.eval("_std.SAVE_TIMEOUT = 2.0; ed.options.lsp_format_on_save = False")


def test_code_actions_are_listed_and_done(ui: HeadlessUI, tmp_path: Path) -> None:
    here = (tmp_path / "a.py").resolve().as_uri()
    wrong = diagnostic(0, 7, 9, "os is not used", 2, code="F401")
    fake = FakeServer(
        tmp_path,
        capabilities=EDITING,
        after={
            "textDocument/didOpen": [publish("$uri", wrong)],
            # The command of the second action has the server ask for an edit.
            "workspace/executeCommand": [
                {"id": "$next", "method": "workspace/applyEdit", "params": {
                    "label": "Sorted", "edit": {"changes": {here: [{"range": at(0, 0, 0), "newText": "# sorted\n"}]}}}},
            ],
        },
        answers={
            "textDocument/codeAction": [
                {"title": "Sort imports", "kind": "source.organizeImports", "command": {"title": "Sort", "command": "fake.fix", "arguments": [here]}},
                {"title": "Not now", "disabled": {"reason": "no"}},
                {"title": "Remove the import", "kind": "quickfix", "isPreferred": True, "data": 7},
            ],
            "codeAction/resolve": {
                "title": "Remove the import", "kind": "quickfix",
                "edit": {"changes": {here: [{"range": {"start": {"line": 0, "character": 0}, "end": {"line": 1, "character": 0}}, "newText": ""}]}},
            },
        },
    )  # fmt: skip
    fake.install(ui)
    open_file(ui, tmp_path / "a.py", "import os\nx = 1\n")
    wait_value(ui, "len(_b.layer('diagnostics')) == 1")
    ui.eval("_f.window.selections.set([(8, 8)])")
    ui.keys("C-c", "l", "a")
    asked = fake.wait_for("textDocument/codeAction")[0]
    # The server is given back what it said is wrong at the place.
    assert asked["context"]["diagnostics"] == [wrong] and asked["range"] == at(0, 8, 8)
    assert shown_items(ui) == [
        ["Remove the import", "quickfix"],
        ["Sort imports", "source.organizeImports"],
    ]
    assert (ui.model.popup["line"], ui.model.popup["offset"]) == (1, 8)  # type: ignore[index]
    # The first has no edit yet: it is asked for, and made.
    ui.keys("<return>")
    assert fake.wait_for("codeAction/resolve")[0]["data"] == 7
    assert value(ui, "_b.text") == "x = 1\n" and ui.model.popup is None
    assert ui.message == "Remove the import: 1 place in 1 buffer"
    # The second is a command, which the server runs, and for which it asks for an edit.
    ui.keys("C-c", "l", "a", "<down>", "<return>")
    assert fake.wait_for("workspace/executeCommand")[0] == {
        "command": "fake.fix",
        "arguments": [here],
    }
    wait_value(ui, "_b.text == '# sorted\\nx = 1\\n'")
    answered = wait(
        lambda: [e for e in fake.entries() if "method" not in e and e.get("id", 0) > 1000],
        what="the answer to applyEdit",
    )
    assert answered[0]["result"] == {"applied": True}
    assert value(ui, "'Sorted: 1 place in 1 buffer' in ed.messages")
    # Another command closes the list, and nothing is done.
    ui.keys("C-c", "l", "a", "C-f")
    assert ui.model.popup is None and value(ui, "_b.text") == "# sorted\nx = 1\n"
    ui.keys("C-c", "l", "a", "<escape>")
    assert ui.model.popup is None
    fake.set(answers={"textDocument/codeAction": []})
    ui.keys("C-c", "l", "a")
    assert ui.message == "No actions are offered here"


# -- what the review found (doc/LSP.md 13) ------------------------------------------------


def test_the_places_of_an_answer_after_more_was_typed() -> None:
    from rig.text.buffer import Buffer

    buffer = Buffer("t", "import os\nx = 😀pa; y = 1\n")
    asked = buffer.text.index("pa") + 2
    then = positions.Then(buffer, asked, positions.UTF16)
    name = at(1, 6, 8)  # `pa`, after a character that is two units
    rest = at(1, 10, 11)  # `y`
    assert then.span(name, typed_inside=True) == (asked - 2, asked)
    buffer.insert(asked, "th")
    buffer.delete(asked + 1, asked + 2)
    assert then.valid and (then.start, then.end) == (asked, asked + 1)
    # The range that is completed has what was typed in it; another range is after it.
    assert buffer[slice(*then.span(name, typed_inside=True))] == "pat"
    assert buffer[slice(*then.span(rest, typed_inside=False))] == "y"
    # An insertion at the place that was asked about goes after what was typed there.
    assert then.span(at(1, 8, 8), typed_inside=False) == (asked + 1, asked + 1)
    assert then.span(at(1, 8, 8), typed_inside=True) == (asked, asked + 1)
    # Other lines are as they were.
    assert buffer[slice(*then.span(at(0, 7, 9), typed_inside=False))] == "os"
    # A change anywhere else leaves the places unknown, and it stops listening.
    buffer.insert(0, "#")
    assert not then.valid
    other = positions.Then(buffer, 3)
    buffer.insert(3, "a\nb")  # a line break is not what is typed of a name
    assert not other.valid
    last = positions.Then(buffer, 3)
    buffer.delete(2, 3)  # before the place that was asked about
    assert not last.valid


def test_a_file_uri_with_a_percent_sign_in_the_name(tmp_path: Path) -> None:
    from rig.lsp import path_of, uri_of

    for name in ("a%20b.py", "100%.py", "sp ace.py", "ü😀.py"):
        file = tmp_path / name
        assert path_of(uri_of(file)) == file
    assert path_of("file:///tmp/a%2520b.py") == Path("/tmp/a%20b.py")
    assert path_of("untitled:Untitled-1") is None


def test_text_from_elsewhere_in_a_terminal() -> None:
    from rig.frontends.session import cut_cells, fit_cells, printable
    from rig.text.graphemes import text_width

    # Nothing that a terminal would act on is left in the text.
    hostile = "safe\x1b[2J\x1b]52;c;AAAA\x07 and\x9b31m more\x7f\r"
    for row in doc_rows(hostile, 60, 5):
        assert row.isprintable(), row
    assert doc_rows("a\x1b[31mb", 20, 5) == ["a^[[31mb"]
    assert printable("tab\there") == "tab^Ihere" and printable("plain") == "plain"
    # A line ending of two characters is one line ending.
    assert doc_rows("one\r\ntwo\rthree", 20, 5) == ["one", "two", "three"]
    # Rows are measured in the columns of a terminal: these take two each.
    rows = doc_rows("日本語のテキスト です。 長い文章", 8, 9)
    assert rows == ["日本語の", "テキスト", "です。", "長い文章"]
    assert all(text_width(row) <= 8 for row in rows)
    assert doc_rows("日本語\n二\n三", 6, 2) == ["日本語", "二…"]
    assert doc_rows("漢字漢字漢字", 5, 1) == ["漢字…"]
    assert cut_cells("a漢字", 2) == ("a", "漢字") and cut_cells("abc", 0) == ("", "abc")
    assert fit_cells("漢字", 6) == "漢字  " and fit_cells("漢字", 3) == "漢 "


def test_a_candidate_replaces_what_is_after_the_cursor_too(ui: HeadlessUI, tmp_path: Path) -> None:
    fake = FakeServer(
        tmp_path,
        capabilities=COMPLETING,
        answers={
            "textDocument/completion": [
                {"label": "foo_bar", "textEdit": {"range": at(0, 4, 10), "newText": "foo_bar"}},
                {"label": "foo_baz", "textEdit": {"range": at(0, 4, 10), "newText": "foo_baz"}},
            ]
        },
    )
    fake.install(ui)
    open_file(ui, tmp_path / "a.py", "x = foobar\nfoobar\n")
    wait_value(ui, "[c.state for c in _lsp.clients(_b)] == ['running']")
    # The cursor is in the middle of a name, and the server's range is all of the name.
    ui.eval("_f.window.selections.set([(6, 6)])")
    ui.keys("C-M-i")
    assert len(shown_items(ui) or []) == 2
    ui.type("o")  # typed after the server was asked: the range is of the text as it was
    ui.keys("<return>")
    assert value(ui, "_b.text") == "x = foo_bar\nfoobar\n" and where(ui) == (1, 11)
    # The other cursors that are in the same place of the same name get the same.
    ui.eval("_b.replace(0, len(_b), 'x = foobar\\nfoobar\\n')")
    ui.eval("_f.window.selections.set([(6, 6), (13, 13)], 0)")
    ui.keys("C-M-i", "<return>")
    assert value(ui, "_b.text") == "x = foo_bar\nfoo_bar\n"


def test_an_import_that_is_added_where_the_candidate_starts(ui: HeadlessUI, tmp_path: Path) -> None:
    fake = FakeServer(
        tmp_path,
        capabilities=COMPLETING,
        answers={
            "textDocument/completion": [
                {
                    "label": "Path",
                    "textEdit": {"range": at(0, 0, 2), "newText": "Path"},
                    "additionalTextEdits": [{"range": at(0, 0, 0), "newText": "from pathlib import Path\n"}],
                }
            ]
        },
    )  # fmt: skip
    fake.install(ui)
    open_file(ui, tmp_path / "a.py", "Pa\n")
    wait_value(ui, "[c.state for c in _lsp.clients(_b)] == ['running']")
    ui.eval("_f.window.selections.set([(2, 2)])")
    ui.keys("C-M-i", "<return>")
    assert value(ui, "_b.text") == "from pathlib import Path\nPath\n" and where(ui) == (2, 4)


def test_edits_elsewhere_are_of_the_text_as_it_was_asked_about(
    ui: HeadlessUI, tmp_path: Path
) -> None:
    def answer(line: int, note: str, typed: int = 2) -> list[dict[str, Any]]:
        # The name starts at 4 and has TYPED characters; `y` is 2 after its end.
        change = at(line, 6 + typed, 7 + typed)
        return [
            {
                "label": "Path",
                "detail": note,
                "textEdit": {"range": at(line, 4, 4 + typed), "newText": "Path"},
                "additionalTextEdits": [{"range": change, "newText": "z"}],
            }
        ]

    fake = FakeServer(
        tmp_path, capabilities=COMPLETING, answers={"textDocument/completion": answer(0, "first")}
    )
    fake.install(ui)
    open_file(ui, tmp_path / "a.py", "x = pa; y = 1\n")
    wait_value(ui, "[c.state for c in _lsp.clients(_b)] == ['running']")
    ui.eval("_f.window.selections.set([(6, 6)])")
    ui.keys("C-M-i")
    # What is typed after the question moves the place of the other edit, which
    # is after the cursor on the same line.
    ui.type("t")
    ui.keys("<return>")
    assert value(ui, "_b.text") == "x = Path; z = 1\n"
    # A change somewhere else leaves the places of the answer unknown.  The
    # candidate still goes where the name was typed, and the user is told
    # that the rest was left out.
    ui.keys("C-/")
    assert value(ui, "_b.text") == "x = pat; y = 1\n"
    ui.keys("C-M-i")
    assert len(shown_items(ui) or []) == 1
    ui.eval("_b.insert(0, '# top\\n')")
    ui.keys("<return>")
    assert value(ui, "_b.text") == "# top\nx = Path; y = 1\n"
    assert "was not added" in ui.message
    # Typing after such a change asks the server again, and its new answer is used.
    ui.keys("C-/")
    ui.eval("_f.window.selections.set([(13, 13)])")
    ui.keys("<backspace>", "C-M-i")
    asked = len(fake.wait_for("textDocument/completion", 3))
    ui.eval("_b.insert(0, '# more\\n')")
    fake.set(answers={"textDocument/completion": answer(2, "second", typed=3)})
    ui.type("t")
    again = fake.wait_for("textDocument/completion", asked + 1)[-1]
    assert again["context"] == {"triggerKind": 1} and again["position"] == {"line": 2, "character": 7}  # fmt: skip
    wait(lambda: shown_items(ui) == [["Path", "second"]], what="the new list")
    ui.keys("<return>")
    assert value(ui, "_b.text") == "# more\n# top\nx = Path; z = 1\n"


def test_a_list_that_is_not_all_is_asked_for_again_when_nothing_matches(
    ui: HeadlessUI, tmp_path: Path
) -> None:
    some = {"isIncomplete": True, "items": [{"label": "alpha"}, {"label": "also"}]}
    fake = FakeServer(tmp_path, capabilities=COMPLETING, answers={"textDocument/completion": some})
    fake.install(ui)
    open_file(ui, tmp_path / "a.py", "a\n")
    wait_value(ui, "[c.state for c in _lsp.clients(_b)] == ['running']")
    ui.eval("_f.window.selections.set([(1, 1)])")
    ui.keys("C-M-i")
    assert shown_items(ui) == [["alpha", ""], ["also", ""]]
    # None of the list matches what is typed now, but the list was not all of them.
    fake.set(answers={"textDocument/completion": [{"label": "axolotl"}]})
    ui.type("x")
    again = fake.wait_for("textDocument/completion", 2)[1]
    assert again["context"] == {"triggerKind": 3} and again["position"]["character"] == 2
    wait(lambda: shown_items(ui) == [["axolotl", ""]], what="the list of what matches")
    ui.keys("<return>")
    assert value(ui, "_b.text") == "axolotl\n"
    # A new answer that has nothing closes the list.
    fake.set(answers={"textDocument/completion": some})
    ui.keys("C-/", "<backspace>", "C-M-i")
    assert shown_items(ui) == [["alpha", ""], ["also", ""]]
    fake.set(answers={"textDocument/completion": {"isIncomplete": True, "items": []}})
    ui.type("q")
    fake.wait_for("textDocument/completion", 4)
    wait_value(ui, "not __import__('rig.std.lsp').std.lsp._completing")
    assert ui.model.popup is None


def test_a_list_that_the_user_gave_up_does_not_come_later(ui: HeadlessUI, tmp_path: Path) -> None:
    fake = FakeServer(
        tmp_path,
        capabilities=COMPLETING,
        ignore=["textDocument/completion", "textDocument/signatureHelp"],
    )
    fake.install(ui)
    open_file(ui, tmp_path / "a.py", "\n")
    wait_value(ui, "[c.state for c in _lsp.clients(_b)] == ['running']")
    ui.eval("ed.options.lsp_complete_while_typing = True; _c = _lsp.clients(_b)[0]")
    answer = "[f.set_result({}) for f in _c._waiting.values() if not f.done()]"
    try:
        # The list is asked for while a name is typed, and C-g says that it is not wanted.
        ui.type("a")
        fake.wait_for("textDocument/completion")
        ui.keys("C-g")
        ui.eval(answer.format("[{'label': 'late'}]"))
        ui.idle()
        assert ui.model.popup is None
        # Typing on asks again, and that list is shown.
        ui.type("l")
        fake.wait_for("textDocument/completion", 2)
        ui.eval(answer.format("[{'label': 'alpha'}]"))
        wait(lambda: shown_items(ui) == [["alpha", ""]], what="the list")
        ui.keys("<escape>")
        # The same goes for the parameters of a call.
        ui.type("(")
        fake.wait_for("textDocument/signatureHelp")
        ui.keys("C-g")
        ui.eval(answer.format("{'signatures': [{'label': 'al(x)'}]}"))
        ui.idle()
        assert ui.model.popup is None
    finally:
        ui.eval("ed.options.lsp_complete_while_typing = False")


def test_restart_reads_the_options_again(ui: HeadlessUI, tmp_path: Path) -> None:
    fake = FakeServer(tmp_path)
    fake.install(ui)
    open_file(ui, tmp_path / "a.py", "x = 1\n")
    open_file(ui, tmp_path / "b.py", "y = 2\n")
    wait_value(ui, "[c.state for c in _lsp.clients(_b)] == ['running']")
    # Another command for the same server: `lsp.restart` runs that one.
    other = FakeServer(tmp_path, "second")
    ui.eval(f"ed.options.lsp_commands = {{'fake': {other.argv!r}}}")
    ui.call("lsp.restart")
    fake.wait_for("exit")
    other.wait_for("initialize")
    wait_value(ui, "[c.state for c in _lsp.clients(_b)] == ['running']")
    assert value(ui, "_lsp.clients(_b)[0].argv") == other.argv
    # The other buffer that the server had is one that the new process has too.
    assert len(other.wait_for("textDocument/didOpen", 2)) == 2
    # A server that the options no longer name is stopped and not started.
    third = FakeServer(tmp_path, "third")
    third.install(ui)
    ui.call("lsp.restart")
    other.wait_for("exit")
    third.wait_for("initialize")
    wait_value(ui, "[c.state for c in _lsp.clients(_b)] == ['running']")
    assert value(ui, "[c.name for c in _m.running.values()]") == ["third"]
    assert len(fake.received("initialize")) == 1 and len(other.received("initialize")) == 1
    ui.eval("ed.options.lsp_commands = {}")


def test_a_project_that_is_opened_around_a_file(ui: HeadlessUI, tmp_path: Path) -> None:
    fake = FakeServer(tmp_path)
    fake.install(ui)
    root = tmp_path / "proj"
    (root / "pkg").mkdir(parents=True)
    open_file(ui, root / "pkg" / "a.py", "x = 1\n")
    wait_value(ui, "[c.state for c in _lsp.clients(_b)] == ['running']")
    # In no project, the server runs in the file's own directory.
    assert fake.received("initialize")[0]["rootUri"] == (root / "pkg").resolve().as_uri()
    ui.eval(f"_p = ed.workspaces.add({str(root)!r})")
    # The file is in a project now: its server is one that runs in the project's root.
    started = fake.wait_for("initialize", 2)
    assert started[1]["rootUri"] == root.resolve().as_uri()
    wait_value(ui, "[c.state for c in _lsp.clients(_b)] == ['running']")
    assert value(ui, "[str(c.root) for c in _m.running.values()]") == [str(root.resolve())]
    fake.wait_for("exit")  # the one that ran in the file's directory
    assert has_mode(ui)
    ui.eval("ed.workspaces.remove(_p)")


def test_a_project_whose_root_already_has_a_server(ui: HeadlessUI, tmp_path: Path) -> None:
    fake = FakeServer(
        tmp_path,
        after={"textDocument/didOpen": [publish("$uri", diagnostic(0, 0, 1, "wrong", 1))]},
    )
    fake.install(ui)
    root = tmp_path / "proj"
    root.mkdir()
    # A file that is in no project, in the directory that a project will have as its root.
    open_file(ui, root / "a.py", "x = 1\n")
    wait_value(ui, "len(_b.layer('diagnostics')) == 1")
    counts = "__import__('rig.lsp.diagnostics').lsp.diagnostics.counts"
    assert value(ui, f"{counts}(ed, ed.workspaces.none)") == (1, 0)
    ui.eval(f"_p = ed.workspaces.add({str(root)!r})")
    # The server goes on, and it is the project's now: so is what it says is wrong.
    assert value(ui, f"({counts}(ed, _p), {counts}(ed, ed.workspaces.none))") == ((1, 0), (0, 0))
    assert len(fake.received("initialize")) == 1
    # It is stopped when the project is closed, and not when its last buffer is.
    ui.eval("ed.buffers.kill(_b)")
    fake.wait_for("textDocument/didClose")
    ui.idle()
    assert value(ui, "[c.state for c in _m.running.values()]") == ["running"]
    ui.eval("ed.workspaces.remove(_p)")
    fake.wait_for("exit")
    assert value(ui, "len(_m.running)") == 0


def test_a_server_that_is_taken_out_of_the_table_is_stopped(ui: HeadlessUI, tmp_path: Path) -> None:
    fake = FakeServer(tmp_path)
    fake.install(ui)
    open_file(ui, tmp_path / "a.py", "x = 1\n")
    wait_value(ui, "[c.state for c in _lsp.clients(_b)] == ['running']")
    # What removes a registration, as it is called when an extension is unloaded.
    ui.eval(
        "from rig.ownership import ownership as _o; "
        "_o._records[_o.owner_of('language server', 'fake')][('language server', 'fake')][0]()"
    )
    fake.wait_for("exit")
    assert value(ui, "('fake' in _lsp.servers.servers, len(_m.running))") == (False, 0)
    assert not has_mode(ui)
    # One that is put in the table is told of the buffers that it serves.
    fake.install(ui)
    fake.wait_for("initialize", 2)
    wait_value(ui, "[c.state for c in _lsp.clients(_b)] == ['running']")
    assert has_mode(ui)


def test_the_list_of_diagnostics_goes_to_the_character(ui: HeadlessUI, tmp_path: Path) -> None:
    # The fake server counts in units of UTF-16, and each face here is two.
    fake = FakeServer(
        tmp_path,
        after={"textDocument/didOpen": [publish("$uri", diagnostic(0, 7, 10, "not defined", 1))]},
    )
    fake.install(ui)
    root = tmp_path / "proj"
    root.mkdir()
    ui.eval(f"_p = ed.workspaces.add({str(root)!r})")
    open_file(ui, root / "a.py", "😀😀 = bad\n")
    wait_value(ui, "len(_b.layer('diagnostics')) == 1")
    assert marked(ui) == [("bad", "diagnostic-error", "fake")]
    ui.keys("C-c", "l", "d")
    ui.eval("_w.frame.focus_view(_w)")
    ui.keys("M-<", "M-g", "n")
    assert (value(ui, "ed.window.buffer.name"), where(ui)) == ("a.py", (1, 5))
    ui.call("lsp.stop")
    ui.eval("ed.workspaces.remove(_p)")


def test_actions_are_asked_for_of_a_server_that_was_starting(
    ui: HeadlessUI, tmp_path: Path
) -> None:
    fake = FakeServer(
        tmp_path,
        capabilities=EDITING,
        delay={"initialize": 0.5},
        answers={"textDocument/codeAction": [{"title": "Fix it", "kind": "quickfix"}]},
    )
    fake.install(ui)
    open_file(ui, tmp_path / "a.py", "x = 1\n")
    wait_value(ui, "[c.state for c in _lsp.clients(_b)] == ['starting']")
    ui.keys("C-c", "l", "a")
    fake.wait_for("textDocument/codeAction")
    assert [item[0] for item in shown_items(ui) or []] == ["Fix it"]
    ui.keys("<escape>")


def test_a_snippet_at_several_cursors(ui: HeadlessUI, tmp_path: Path) -> None:
    fake = FakeServer(
        tmp_path,
        capabilities=COMPLETING,
        answers={
            "textDocument/completion": [
                {"label": "range(…)", "filterText": "range", "insertText": "range(${1:stop})$0", "insertTextFormat": 2}
            ]
        },
    )  # fmt: skip
    fake.install(ui)
    open_file(ui, tmp_path / "a.py", "ra + ra\n")
    wait_value(ui, "[c.state for c in _lsp.clients(_b)] == ['running']")
    ui.eval("_f.window.selections.set([(2, 2), (7, 7)], 1)")
    ui.keys("C-M-i", "<return>")
    # The other cursor gets the text of the snippet, and none of its syntax.
    assert value(ui, "_b.text") == "range(stop) + range(stop)\n"


# -- real servers, where they are installed -----------------------------------------------

import shutil  # noqa: E402

PYRIGHT = shutil.which("basedpyright-langserver") or shutil.which("pyright-langserver")
RUFF = shutil.which("ruff")

SOURCE = (
    "import os\n"
    "\n"
    "\n"
    "def helper(count: int) -> str:\n"
    '    """Gives a string of crosses."""\n'
    "    return 'x' * count\n"
    "\n"
    "\n"
    "value: int = helper(2)\n"
    "hel\n"
)


@pytest.mark.skipif(PYRIGHT is None, reason="pyright is not installed")
def test_with_a_real_pyright(ui: HeadlessUI, tmp_path: Path) -> None:
    ui.eval("ed.options.lsp_servers = {'python': ['pyright']}; ed.options.lsp_enabled = True")
    open_file(ui, tmp_path / "a.py", SOURCE)
    wait_value(ui, "[c.state for c in _lsp.clients(_b)] == ['running']", timeout=90)
    # A string is given to a name that is declared a number: pyright says so, at `helper(2)`.
    wait_value(
        ui,
        "[_b[s.start:s.end] for s in _b.layer('diagnostics') if s.get('face') == 'diagnostic-error']",
        timeout=90,
    )
    assert "helper(2)" in value(ui, "[_b[s.start:s.end] for s in _b.layer('diagnostics')]")
    assert "✕" in status_right(ui)  # that one, and the name on the last line that is not defined
    # The definition of the name in the call.
    ui.eval("_p = _b.text.index('helper(2)') + 2; _f.window.selections.set([(_p, _p)])")
    ui.keys("M-.")
    assert where(ui) == (4, 4)
    ui.keys("M-,")
    assert value(ui, "_f.window.cursor.pos == _p")
    # What is known of it.
    ui.keys("C-c", "l", "h")
    shown = ui.model.popup
    assert (
        shown is not None
        and "helper" in shown["doc"]
        and "Gives a string of crosses." in shown["doc"]
    )
    # Its uses: the definition and the call.
    ui.keys("M-?")
    listed = value(ui, "ed.buffers.get('*references*').text")
    assert listed.startswith("2 references to helper in 1 file\n")
    # Completion of what is typed on the last line.
    ui.eval(
        "_f.focus_view(_f.window); _f.window.show(_b); _e = len(_b) - 1; _f.window.selections.set([(_e, _e)])"
    )
    ui.keys("C-M-i")
    assert ["helper", "function"] in [
        [item[0], item[1].split("  ")[0]] for item in shown_items(ui) or []
    ]
    ui.keys("<escape>")
    # Rename, in the buffer.
    ui.eval("_f.window.selections.set([(_p, _p)])")
    ui.keys("<f2>")
    answer_prompt(ui, "crosses")
    assert "def crosses(count: int)" in value(ui, "_b.text") and "= crosses(2)" in value(
        ui, "_b.text"
    )
    # The server has the text as the buffer has it: what it says next is about the new name.
    ui.eval("_b.saved_tick = _b.tick")


@pytest.mark.skipif(RUFF is None, reason="ruff is not installed")
def test_with_a_real_ruff(ui: HeadlessUI, tmp_path: Path) -> None:
    ui.eval("ed.options.lsp_servers = {'python': ['ruff']}; ed.options.lsp_enabled = True")
    open_file(ui, tmp_path / "a.py", "import os\ndef f( a,b ):\n    return a+b\n")
    wait_value(ui, "[c.state for c in _lsp.clients(_b)] == ['running']", timeout=60)
    # The import that is not used.
    wait_value(ui, "len(_b.layer('diagnostics')) >= 1", timeout=60)
    assert "os" in value(ui, "[_b[s.start:s.end] for s in _b.layer('diagnostics')]")
    # Formatting, with the cursor in `return`.
    ui.eval("_p = _b.text.index('turn'); _f.window.selections.set([(_p, _p)])")
    ui.keys("C-c", "l", "f")
    assert value(ui, "_b.text") == "import os\n\n\ndef f(a, b):\n    return a + b\n"
    assert value(ui, "_b[_f.window.cursor.pos:][:4]") == "turn"
    # What it offers to do about the import, and doing it.
    ui.eval("_f.window.selections.set([(8, 8)])")
    wait_value(ui, "len(_b.layer('diagnostics')) >= 1", timeout=60)
    ui.keys("C-c", "l", "a")
    offered = [item[0] for item in shown_items(ui) or []]
    removal = next(i for i, title in enumerate(offered) if "Remove unused import" in title)
    ui.keys(*["<down>"] * removal, "<return>")
    wait_value(ui, "'import os' not in _b.text")
    ui.eval("_b.saved_tick = _b.tick")

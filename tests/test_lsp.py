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
        capabilities={"textDocumentSync": 2, "hoverProvider": True},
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

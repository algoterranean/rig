from __future__ import annotations

import ast
import json
import socket
import subprocess
import sys
import sysconfig
import threading
import time
from collections.abc import Iterator
from pathlib import Path

import pytest

from rig import paths
from rig.rpc import transport
from rig.rpc.transport import TOKEN_REFUSED, Listener, token_line, token_of
from rig.testing import Client, EnginePath, Refused, RemoteError, running_engine
from rig.testing.client import short_tempdir
from rig.testing.headless import HeadlessUI


def test_eval_expression(client: Client) -> None:
    assert client.eval("1 + 1") == "2"


def test_eval_statements_then_expression(client: Client) -> None:
    assert client.eval("x = 20\ny = 22\nx + y") == "42"
    assert client.eval("x") == "20"  # the scratch module persists


def test_eval_statement_has_no_value(client: Client) -> None:
    assert client.eval("z = 1") is None


def test_exception_is_an_error_and_engine_survives(client: Client) -> None:
    with pytest.raises(RemoteError) as info:
        client.eval("1 / 0")
    assert "ZeroDivisionError" in str(info.value)
    assert info.value.data["type"] == "ZeroDivisionError"
    assert "Traceback" in info.value.data["traceback"]
    assert client.eval("'still here'") == "'still here'"


def test_syntax_error_is_an_error(client: Client) -> None:
    with pytest.raises(RemoteError, match="SyntaxError"):
        client.eval("def (")
    assert client.eval("2") == "2"


def test_ed_is_available_in_scratch(client: Client) -> None:
    assert client.eval("type(ed).__name__") == "'Editor'"
    assert client.eval("import rig; rig.ed.loop is ed.loop") == "True"


def test_api_info(client: Client) -> None:
    info = client.call("engine.api_info")
    assert info["protocol"] == 1
    names = {m["name"] for m in info["methods"]}
    assert {"engine.api_info", "engine.eval", "engine.call", "engine.exit"} <= names
    eval_info = next(m for m in info["methods"] if m["name"] == "engine.eval")
    assert [p["name"] for p in eval_info["params"]] == ["source", "mode"]
    assert eval_info["params"][1]["optional"] is True
    assert eval_info["doc"]


def test_unknown_method(client: Client) -> None:
    with pytest.raises(RemoteError) as info:
        client.call("no.such.method")
    assert info.value.code == -32601


def test_invalid_params(client: Client) -> None:
    with pytest.raises(RemoteError) as info:
        client.call("engine.eval")
    assert info.value.code == -32602


def test_unknown_command(client: Client) -> None:
    with pytest.raises(RemoteError, match="no such command"):
        client.call("engine.call", "nope")


def test_unknown_notification_is_ignored(client: Client) -> None:
    client.notify("no.such.notification", 1, 2)
    assert client.eval("1") == "1"
    assert "unknown notification" in client.eval("ed.messages[-1]")


def test_garbage_line_gets_parse_error(engine_path: EnginePath) -> None:
    sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    sock.connect(str(engine_path))
    sock.sendall(token_line(engine_path.token) + b"this is not json\n")
    reply = json.loads(sock.makefile("rb").readline())
    assert reply["error"]["code"] == -32700
    sock.close()


def test_two_clients_share_one_engine(engine_path: Path) -> None:
    with Client(engine_path) as a, Client(engine_path) as b:
        a.eval("shared = 'from a'")
        assert b.eval("shared") == "'from a'"


def test_engine_can_send_requests_to_client(client: Client) -> None:
    client.request_handlers["test.double"] = lambda n: n * 2
    client.eval(
        "import asyncio\n"
        "conn = next(iter(ed.connections))\n"
        "results = []\n"
        "async def ask():\n"
        "    for c in list(ed.connections):\n"
        "        try:\n"
        "            results.append(await c.request('test.double', 21, timeout=2))\n"
        "        except Exception as e:\n"
        "            results.append(type(e).__name__)\n"
        "ed.keep_task(asyncio.get_running_loop().create_task(ask()))\n"
    )
    import time

    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        if "42" in client.eval("results"):
            break
        time.sleep(0.02)
    assert "42" in client.eval("results")


def test_socket_is_private(engine_path: Path) -> None:
    assert engine_path.stat().st_mode & 0o077 == 0


def test_gil_stays_disabled(client: Client) -> None:
    if not sysconfig.get_config_var("Py_GIL_DISABLED"):
        pytest.skip("not a free-threaded build")
    assert client.eval("import sys; sys._is_gil_enabled()") == "False"


def test_exit_request_stops_engine() -> None:
    with running_engine() as path:
        c = Client(path)
        c.notify("engine.exit")
        assert c.closed.wait(5)


def test_socket_path_length_check() -> None:
    with pytest.raises(OSError, match="too long"):
        paths.check_socket_path(Path("/tmp") / ("x" * 120) / "e.sock")
    assert len(str(paths.socket_path("test"))) <= paths.MAX_SOCKET_PATH


def test_version_flag() -> None:
    out = subprocess.run(
        [sys.executable, "-m", "rig", "--version"], capture_output=True, text=True, check=True
    ).stdout
    assert "rig" in out and "protocol 1" in out


def test_stdio_transport() -> None:
    proc = subprocess.Popen(
        [sys.executable, "-m", "rig", "--stdio"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    assert proc.stdin is not None and proc.stdout is not None
    request = {"jsonrpc": "2.0", "id": 1, "method": "engine.eval", "params": ["6 * 7"]}
    proc.stdin.write(json.dumps(request).encode() + b"\n")
    proc.stdin.flush()
    reply = json.loads(proc.stdout.readline())
    assert reply == {"jsonrpc": "2.0", "id": 1, "result": "42"}
    proc.stdin.write(b'{"jsonrpc":"2.0","method":"engine.exit","params":[]}\n')
    proc.stdin.flush()
    assert proc.wait(timeout=5) == 0
    for stream in (proc.stdin, proc.stdout, proc.stderr):
        if stream is not None:
            stream.close()


def test_stdio_reply_survives_input_closing_early() -> None:
    lines = (
        b'{"jsonrpc":"2.0","id":1,"method":"engine.eval","params":["1 + 1"]}\n'
        b'{"jsonrpc":"2.0","method":"engine.exit","params":[]}\n'
    )
    done = subprocess.run(
        [sys.executable, "-m", "rig", "--stdio"], input=lines, capture_output=True, timeout=10
    )
    assert done.returncode == 0
    assert json.loads(done.stdout)["result"] == "2"


def test_retrying_a_deferred_request_does_not_hold_a_lock_while_the_handler_runs(
    client: Client,
) -> None:
    """A handler takes its own lock.  One thread retries deferred requests while
    holding that lock (having just applied a batch); a timer retries them
    without it.  Each must not wait for the other for ever."""
    import threading

    from rig.testing import NotReady

    outer = threading.Lock()
    entered = threading.Event()

    def handler() -> str:
        entered.set()
        with outer:
            raise NotReady("still not ready")

    client.defer_seconds = 30  # no timer of its own during the test
    client.request_handlers["test.slow"] = handler
    client._deferred.append(
        ({"id": 999001, "method": "test.slow", "params": []}, time.monotonic() + 30)
    )
    with outer:
        timer = threading.Thread(target=client.retry_deferred, daemon=True)
        timer.start()
        assert entered.wait(5)  # the timer's retry is inside the handler, waiting for our lock
        finished = threading.Event()
        holder = threading.Thread(
            target=lambda: (client.retry_deferred(), finished.set()), daemon=True
        )
        holder.start()
        assert finished.wait(5), (
            "retry_deferred waited for the other retry while we hold the handler's lock"
        )
    timer.join(5)
    assert not timer.is_alive()
    client._deferred.clear()
    del client.request_handlers["test.slow"]


# -- the socket's token (ENGINE 4.1) -------------------------------------------


class Door:
    """A `Listener` in this process, with what it admitted and what it refused."""

    def __init__(self, directory: Path, seconds: float, limit: int = 32) -> None:
        self.path = directory / "s"
        self.token = transport.new_token()
        self.admitted: list[socket.socket] = []
        self.refused: list[str] = []
        self.settled = threading.Semaphore(0)
        self.listener = Listener(
            self.path,
            lambda conn: (self.admitted.append(conn), self.settled.release()),
            token=self.token,
            on_refuse=lambda reason: (self.refused.append(reason), self.settled.release()),
            token_seconds=seconds,
            pending_limit=limit,
        )
        self.listener.start()

    def connect(self, first: bytes = b"") -> socket.socket:
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        sock.settimeout(5)
        sock.connect(str(self.path))
        sock.sendall(first)
        return sock

    def close(self) -> None:
        self.listener.close()
        for conn in self.admitted:
            conn.close()


@pytest.fixture
def door() -> Iterator[Door]:
    directory = short_tempdir()
    made = Door(directory, seconds=5.0)
    yield made
    made.close()


def all_of(sock: socket.socket) -> bytes:
    """What SOCK is sent until the other end closes it."""
    data = b""
    while chunk := sock.recv(4096):
        data += chunk
    return data


def refusal_of(sock: socket.socket) -> bytes:
    """What a refused SOCK was sent before it was closed.  It is nothing when
    SOCK had sent more than the engine read: the engine's closing then resets
    the connection, on Linux, and the line it sent may be lost."""
    try:
        return all_of(sock)
    except ConnectionResetError:
        return b""


def test_a_token_has_256_random_bits_and_no_two_are_alike() -> None:
    first, second = transport.new_token(), transport.new_token()
    assert first != second and len(first) >= 43 and " " not in first


def test_the_token_is_what_follows_the_last_space_of_the_line() -> None:
    assert token_of(transport.listening_line("/tmp/rig-501/1.sock", "abc") + "\n") == "abc"
    assert token_of("RIG-LISTENING /tmp/a directory/1.sock abc\n") == "abc"
    assert token_of("RIG-LISTENING /tmp/rig-501/1.sock\n") is None  # an engine before the token
    assert token_of("Traceback (most recent call last):\n") is None
    assert token_of("") is None


def test_a_connection_with_the_token_is_admitted_with_what_it_sent_next(door: Door) -> None:
    sock = door.connect(token_line(door.token) + b"the first message\n")
    assert door.settled.acquire(timeout=5)
    assert not door.refused and len(door.admitted) == 1
    # Not a byte after the token's line was taken from the connection.
    door.admitted[0].settimeout(5)
    assert door.admitted[0].recv(100) == b"the first message\n"
    sock.close()


@pytest.mark.parametrize(
    ("first", "why"),
    [
        (b'{"jsonrpc":"2.0","id":1,"method":"engine.eval","params":["1"]}\n', "something else"),
        (b"RIG-TOKEN not-the-token\n", "wrong"),
        (b"RIG-TOKEN \n", "wrong"),
        (b"RIG-TOKEN" + b"x" * 400 + b"\n", "did not send a first line"),
        (b"RIG-TOKEN half a line and then nothing more", "did not send a first line"),
    ],
)
def test_a_connection_without_the_token_is_refused(door: Door, first: bytes, why: str) -> None:
    sock = door.connect(first)
    if not first.endswith(b"\n"):
        sock.shutdown(socket.SHUT_WR)
    assert door.settled.acquire(timeout=5)
    assert not door.admitted and len(door.refused) == 1
    assert why in door.refused[0]
    # The reason repeats nothing that was sent, and no part of the token.
    assert "not-the-token" not in door.refused[0] and door.token not in door.refused[0]
    told = refusal_of(sock)
    if told:
        reply = json.loads(told)
        assert reply["id"] is None and reply["error"]["code"] == TOKEN_REFUSED
        assert door.token not in told.decode()
    sock.close()


def test_a_prefix_of_the_token_is_not_the_token(door: Door) -> None:
    sock = door.connect(token_line(door.token[:-1]))
    assert door.settled.acquire(timeout=5)
    assert door.refused and not door.admitted
    sock.close()


def test_a_connection_that_sends_nothing_is_refused_and_keeps_no_other_waiting() -> None:
    door = Door(short_tempdir(), seconds=0.5)
    try:
        silent = door.connect()
        started = time.monotonic()
        other = door.connect(token_line(door.token))
        assert door.settled.acquire(timeout=5)
        # The one with the token did not wait for the silent one's time to run out.
        assert len(door.admitted) == 1 and not door.refused
        assert time.monotonic() - started < 0.4
        assert door.settled.acquire(timeout=5)
        assert len(door.refused) == 1 and "within 0.5 seconds" in door.refused[0]
        assert json.loads(all_of(silent))["error"]["code"] == TOKEN_REFUSED
        silent.close()
        other.close()
    finally:
        door.close()


def test_connections_that_send_nothing_cannot_use_up_the_checks_or_stop_the_listener() -> None:
    door = Door(short_tempdir(), seconds=30.0, limit=3)
    try:
        silent = [door.connect() for _ in range(3)]
        deadline = time.monotonic() + 5
        while len(door.listener._pending) < 3:  # pyright: ignore[reportPrivateUsage]
            assert time.monotonic() < deadline
            time.sleep(0.01)
        # With three waiting there is no room, even for one that has the token.
        fourth = door.connect(token_line(door.token))
        assert door.settled.acquire(timeout=5)
        assert not door.admitted and "too many connections" in door.refused[0]
        # Its token was not read, so the line that refuses it may be lost.
        for line in refusal_of(fourth).splitlines():
            assert json.loads(line)["error"]["code"] == TOKEN_REFUSED
        fourth.close()
        # When one of them goes there is room again: the listener still accepts.
        silent[0].close()
        assert door.settled.acquire(timeout=5)
        assert len(door.refused) == 2 and not door.admitted
        fifth = door.connect(token_line(door.token))
        assert door.settled.acquire(timeout=5)
        assert len(door.admitted) == 1
        for sock in [*silent[1:], fifth]:
            sock.close()
    finally:
        door.close()


def test_the_listener_goes_on_when_no_thread_can_be_started(
    door: Door, monkeypatch: pytest.MonkeyPatch
) -> None:
    start = threading.Thread.start
    failures = [1]

    def fail_once(thread: threading.Thread) -> None:
        if thread.name == "admit" and failures:
            failures.pop()
            raise RuntimeError("can't start new thread")
        start(thread)

    monkeypatch.setattr(threading.Thread, "start", fail_once)
    first = door.connect(token_line(door.token))
    assert door.settled.acquire(timeout=5)
    assert not door.admitted and "could not start a thread" in door.refused[0]
    assert not door.listener._pending  # pyright: ignore[reportPrivateUsage]
    second = door.connect(token_line(door.token))
    assert door.settled.acquire(timeout=5)
    assert len(door.admitted) == 1 and len(door.refused) == 1
    first.close()
    second.close()


def test_a_connection_that_presents_its_token_after_the_listener_closed_goes_nowhere() -> None:
    door = Door(short_tempdir(), seconds=30.0)
    late = door.connect()
    deadline = time.monotonic() + 5
    while not door.listener._pending:  # pyright: ignore[reportPrivateUsage]
        assert time.monotonic() < deadline
        time.sleep(0.01)
    door.close()
    try:
        late.sendall(token_line(door.token))
        assert all_of(late) == b""  # closed, with nothing said
    except OSError:
        pass  # closed before the token could be sent
    late.close()
    # Neither callback is made for it: not then, and not later.
    assert not door.settled.acquire(timeout=0.3)
    assert not door.admitted and not door.refused


def test_a_connection_admitted_as_the_engine_stops_is_closed_and_not_served() -> None:
    import asyncio

    from rig.editor import Editor

    editor = Editor.__new__(Editor)
    editor._stop = asyncio.Event()  # pyright: ignore[reportPrivateUsage]
    editor._stop.set()  # pyright: ignore[reportPrivateUsage]
    ours, theirs = socket.socketpair()
    editor._accept(ours)  # pyright: ignore[reportPrivateUsage]
    theirs.settimeout(5)
    assert theirs.recv(1) == b"" and ours.fileno() == -1
    theirs.close()


def marker(client: Client, name: str) -> bool:
    return client.eval(f"{name!r} in dir()") == "True"


@pytest.mark.parametrize("first", [b"", b"RIG-TOKEN not-the-token\n"], ids=["none", "wrong"])
def test_the_engine_handles_no_request_from_a_connection_without_the_token(
    engine_path: EnginePath, client: Client, first: bytes
) -> None:
    name = "reached_" + ("wrong" if first else "none")
    request = {"jsonrpc": "2.0", "id": 1, "method": "engine.eval", "params": [f"{name} = 1"]}
    sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    sock.settimeout(10)
    sock.connect(str(engine_path))
    sock.sendall(first + json.dumps(request).encode() + b"\n")
    told = refusal_of(sock)
    sock.close()
    # It was sent the refusal at most, and never an answer to its request.
    for line in told.splitlines():
        reply = json.loads(line)
        assert reply["id"] is None and reply["error"]["code"] == TOKEN_REFUSED
    client.call("engine.idle", 5)
    assert not marker(client, name)
    # The user is told, in words that hold no part of either token.
    said = ast.literal_eval(client.eval("[m for m in ed.messages if 'Refused a connection' in m]"))
    assert said and all(engine_path.token not in m and "not-the-token" not in m for m in said)


def test_a_client_is_told_that_its_token_was_refused(engine_path: EnginePath) -> None:
    with Client(engine_path, token="not-the-token") as wrong, pytest.raises(Refused, match="token"):
        wrong.eval("1")
    with Client(str(engine_path)) as none, pytest.raises(Refused, match="token"):
        none.eval("1")
    with Client(str(engine_path), token=engine_path.token) as right:
        assert right.eval("6 * 7") == "42"


def test_the_engine_will_not_print_its_token_into_a_file(tmp_path: Path) -> None:
    out = tmp_path / "out.log"
    sock = short_tempdir() / "e.sock"
    with out.open("w") as file:
        done = subprocess.run(
            [sys.executable, "-m", "rig", "--listen", str(sock)],
            stdout=file,
            stderr=subprocess.PIPE,
            text=True,
            timeout=30,
        )
    assert done.returncode == 2 and "standard output is a file" in done.stderr
    assert out.read_text() == "" and not sock.exists()


def test_show_token_shows_it_in_the_echo_area_and_not_in_the_messages(
    engine_path: EnginePath,
) -> None:
    with HeadlessUI(engine_path) as ui:
        ui.call("engine.show_token")
        assert engine_path.token in ui.message and str(engine_path) in ui.message
        assert ui.eval("any(ed.listen_token in m for m in ed.messages)") == "False"
        assert ui.eval("ed.listen_token in ed.buffers.get('*messages*').text") == "False"


def test_no_program_that_the_engine_starts_is_given_the_token(tmp_path: Path) -> None:
    """Not its own token, and not one of another engine that it was started
    with: in the environment of the program or in an argument list."""
    script = (
        'out="$1"; { env; echo ARGUMENTS; ps -ww -o args= -p $$; ps -ww -o args= -p $PPID; } '
        '> "$out.part"; mv "$out.part" "$out"'
    )
    outs = {how: tmp_path / how for how in ("spawn", "transport", "terminal")}

    def argv(how: str) -> list[str]:
        return ["/bin/sh", "-c", script, "sh", str(outs[how])]

    with (
        running_engine(env={"RIG_TOKEN": "token-of-another-engine"}) as path,
        HeadlessUI(path) as ui,
    ):
        ui.eval(
            "from rig.std.terminal import open_terminal\n"
            "from rig.transport import Transport\n"
            "from pathlib import Path\n"
            f"ed.spawn({argv('spawn')!r})\n"
            f"Transport(ed, 'probe', {argv('transport')!r}, Path({str(tmp_path)!r}),"
            " on_message=lambda m: None, on_log=lambda s: None, on_exit=lambda t: None).start()\n"
            f"open_terminal(ed.frames[{ui.frame_id}], {argv('terminal')!r})\n"
        )
        deadline = time.monotonic() + 15
        while not all(out.exists() for out in outs.values()):
            assert time.monotonic() < deadline, [
                how for how, out in outs.items() if not out.exists()
            ]
            time.sleep(0.05)
        assert ui.eval("__import__('os').environ.get('RIG_TOKEN')") == "None"
        engine_pid = int(ui.eval("__import__('os').getpid()"))
        for how, out in outs.items():
            told = out.read_text()
            assert "ARGUMENTS" in told and "PATH=" in told, how
            assert path.token not in told, how
            assert "token-of-another-engine" not in told and "RIG_TOKEN" not in told, how
        # The engine's own argument list, which `ps` shows to every program.
        shown = subprocess.run(
            ["ps", "-ww", "-o", "args=", "-p", str(engine_pid)],
            capture_output=True,
            text=True,
            check=True,
        ).stdout
        assert "--listen" in shown and path.token not in shown


def test_attaching_takes_the_token_from_the_variable_or_asks_for_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import getpass

    from rig import __main__ as main

    monkeypatch.setenv("RIG_TOKEN", "from-the-variable")
    assert main._token_from_the_person() == "from-the-variable"
    monkeypatch.delenv("RIG_TOKEN")
    monkeypatch.setattr(sys.stdin, "isatty", lambda: True, raising=False)
    monkeypatch.setattr(getpass, "getpass", lambda prompt: " typed \n")
    assert main._token_from_the_person() == "typed"

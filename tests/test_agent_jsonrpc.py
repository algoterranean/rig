"""The framing and the JSON-RPC of the agent mode (doc/ACP.md 6.1), with no
engine and no process: two peers are joined back to back."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import pytest

from rig.agent import lines
from rig.agent.jsonrpc import LOG_VARIABLE, Gone, Peer, RemoteError

# -- the framing ------------------------------------------------------------------------


def test_a_message_is_one_line_of_utf8() -> None:
    data = lines.encode({"text": "two\nlines\r\nand a caf\u00e9 \u2028"})
    assert data.endswith(b"\n") and data.count(b"\n") == 1 and b"\r" not in data
    assert "caf\u00e9".encode() in data  # not written as an escape
    assert b" " not in data.replace(b"and a caf", b"").replace(b" \xe2\x80\xa8", b"")
    assert lines.Decoder().feed(data) == [{"text": "two\nlines\r\nand a caf\u00e9 \u2028"}]


def test_half_of_a_surrogate_pair_is_written_as_an_escape() -> None:
    data = lines.encode({"text": "\ud83d"})
    assert data == b'{"text":"\\ud83d"}\n'


def test_a_message_in_pieces() -> None:
    decoder = lines.Decoder()
    data = lines.encode({"id": 1, "result": "caf\u00e9"})
    found: list[Any] = []
    for index in range(len(data)):
        found += decoder.feed(data[index : index + 1])
        assert bool(found) == (index == len(data) - 1)
    assert found == [{"id": 1, "result": "caf\u00e9"}]


def test_several_messages_in_one_piece() -> None:
    decoder = lines.Decoder()
    data = lines.encode({"a": 1}) + lines.encode([2]) + lines.encode("three")[:-3]
    assert decoder.feed(data) == [{"a": 1}, [2]]
    assert decoder.feed(b'e"\n') == ["three"]


def test_blank_lines_and_carriage_returns_are_passed_over() -> None:
    assert lines.Decoder().feed(b'\n{"a":1}\r\n  \n{"b":2}\n') == [{"a": 1}, {"b": 2}]


def test_a_bad_line_is_an_error_that_keeps_the_messages_before_it() -> None:
    decoder = lines.Decoder()
    with pytest.raises(lines.FramingError, match="not JSON") as caught:
        decoder.feed(lines.encode({"a": 1}) + b"Warning: something\n" + lines.encode({"b": 2}))
    assert caught.value.messages == [{"a": 1}]
    assert "Warning: something" in str(caught.value)


def test_a_line_that_is_too_long_is_an_error() -> None:
    assert lines.MAX_LINE == 32 * 1024 * 1024
    exact = b'"' + b"x" * 62 + b'"'
    assert lines.Decoder(limit=64).feed(exact + b"\n") == ["x" * 62]
    # With its end in sight, and with none.
    with pytest.raises(lines.FramingError, match="longer than 64") as caught:
        lines.Decoder(limit=64).feed(b'{"a":1}\n"' + b"x" * 64 + b'"\n')
    assert caught.value.messages == [{"a": 1}]
    decoder = lines.Decoder(limit=64)
    assert decoder.feed(b'"' + b"x" * 40) == []
    with pytest.raises(lines.FramingError, match="longer than 64"):
        decoder.feed(b"x" * 40)


# -- two peers, back to back --------------------------------------------------------------


class Pair:
    """Two peers of which each is given what the other sends."""

    def __init__(self) -> None:
        self.sent: list[tuple[str, Any]] = []  # who sent what
        self.failures: list[tuple[str, BaseException]] = []
        self.left = Peer(lambda message: self._carry("left", message), name="left")
        self.right = Peer(
            lambda message: self._carry("right", message),
            name="right",
            failed=lambda where, exc: self.failures.append((where, exc)),
        )

    def _carry(self, sender: str, message: Any) -> None:
        # Through the framing, so that what is sent is what could be written.
        (message,) = lines.Decoder().feed(lines.encode(message))
        self.sent.append((sender, message))
        (self.right if sender == "left" else self.left).received(message)


def test_a_request_is_answered_with_its_result() -> None:
    async def go() -> None:
        pair = Pair()
        pair.right.handlers["add"] = lambda params: params["a"] + params["b"]
        pair.right.handlers["nothing"] = lambda params: params
        assert await pair.left.request("add", {"a": 2, "b": 3}) == 5
        assert await pair.left.request("nothing") is None
        assert pair.sent == [
            ("left", {"jsonrpc": "2.0", "id": 1, "method": "add", "params": {"a": 2, "b": 3}}),
            ("right", {"jsonrpc": "2.0", "id": 1, "result": 5}),
            ("left", {"jsonrpc": "2.0", "id": 2, "method": "nothing"}),
            ("right", {"jsonrpc": "2.0", "id": 2, "result": None}),
        ]

    asyncio.run(go())


def test_an_error_is_raised_with_its_code_and_data() -> None:
    async def go() -> None:
        pair = Pair()

        def refuse(params: Any) -> Any:
            raise RemoteError(-32000, "Authentication required", {"hint": "sign in"})

        pair.right.handlers["session/new"] = refuse
        with pytest.raises(RemoteError) as caught:
            await pair.left.request("session/new", {})
        assert (caught.value.code, caught.value.message) == (-32000, "Authentication required")
        assert caught.value.data == {"hint": "sign in"}
        assert pair.failures == []  # it is an answer, not a failure

    asyncio.run(go())


def test_a_handler_that_fails_answers_with_an_internal_error() -> None:
    async def go() -> None:
        pair = Pair()

        def broken(params: Any) -> Any:
            raise KeyError("missing")

        async def broken_later(params: Any) -> Any:
            await asyncio.sleep(0)
            raise ZeroDivisionError("nought")

        pair.right.handlers["broken"] = broken
        pair.right.handlers["broken_later"] = broken_later
        for method, text in (("broken", "KeyError"), ("broken_later", "ZeroDivisionError")):
            with pytest.raises(RemoteError) as caught:
                await pair.left.request(method)
            assert caught.value.code == -32603 and text in caught.value.message
        assert [where for where, _ in pair.failures] == [
            "answering the request broken",
            "answering the request broken_later",
        ]

    asyncio.run(go())


def test_a_method_with_no_handler_is_not_found() -> None:
    async def go() -> None:
        pair = Pair()
        with pytest.raises(RemoteError) as caught:
            await pair.left.request("terminal/create", {})
        assert caught.value.code == -32601 and "terminal/create" in caught.value.message

    asyncio.run(go())


def test_notifications_are_handled_in_order_and_one_with_no_handler_is_dropped() -> None:
    async def go() -> None:
        pair = Pair()
        seen: list[Any] = []
        pair.right.handlers["session/update"] = seen.append
        for number in range(5):
            pair.left.notify("session/update", {"n": number})
        pair.left.notify("made/up", {"n": 9})
        pair.left.notify("session/update")
        assert seen == [{"n": 0}, {"n": 1}, {"n": 2}, {"n": 3}, {"n": 4}, None]
        # A notification is never answered, with a handler or with none.
        assert [who for who, _ in pair.sent] == ["left"] * 7
        assert "id" not in pair.sent[0][1]

    asyncio.run(go())


def test_a_notification_handler_that_fails_is_reported() -> None:
    async def go() -> None:
        pair = Pair()

        def broken(params: Any) -> None:
            raise ValueError("bad update")

        pair.right.handlers["session/update"] = broken
        pair.left.notify("session/update", {})
        assert [where for where, _ in pair.failures] == ["handling the notification session/update"]
        assert pair.sent == [("left", {"jsonrpc": "2.0", "method": "session/update", "params": {}})]

    asyncio.run(go())


def test_a_request_that_waits_does_not_stop_the_others() -> None:
    async def go() -> None:
        pair = Pair()
        answer = asyncio.Event()
        seen: list[str] = []

        async def permission(params: Any) -> Any:
            await answer.wait()  # a person is thinking
            return {"outcome": {"outcome": "selected", "optionId": "allow"}}

        pair.left.handlers["session/request_permission"] = permission
        pair.left.handlers["session/update"] = lambda params: seen.append(params)
        pair.left.handlers["fs/read_text_file"] = lambda params: {"content": "text"}
        waiting = asyncio.ensure_future(pair.right.request("session/request_permission", {}))
        await asyncio.sleep(0)
        pair.right.notify("session/update", "while waiting")
        assert await pair.right.request("fs/read_text_file", {}) == {"content": "text"}
        assert seen == ["while waiting"] and not waiting.done()
        answer.set()
        assert (await waiting)["outcome"]["optionId"] == "allow"

    asyncio.run(go())


def test_closing_fails_what_waits_and_stops_the_handlers() -> None:
    async def go() -> None:
        pair = Pair()
        started = asyncio.Event()
        stopped: list[str] = []

        async def never(params: Any) -> Any:
            started.set()
            try:
                await asyncio.Event().wait()
            except asyncio.CancelledError:
                stopped.append("cancelled")
                raise

        pair.right.handlers["never"] = never
        waiting = asyncio.ensure_future(pair.left.request("never"))
        await started.wait()
        pair.left.close()
        pair.right.close()
        with pytest.raises(Gone):
            await waiting
        await asyncio.sleep(0)
        assert stopped == ["cancelled"]
        with pytest.raises(Gone):
            await pair.left.request("never")
        sent = len(pair.sent)
        pair.left.notify("session/cancel", {})
        pair.left.received({"jsonrpc": "2.0", "id": 7, "method": "never"})
        assert len(pair.sent) == sent  # a closed peer sends nothing and answers nothing
        pair.left.close()  # twice is once

    asyncio.run(go())


def test_what_is_not_a_message_is_answered_as_invalid() -> None:
    async def go() -> None:
        sent: list[Any] = []
        peer = Peer(sent.append)
        peer.received([1, 2])
        peer.received({"jsonrpc": "2.0", "id": 4})
        assert [message["error"]["code"] for message in sent] == [-32600, -32600]
        assert [message["id"] for message in sent] == [None, 4]
        # An answer that nothing waits for is passed over.
        peer.received({"jsonrpc": "2.0", "id": 99, "result": 1})
        peer.received({"jsonrpc": "2.0", "id": "text", "error": {"code": 1, "message": "x"}})
        assert len(sent) == 2

    asyncio.run(go())


def test_an_error_that_is_not_shaped_right_is_still_an_error() -> None:
    async def go() -> None:
        sent: list[Any] = []
        peer = Peer(sent.append)
        waiting = asyncio.ensure_future(peer.request("x"))
        await asyncio.sleep(0)
        peer.received({"jsonrpc": "2.0", "id": sent[0]["id"], "error": "it went wrong"})
        with pytest.raises(RemoteError) as caught:
            await waiting
        assert caught.value.code == -32603 and caught.value.message == "it went wrong"

    asyncio.run(go())


def test_a_request_that_is_given_up_is_forgotten() -> None:
    async def go() -> None:
        sent: list[Any] = []
        peer = Peer(sent.append)
        with pytest.raises(TimeoutError):
            async with asyncio.timeout(0.01):
                await peer.request("slow")
        peer.received({"jsonrpc": "2.0", "id": sent[0]["id"], "result": "late"})  # no error
        peer.close()

    asyncio.run(go())


def test_the_log_has_every_message_in_both_directions(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    log = tmp_path / "acp.log"
    monkeypatch.setenv(LOG_VARIABLE, str(log))

    async def go() -> None:
        sent: list[Any] = []
        peer = Peer(sent.append, name="claude")
        peer.handlers["ping"] = lambda params: "pong"
        peer.notify("session/cancel", {"sessionId": "caf\u00e9"})
        peer.received({"jsonrpc": "2.0", "id": 1, "method": "ping"})

    asyncio.run(go())
    rows = [row.split(" ", 3) for row in log.read_text(encoding="utf-8").splitlines()]
    assert [(row[1], row[2]) for row in rows] == [(">", "claude"), ("<", "claude"), (">", "claude")]
    assert json.loads(rows[0][3])["params"] == {"sessionId": "caf\u00e9"}
    assert json.loads(rows[2][3]) == {"jsonrpc": "2.0", "id": 1, "result": "pong"}
    assert float(rows[0][0]) > 0

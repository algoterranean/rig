"""The model of a conversation and its lines and spans (doc/ACP.md 10.2).
Nothing here starts an engine."""

from __future__ import annotations

import random

from rig.agent import acp
from rig.agent.transcript import Transcript, difference, draw, stop_reason, tool_line


def chunk(text: str, ident: str | None = None) -> acp.AgentMessageChunk:
    return acp.AgentMessageChunk(acp.Text(text), ident)


def whole(transcript: Transcript) -> str:
    return "".join(transcript.draw(entry).text for entry in transcript.entries)


def faces(transcript: Transcript, index: int) -> list[tuple[str, str]]:
    """Each span of the entry INDEX, as its text and its face."""
    drawn = transcript.draw(transcript.entries[index])
    return [(drawn.text[start:end], face) for start, end, face in drawn.spans]


def test_a_prompt_and_an_answer_are_each_under_a_heading() -> None:
    transcript = Transcript("Scripted agent")
    transcript.header(["Scripted agent · /work"])
    transcript.user("Why does it fail?")
    transcript.apply(chunk("Because of the "))
    transcript.apply(chunk("marker line.\n"))
    assert whole(transcript) == (
        "Scripted agent · /work\n"
        "\n▍You\nWhy does it fail?\n"
        "\n▍Scripted agent\nBecause of the marker line.\n"
    )
    assert faces(transcript, 0) == [("Scripted agent · /work", "dim")]
    assert faces(transcript, 1) == [("▍You", "keyword")]
    assert faces(transcript, 2) == [("▍Scripted agent", "heading")]
    assert [entry.kind for entry in transcript.take_changed()] == ["header", "user", "agent"]
    assert transcript.take_changed() == []


def test_chunks_with_one_message_id_are_one_entry() -> None:
    transcript = Transcript("A")
    first = transcript.apply(chunk("one ", "m1"))
    other = transcript.apply(chunk("uno ", "m2"))
    assert transcript.apply(chunk("two", "m1")) is first and other is not first
    assert first is not None and first.text == "one two"
    assert [entry.text for entry in transcript.entries] == ["one two", "uno "]
    # A chunk with no identifier goes on with the message before it, if
    # that one has none either, and is otherwise a message of its own.
    plain = transcript.apply(chunk("three"))
    assert plain not in (first, other)
    assert transcript.apply(chunk(" four")) is plain
    transcript.apply(acp.ToolCall("t1", "Read a file"))
    assert transcript.apply(chunk("five")) is not plain


def test_the_agents_copy_of_a_prompt_is_passed_over_unless_loading() -> None:
    transcript = Transcript("A")
    mine = acp.UserMessageChunk(acp.Text("hello"))
    assert transcript.apply(mine) is None and transcript.entries == []
    entry = transcript.apply(mine, loading=True)
    assert entry is not None and entry.kind == "user" and whole(transcript) == "▍You\nhello\n"


def test_a_tool_call_is_one_line_that_is_drawn_again_when_it_changes() -> None:
    transcript = Transcript("A")
    transcript.apply(chunk("I will look."))
    call = transcript.apply(acp.ToolCall("t1", "rig/git.py", kind="read"))
    assert call is not None and tool_line(call) == "  ○ Read   rig/git.py  waiting"
    transcript.apply(acp.ToolCall("t2", "python -m pytest\n -q", kind="execute"))
    transcript.take_changed()
    # A field that the change does not carry keeps its value.
    assert transcript.apply(acp.ToolCallUpdate("t1", status="in_progress")) is call
    assert tool_line(call) == "  ● Read   rig/git.py  running"
    assert transcript.take_changed() == [call]  # and nothing else changed
    transcript.apply(acp.ToolCallUpdate("t1", status="completed", title="rig/git.py:12"))
    transcript.apply(acp.ToolCallUpdate("t2", status="failed"))
    assert whole(transcript) == (
        "▍A\nI will look.\n"
        "\n  ● Read   rig/git.py:12  done\n"
        "  ✗ Run    python -m pytest -q  failed\n"
    )
    drawn = transcript.draw(call)
    assert [(drawn.text[a:b], face) for a, b, face in drawn.spans] == [
        ("  ● Read   rig/git.py:12  done", "dim")
    ]
    assert [entry.ident for entry in transcript.take_changed()] == ["t1", "t2"]


def test_a_change_to_a_tool_call_that_was_not_announced_makes_it() -> None:
    transcript = Transcript("A")
    entry = transcript.apply(acp.ToolCallUpdate("t9", title="Edit a file", kind="edit"))
    assert entry is not None and tool_line(entry) == "  ○ Edit   Edit a file  waiting"
    # A kind and a status that are not known are shown as they came.
    transcript.apply(acp.ToolCallUpdate("t9", kind="dance", status="odd", title=""))
    assert tool_line(entry) == "  ● dance  odd"


def test_cancelling_marks_the_tool_calls_that_have_not_finished() -> None:
    transcript = Transcript("A")
    transcript.apply(acp.ToolCall("t1", "one", status="completed"))
    running = transcript.apply(acp.ToolCall("t2", "two", status="in_progress"))
    waiting = transcript.apply(acp.ToolCall("t3", "three"))
    transcript.take_changed()
    assert transcript.cancel_tools() == [running, waiting]
    assert transcript.take_changed() == [running, waiting]
    assert whole(transcript).splitlines() == [
        "  ● Tool   one  done",
        "  ⊘ Tool   two  cancelled",
        "  ⊘ Tool   three  cancelled",
    ]


def test_a_note_and_the_reason_that_a_turn_stopped() -> None:
    transcript = Transcript("A")
    transcript.user("go")
    transcript.note(stop_reason("cancelled"), "warning")
    assert whole(transcript) == "▍You\ngo\n\nstopped: cancelled\n"
    assert faces(transcript, 1) == [("stopped: cancelled", "warning")]
    assert stop_reason("end_turn") == ""
    assert stop_reason("refusal") == "stopped: refused"
    assert stop_reason("max_tokens") == "stopped: out of tokens"
    assert stop_reason("max_turn_requests") == "stopped: too many requests"
    assert stop_reason("made_up") == "stopped: made_up"


def test_content_that_is_not_text() -> None:
    transcript = Transcript("A")
    link = acp.ResourceLink("file:///work/a.py", "a.py")
    transcript.apply(acp.AgentMessageChunk(acp.Text("See ")))
    transcript.apply(acp.AgentMessageChunk(link))
    transcript.apply(acp.AgentMessageChunk(acp.Image("AAAA", "image/png")))
    assert transcript.apply(acp.AgentMessageChunk(acp.Unknown({"type": "new"}))) is None
    assert whole(transcript) == "▍A\nSee [a.py](file:///work/a.py)[image]\n"
    # What this stage shows nothing for changes nothing.
    assert transcript.apply(acp.Plan(())) is None
    assert transcript.apply(acp.AgentThoughtChunk(acp.Text("hm"))) is None
    assert transcript.apply(acp.Unknown({})) is None


def test_the_header_is_first_whenever_it_is_written() -> None:
    transcript = Transcript("A")
    first = transcript.user("early")
    assert transcript.draw(first).text == "▍You\nearly\n"
    transcript.take_changed()
    transcript.header(["A · /work", "Not passed to A: KEY"])
    # What was first has the header above it now, so it is drawn again.
    assert [entry.kind for entry in transcript.take_changed()] == ["header", "user"]
    assert whole(transcript) == "A · /work\nNot passed to A: KEY\n\n▍You\nearly\n"
    transcript.header(["A · /elsewhere"])
    assert [entry.kind for entry in transcript.entries] == ["header", "user"]
    assert whole(transcript).startswith("A · /elsewhere\n\n▍You")


def test_the_oldest_entries_are_dropped_and_the_header_stays() -> None:
    transcript = Transcript("A")
    transcript.header(["A"])
    transcript.user("one")
    transcript.apply(chunk("uno", "m1"))
    transcript.apply(acp.ToolCall("t1", "read"))
    last = transcript.user("two")
    transcript.take_changed()
    gone = transcript.drop(3)
    assert [entry.kind for entry in gone] == ["user", "agent", "tool"]
    assert whole(transcript) == "A\n\n▍You\ntwo\n"
    # What is first now comes after the header and not after a tool call,
    # so it is drawn again.
    assert transcript.take_changed() == [last]
    # What was dropped is not found again: the same identifiers are new entries.
    assert transcript.apply(chunk("again", "m1")) not in gone
    assert transcript.apply(acp.ToolCallUpdate("t1", status="completed")) not in gone
    assert last in transcript.entries


def test_an_entry_is_drawn_from_itself_and_what_it_comes_after() -> None:
    transcript = Transcript("A")
    transcript.apply(acp.ToolCall("t1", "one"))
    second = transcript.apply(acp.ToolCall("t2", "two"))
    message = transcript.apply(chunk("words"))
    third = transcript.apply(acp.ToolCall("t3", "three"))
    assert second is not None and message is not None and third is not None
    assert draw(second, "A").text == "  ○ Tool   two  waiting\n"  # no blank line between two
    assert draw(message, "A").text == "\n▍A\nwords\n"
    assert draw(third, "A").text == "\n  ○ Tool   three  waiting\n"
    # A message that has no text yet is its heading alone.
    empty = transcript.user("")
    assert draw(empty, "A").text == "\n▍You\n"


def test_the_difference_of_two_texts_is_the_part_that_changed() -> None:
    assert difference("same", "same") == (4, 4, "")
    assert difference("▍A\nhello\n", "▍A\nhello there\n") == (8, 8, " there")
    assert difference("abcXdef", "abcYYdef") == (3, 4, "YY")
    assert difference("aaa", "aa") == (2, 3, "")
    assert difference("", "new") == (0, 0, "new")
    assert difference("old", "") == (0, 3, "")
    rng = random.Random(11)
    for _ in range(500):
        old = "".join(rng.choice("ab\n") for _ in range(rng.randrange(0, 12)))
        new = "".join(rng.choice("ab\n") for _ in range(rng.randrange(0, 12)))
        start, end, text = difference(old, new)
        assert old[:start] + text + old[end:] == new
    # A long text that grows at its end is an addition, found quickly.
    long = "word " * 400_000
    assert difference(long + "\n", long + "more\n") == (len(long), len(long), "more")

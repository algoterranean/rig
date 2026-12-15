"""The model of a conversation and its lines and spans (doc/ACP.md 10.2).
Nothing here starts an engine."""

from __future__ import annotations

import random
import time
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from typing import Any

from rig.agent import acp
from rig.agent.transcript import (
    LINK,
    OPEN_LINES,
    PREVIEW_WIDTH,
    QUEUED_KEY,
    TITLE_WIDTH,
    UNQUEUE_TITLE,
    Shown,
    Transcript,
    counts,
    difference,
    draw,
    elapsed,
    option_keys,
    stop_reason,
    summary,
    summary_pieces,
    tool_line,
    turn_took,
)
from rig.display.resources import Resources


def chunk(text: str, ident: str | None = None) -> acp.AgentMessageChunk:
    return acp.AgentMessageChunk(acp.Text(text), ident)


def whole(transcript: Transcript) -> str:
    return "".join(transcript.draw(entry).text for entry in transcript.entries)


def faces(transcript: Transcript, index: int) -> list[tuple[str, str]]:
    """Each span of the entry INDEX, as its text and its face."""
    drawn = transcript.draw(transcript.entries[index])
    return [(drawn.text[start:end], face) for start, end, face in drawn.spans]


def test_a_prompt_and_an_answer_each_begin_with_a_dot() -> None:
    transcript = Transcript("Scripted agent")
    transcript.header(["Scripted agent · /work"])
    transcript.user("Why does it fail?")
    transcript.apply(chunk("Because of the "))
    transcript.apply(chunk("marker line.\n"))
    assert whole(transcript) == (
        "Scripted agent · /work\n\nWhy does it fail?\n\nBecause of the marker line.\n"
    )
    assert faces(transcript, 0) == [("Scripted agent · /work", "dim")]
    # No heading names who said what, and no dot begins a message: what the
    # user said is on a ground of its own, with room above and below.
    user = transcript.draw(transcript.entries[1])
    # The ground fits the message's text: `fit`.
    ground = {"face": "agent-user-message", "indent": 0.5, "indent_right": 0.5, "fit": True}
    assert user.spans == () and user.marks == (
        (
            1,
            1,
            {"line": {**ground, "spacing_before": 0.25, "spacing_after": 0.25, "corners": "all"}},
        ),
    )
    agent = transcript.draw(transcript.entries[2])
    # The agent's message begins with no dot: the user's ground sets them apart.
    assert not any("before_text" in m for _, _, m in agent.marks)
    # Each line of a message of several has the ground.
    transcript.user("one\ntwo\nthree")
    rows = [m for m in transcript.draw(transcript.entries[-1]).marks if "line" in m[2]]
    # It is one box: rounded at the top of its first line and the bottom of its last.
    assert [(a, m["line"]) for a, _, m in rows] == [
        (1, {**ground, "spacing_before": 0.25, "corners": "top"}),
        (5, ground),
        (9, {**ground, "spacing_after": 0.25, "corners": "bottom"}),
    ]
    assert [entry.kind for entry in transcript.take_changed()] == [
        "header",
        "user",
        "agent",
        "user",
    ]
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
    assert entry is not None and entry.kind == "user" and whole(transcript) == "hello\n"


def test_a_tool_call_is_one_line_that_is_drawn_again_when_it_changes() -> None:
    transcript = Transcript("A")
    transcript.apply(chunk("I will look."))
    call = transcript.apply(acp.ToolCall("t1", "rig/git.py", kind="read"))
    assert call is not None and tool_line(call) == "Read rig/git.py  waiting"
    second = transcript.apply(acp.ToolCall("t2", "python -m pytest\n -q", kind="execute"))
    transcript.take_changed()
    # A field that the change does not carry keeps its value.
    assert transcript.apply(acp.ToolCallUpdate("t1", status="in_progress")) is call
    assert tool_line(call) == "Read rig/git.py  running"
    # A group is drawn from all of its tool calls, so all are drawn again.
    assert transcript.take_changed() == [call, second]
    transcript.apply(acp.ToolCallUpdate("t1", status="completed", title="rig/git.py:12"))
    transcript.apply(acp.ToolCallUpdate("t2", status="failed"))
    # Tool calls that follow one another are a group, which is one line
    # that says what they did, and what of them wants the user's eye.
    assert whole(transcript) == "I will look.\n\nRead git.py:12, ran a command  failed\n"
    drawn = transcript.draw(call)
    # The words that a click opens are in the text's colour, with each verb
    # bold (ALG-234); the status is only said, and is dim (doc/CONSISTENCY.md
    # stage 2).
    assert [(drawn.text[a:b], face) for a, b, face in drawn.spans] == [
        ("Read", "agent-tool-name"),
        ("ran", "agent-tool-name"),
        ("failed", "agent-tool"),
    ]
    assert [entry.ident for entry in transcript.take_changed()] == ["t1", "t2"]


def test_a_change_to_a_tool_call_that_was_not_announced_makes_it() -> None:
    transcript = Transcript("A")
    entry = transcript.apply(acp.ToolCallUpdate("t9", title="Edit a file", kind="edit"))
    # The word for its kind that the title begins with is not said twice.
    assert entry is not None and tool_line(entry) == "Edit a file  waiting"
    # A kind and a status that are not known are shown as they came.
    transcript.apply(acp.ToolCallUpdate("t9", kind="dance", status="odd", title=""))
    assert tool_line(entry) == "dance  odd"


def test_cancelling_marks_the_tool_calls_that_have_not_finished() -> None:
    transcript = Transcript("A")
    first = transcript.apply(acp.ToolCall("t1", "one", status="completed"))
    running = transcript.apply(acp.ToolCall("t2", "two", status="in_progress"))
    waiting = transcript.apply(acp.ToolCall("t3", "three"))
    assert first is not None
    transcript.take_changed()
    assert transcript.cancel_tools() == [running, waiting]
    assert transcript.take_changed() == [first, running, waiting]
    assert whole(transcript).splitlines() == ["Used 3 tools  cancelled"]
    transcript.toggle_group(first)
    assert whole(transcript).splitlines() == [
        "Used 3 tools  cancelled",
        "Used one",
        "Tool two  cancelled",
        "Tool three  cancelled",
    ]


def test_a_note_and_the_reason_that_a_turn_stopped() -> None:
    transcript = Transcript("A")
    transcript.user("go")
    transcript.note(stop_reason("cancelled"), "warning")
    assert whole(transcript) == "go\n\nstopped: cancelled\n"
    assert faces(transcript, 1) == [("stopped: cancelled", "agent-notice")]
    assert stop_reason("end_turn") == ""
    assert stop_reason("refusal") == "stopped: refused"
    assert stop_reason("max_tokens") == "stopped: out of tokens"
    assert stop_reason("max_turn_requests") == "stopped: too many requests"
    assert stop_reason("made_up") == "stopped: made_up"


def test_a_form_shows_its_questions_whole_and_then_their_answers() -> None:
    pick = acp.FormField(
        "q0",
        title="Window",
        description="Which window?",
        choices=(acp.Choice("a", "Short"), acp.Choice("b", "Long", "The longest one")),
    )
    own = acp.FormField("q0_custom", title="Other")
    free = acp.FormField("q1", title="Note", description="Anything else?\nSay it.")
    form = acp.Elicitation("form", "Please answer.", (pick, own, free))
    transcript = Transcript("A")
    transcript.user("go")
    entry = transcript.form(form)
    assert whole(transcript) == (
        "go\n\nPlease answer.\n\n"
        "1 of 2  Window  needs you\nWhich window?\n"
        "  · Short\n  · Long  The longest one\n  · Your own words\n"
        "\n2 of 2  Note\nAnything else?\nSay it.\n"
    )
    assert ("needs you", "agent-asking") in faces(transcript, 1)
    assert ("Window", "agent-agent") in faces(transcript, 1)
    assert ("The longest one", "dim") in faces(transcript, 1)
    transcript.form_asks(entry, 1, {"q0": "Long"})
    transcript.form_ended(entry, answered=False)
    drawn = transcript.draw(entry)
    assert "Say it.\n" in drawn.text and "2 of 2  Note  cancelled\n" in drawn.text
    assert "  · Your own words\nLong\n\n2 of 2" in drawn.text
    # The answer is on the ground of the user's words.
    at = drawn.text.index("Long\n\n")
    assert any(m[0] == at and m[2]["line"]["face"] == "agent-user-message" for m in drawn.marks)
    # The one question of a form has the form's message for its text, which
    # is not said twice, and is not numbered.
    one = acp.Elicitation("form", "Which window?", (replace(pick, description=None), own))
    transcript = Transcript("A")
    entry = transcript.form(one)
    transcript.form_ended(entry, answered=True)
    assert whole(transcript) == (
        "Window\nWhich window?\n  · Short\n  · Long  The longest one\n  · Your own words\n"
    )


def test_content_that_is_not_text() -> None:
    transcript = Transcript("A")
    link = acp.ResourceLink("file:///work/a.py", "a.py")
    transcript.apply(acp.AgentMessageChunk(acp.Text("See ")))
    transcript.apply(acp.AgentMessageChunk(link))
    transcript.apply(acp.AgentMessageChunk(acp.Image("AAAA", "image/png")))
    assert transcript.apply(acp.AgentMessageChunk(acp.Unknown({"type": "new"}))) is None
    assert whole(transcript) == "See [a.py](file:///work/a.py)[image]\n"
    # What the text shows nothing for changes nothing.
    assert transcript.apply(acp.AvailableCommands(())) is None
    assert transcript.apply(acp.Usage(1, 2)) is None
    assert transcript.apply(acp.Unknown({})) is None
    assert transcript.take_changed() == [transcript.entries[0]]


def test_the_header_is_first_whenever_it_is_written() -> None:
    transcript = Transcript("A")
    first = transcript.user("early")
    assert transcript.draw(first).text == "early\n"
    transcript.take_changed()
    transcript.header(["A · /work", "Not passed to A: KEY"])
    # What was first has the header above it now, so it is drawn again.
    assert [entry.kind for entry in transcript.take_changed()] == ["header", "user"]
    assert whole(transcript) == "A · /work\nNot passed to A: KEY\n\nearly\n"
    transcript.header(["A · /elsewhere"])
    assert [entry.kind for entry in transcript.entries] == ["header", "user"]
    assert whole(transcript).startswith("A · /elsewhere\n\n")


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
    assert whole(transcript) == "A\n\ntwo\n"
    # What is first now comes after the header and not after a tool call,
    # so it is drawn again.
    assert transcript.take_changed() == [last]
    # What was dropped is not found again: the same identifiers are new entries.
    assert transcript.apply(chunk("again", "m1")) not in gone
    assert transcript.apply(acp.ToolCallUpdate("t1", status="completed")) not in gone
    assert last in transcript.entries


def test_an_entry_is_drawn_from_itself_and_what_it_comes_after() -> None:
    transcript = Transcript("A")
    first = transcript.apply(acp.ToolCall("t1", "one"))
    second = transcript.apply(acp.ToolCall("t2", "two"))
    message = transcript.apply(chunk("words"))
    third = transcript.apply(acp.ToolCall("t3", "three"))
    assert first is not None and second is not None and message is not None
    assert third is not None
    # Two tool calls are a group, which the first draws, as one line while
    # it is closed: the second is nothing then.
    assert draw(first, "A").text == "Used 2 tools  waiting\n"
    assert draw(second, "A").text == ""
    assert draw(message, "A").text == "\nwords\n"
    assert draw(third, "A").text == "\nTool three  waiting\n"  # a group of its own
    # A message that has no text yet is a line for its dot.
    empty = transcript.user("")
    assert draw(empty, "A").text == "\n\n"


def test_the_difference_of_two_texts_is_the_part_that_changed() -> None:
    assert difference("same", "same") == (4, 4, "")
    assert difference("hello\n", "hello there\n") == (5, 5, " there")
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


# -- what stage 3 shows (doc/ACP.md 10.2 and 11.1) -------------------------------------------

OPTIONS = (
    acp.PermissionOption("allow", "Allow", "allow_once"),
    acp.PermissionOption("always", "Always allow", "allow_always"),
    acp.PermissionOption("reject", "Reject", "reject_once"),
    acp.PermissionOption("file", "Allow for this file", "allow_once"),
)


def links(transcript: Transcript, index: int) -> list[tuple[str, object]]:
    """Each link of the entry INDEX, as its text and what it does."""
    drawn = transcript.draw(transcript.entries[index])
    # A line's link goes to its end, where the sign that it opens is drawn.
    return [
        (drawn.text[a:b].rstrip("\n"), props.get(LINK) or props.get("jump"))
        for a, b, props in drawn.links
    ]


def test_the_options_of_a_request_are_under_its_tool_call() -> None:
    transcript = Transcript("A")
    transcript.apply(acp.ToolCall("t1", "notes.txt", kind="edit"))
    transcript.take_changed()
    entry = transcript.ask(acp.ToolCallUpdate("t1"), OPTIONS)
    assert transcript.take_changed() == [entry]
    # A request opens the tool call's group and its details, whatever the
    # user chose.  The first option of each kind has a key.  Any other is a
    # link alone.
    assert whole(transcript) == (
        "Edit notes.txt  needs you\n    a Allow   A Always allow   r Reject   Allow for this file\n"
    )
    assert links(transcript, 0) == [
        ("Edit notes.txt  needs you", ("group",)),
        ("a Allow", ("answer", "allow")),
        ("A Always allow", ("answer", "always")),
        ("r Reject", ("answer", "reject")),
        ("Allow for this file", ("answer", "file")),
    ]
    assert faces(transcript, 0) == [("Edit", "agent-tool-name"), ("needs you", "agent-asking")]
    assert {key: option.id for key, option in option_keys(OPTIONS).items()} == {
        "a": "allow",
        "A": "always",
        "r": "reject",
        "4": "file",
    }
    # An answer takes the options away, and so does the end of the turn.
    transcript.answered(entry)
    assert whole(transcript) == "Edit notes.txt  waiting\n"
    assert transcript.take_changed() == [entry]
    transcript.ask(acp.ToolCallUpdate("t1"), OPTIONS)
    transcript.cancel_tools()
    assert whole(transcript) == "Edit notes.txt  cancelled\n"
    # A request for a tool call that was never announced shows the tool call.
    transcript.ask(acp.ToolCallUpdate("t2", title="Trust this folder?"), OPTIONS[:1])
    assert whole(transcript) == (
        "Edited notes.txt, used a tool  needs you\n"
        "Edit notes.txt  cancelled\n"
        "Tool Trust this folder?  needs you\n"
        "    a Allow\n"
    )


def test_a_comparison_shows_as_its_counts() -> None:
    transcript = Transcript("A")
    change = acp.Diff("rig/git.py", "one\nTWO\nthree\nfour\nfive\n", "one\ntwo\nthree\n")
    entry = transcript.apply(
        acp.ToolCall(
            "t1",
            "rig/git.py",
            kind="edit",
            content=(change,),
            locations=(acp.Location("rig/git.py", 12),),
        )  # fmt: skip
    )
    assert entry is not None and entry.counts == (3, 1) and entry.diff is change
    assert tool_line(entry) == "Edit rig/git.py  +3 -1  waiting"
    assert faces(transcript, 0)[-3:] == [
        ("+3", "added"),
        ("-1", "error"),
        ("waiting", "agent-tool"),
    ]
    # Its details are the file, which a click opens, and the lines that the
    # change adds and removes, with the number of each.
    transcript.toggle_group(entry)
    assert whole(transcript).split("\n") == [
        "Edit rig/git.py  +3 -1  waiting",
        "    rig/git.py",
        "    1   one",
        "    2 - two",
        "    2 + TWO",
        "    3   three",
        "    4 + four",
        "    5 + five",
        "",
    ]
    assert ("rig/git.py", ("open",)) in links(transcript, 0)
    assert ("TWO", "diff-added") in faces(transcript, 0) and ("two", "diff-removed") in faces(
        transcript, 0
    )
    # A request offers the comparison.
    transcript.ask(acp.ToolCallUpdate("t1"), OPTIONS[:1])
    assert "\n    a Allow   d diff\n" in whole(transcript)
    assert ("d diff", ("diff",)) in links(transcript, 0)
    # A file that is new has nothing before it, and a change of nothing counts nothing.
    assert counts("", "a\nb\n") == (2, 0) and counts("a\n", "a\n") == (0, 0)
    assert counts("a\nb\nc\n", "a\nc\n") == (0, 1)
    # What both texts begin and end with is not looked at, however long it is.
    long = "".join(f"line {number}\n" for number in range(15_000))
    assert counts(long, long + "one more\n") == (1, 0)
    assert counts(long, long.replace("line 7\n", "seven\n")) == (1, 1)
    # A change that would take too long to compare is counted and not compared:
    # the same line 9,000 times would be 81 million pairs.  A line counts as
    # kept as often as both texts have it.
    same = "x\n" * 9_000
    started = time.perf_counter()
    assert counts(same, "first\n" + "x\n" * 8_999 + "last\n") == (2, 1)
    assert time.perf_counter() - started < 0.5


def test_the_output_of_a_tool_is_cut_to_its_first_lines() -> None:
    transcript = Transcript("A")
    transcript.output_lines = 3
    said = "".join(f"line {number}\n" for number in range(1, 13))
    entry = transcript.apply(
        acp.ToolCall("t1", "seq 12", kind="execute", status="completed", content=(acp.Text(said),))
    )
    assert entry is not None and len(entry.output) == 12
    # Closed, a tool call is its line.  Open, its details are its output.
    assert whole(transcript) == "Ran seq 12\n"
    transcript.toggle_group(entry)
    assert whole(transcript) == (
        "Ran seq 12\n    line 1\n    line 2\n    line 3\n    … 9 more lines\n"
    )
    # A click on the lines, on the sign before them, or on the line under
    # them, opens the output.  The sign is drawn over the end of the indent.
    assert links(transcript, 0) == [
        ("Ran seq 12", ("group",)),
        ("line 1", ("expand",)),
        ("line 2", ("expand",)),
        ("line 3", ("expand",)),
        ("  ", ("expand",)),
        ("… 9 more lines", ("expand",)),
    ]
    drawn = draw(entry, "A")
    signs = [(drawn.text[a:b], m) for a, b, m in drawn.marks if "before_text" in m]
    assert signs == [
        ("", {"before_text": "▾ ", "face": "clickable"}),  # the open group's
        ("  ", {"invisible": True, "before_text": "▸ ", "face": "clickable"}),
    ]
    # With no lines to show, the line says how many there are.
    assert draw(entry, "A", output_lines=0).text.endswith("    … 12 lines\n")
    assert "more" not in draw(entry, "A", output_lines=12).text
    # Open, all of it is shown, as text, and a link folds it again.
    entry.expanded = True
    shown = draw(entry, "A").text
    assert shown.endswith("    line 11\n    line 12\n    show less\n")
    assert [what for _, _, what in draw(entry, "A").links] == [
        {LINK: ("group",)},
        {LINK: ("collapse",)},
        {"face": "link", LINK: ("collapse",)},
    ]
    assert [m["before_text"] for _, _, m in draw(entry, "A").marks if "before_text" in m] == [
        "▾ ",
        "▾ ",
    ]
    entry.expanded = False
    # A change to a file is not output: its counts say what it is, and its
    # details are its lines.
    transcript.apply(acp.ToolCallUpdate("t1", content=(acp.Diff("a.py", "new\n"),)))
    assert whole(transcript) == "Ran seq 12  +1\n    a.py\n    1 + new\n"


def test_what_is_literal_in_a_tool_call_is_in_a_face_of_fixed_widths() -> None:
    transcript = Transcript("A")
    first = transcript.apply(
        acp.ToolCall("t1", "ls -l", kind="execute", status="completed", content=(acp.Text("a\nb"),))
    )
    transcript.apply(acp.ToolCall("t2", 'Search "games today" in `notes`', kind="fetch"))
    assert first is not None
    transcript.toggle_group(first)
    transcript.toggle_details(first)
    # The command that is run, and the output.
    assert faces(transcript, 0) == [
        ("Ran", "agent-tool-name"),
        ("fetched", "agent-tool-name"),
        ("waiting", "agent-tool"),
        ("Ran", "agent-tool-name"),
        ("ls -l", "agent-literal"),
        ("a", "agent-tool"),
        ("a", "agent-literal"),
        ("b", "agent-tool"),
        ("b", "agent-literal"),
    ]
    # In another title, the words in quotes.
    assert [pair for pair in faces(transcript, 1) if pair[1] == "agent-literal"] == [
        ('"games today"', "agent-literal"),
        ("`notes`", "agent-literal"),
    ]


def test_a_long_command_is_cut_until_its_line_is_opened() -> None:
    command = " && ".join(f"step{n} --flag" for n in range(40))
    transcript = Transcript("A")
    alone = transcript.apply(acp.ToolCall("t1", command, kind="execute", status="completed"))
    assert alone is not None
    # Closed, a group of one is the call's line, cut at its end (INTERFACE T6).
    line = whole(transcript).split("\n")[0]
    assert line == "Ran " + command[: TITLE_WIDTH - 1] + "…"
    # Opened, the line is the whole command.
    transcript.toggle_group(alone)
    assert whole(transcript).split("\n")[0] == "Ran " + command
    # In a group of several, a call's row is cut until the row is opened.
    transcript.apply(acp.ToolCall("t2", "date", kind="execute", status="completed"))
    row = whole(transcript).split("\n")[1]
    assert row == "Ran " + command[: TITLE_WIDTH - 1] + "…"
    transcript.toggle_details(alone)
    assert whole(transcript).split("\n")[1] == "Ran " + command
    # A short command is never cut.
    assert whole(transcript).split("\n")[-2] == "Ran date"
    # A command that a request waits on is read whole before it is allowed.
    asked = Transcript("A")
    asked.apply(acp.ToolCall("t1", command, kind="execute"))
    asked.ask(acp.ToolCallUpdate("t1"), OPTIONS)
    assert whole(asked).split("\n")[0] == "Run " + command + "  needs you"


def test_a_command_is_coloured_as_the_shell_would_colour_it() -> None:
    transcript = Transcript("A")
    transcript.apply(acp.ToolCall("t1", "echo 'a `b` c' # done", kind="execute"))
    drawn = transcript.draw(transcript.entries[0])
    found: dict[str, list[str]] = {}
    for start, end, face in drawn.spans:
        found.setdefault(drawn.text[start:end], []).append(face)
    # Each piece of the command is literal, and its strings and comments are
    # in the faces of the syntax over that.
    assert found["'a `b` c'"] == ["agent-literal", "string"]
    assert found["# done"] == ["agent-literal", "comment"]
    command = range(drawn.text.index("echo"), drawn.text.index("done") + 4)
    literal = {at for a, b, face in drawn.spans if face == "agent-literal" for at in range(a, b)}
    assert set(command) <= literal


def test_a_tool_calls_line_is_not_coloured_as_markdown() -> None:
    from rig.display.faces import FaceTable
    from rig.display.view import build_line
    from rig.modes.docs import MarkdownMode
    from rig.text.buffer import Buffer

    transcript = Transcript("A")
    transcript.apply(acp.ToolCall("t1", "ls **a** *b*", kind="execute"))
    transcript.apply(chunk("Then `c`.\n"))
    transcript.apply(acp.ToolCall("t2", "Read `d`", kind="read"))
    buffer = Buffer("c", whole(transcript))
    buffer.set_mode(MarkdownMode)
    layer = buffer.layer("x")
    for entry in transcript.entries:
        drawn = transcript.draw(entry)
        base = buffer.text.index(drawn.text)
        for start, end, face in drawn.spans:
            layer.add(base + start, base + end, face=face)
        for start, end, props in drawn.marks:
            layer.add(base + start, base + end, **props)
    faces = FaceTable()
    string = faces.attrs(faces.id_for("string"))["fg"]
    lines = buffer.text.split("\n")
    for line, text in enumerate(lines, 1):
        _, runs = build_line(buffer, line, faces, list(buffer.providers))
        marked = [
            run[1]
            for run in runs
            if faces.attrs(run[2]).get("fg") == string
            or {"weight", "slant"} & set(faces.attrs(run[2]))
        ]
        # The agent's message is Markdown, and a tool call's line is not: on
        # it, only the tool's name is bold, in a face of its own (ALG-234).
        tool = text.split(" ", 1)[0] if text.startswith(("Run", "Read")) else None
        assert [run for run in marked if run != tool] == (
            ["c"] if text.startswith("Then") else []
        ), text


def test_a_folded_output_is_short_and_an_open_one_is_whole() -> None:
    rows = ["", "Links: " + "x" * 300, "", "", "found it", "", "then", "last"]
    entry = Transcript("A").apply(
        acp.ToolCall(
            "t1", "search", kind="fetch", status="completed", content=(acp.Text("\n".join(rows)),)
        )
    )
    assert entry is not None
    entry.group_open = True
    # Folded: the first three lines that are not blank, each cut short.  The
    # lines after the last of them are counted.
    folded = draw(entry, "A", output_lines=3).text.split("\n")[1:-1]
    assert folded == [
        "    Links: " + "x" * (PREVIEW_WIDTH - 8) + "…",
        "    found it",
        "    then",
        "    … 1 more line",
    ]
    # Lines cut short and none left out: the link still opens the output.
    short = Transcript("A").apply(
        acp.ToolCall("t2", "s", kind="fetch", status="completed", content=(acp.Text("y" * 300),))
    )
    assert short is not None
    short.group_open = True
    assert draw(short, "A").text.endswith("…\n    … show all\n")
    # Open: every line, blank ones too, each whole, up to OPEN_LINES of them.
    entry.expanded = True
    assert draw(entry, "A").text.split("\n")[1:-1] == [
        *(f"    {row}".rstrip() for row in rows[1:]),
        "    show less",
    ]
    many = Transcript("A").apply(
        acp.ToolCall(
            "t3",
            "seq",
            kind="execute",
            status="completed",
            content=(acp.Text("\n".join(map(str, range(OPEN_LINES + 5)))),),
        )
    )
    assert many is not None
    many.group_open = many.expanded = True
    tail = draw(many, "A").text.split("\n")[-4:-1]
    assert tail == [
        f"    {OPEN_LINES - 1}",
        "    … 5 more lines, in a buffer",
        "    show less",
    ]


def test_the_plan_is_always_the_last_entry() -> None:
    transcript = Transcript("A")
    transcript.user("go")
    plan = transcript.apply(
        acp.Plan((acp.PlanEntry("Find it", status="completed"), acp.PlanEntry("Change it")))
    )
    assert plan is not None and plan.kind == "plan"
    transcript.apply(chunk("Working."))
    transcript.apply(acp.ToolCall("t1", "a.py", kind="read"))
    assert [entry.kind for entry in transcript.entries] == ["user", "agent", "tool", "plan"]
    assert whole(transcript) == (
        "go\n\nWorking.\n\nRead a.py  waiting\n\n▍Plan\n  ✓ Find it\n  · Change it\n"
    )
    # A message that arrives in pieces is still one message, with the plan after it.
    transcript.apply(chunk("One "))
    assert transcript.apply(chunk("message.")) is transcript.entries[-2]
    assert sum(entry.kind == "agent" for entry in transcript.entries) == 2
    assert "\nOne message.\n\n▍Plan\n" in whole(transcript)
    transcript.drop(1)
    assert [entry.kind for entry in transcript.entries] == ["agent", "tool", "agent", "plan"]
    transcript.drop(1)
    # Each plan replaces the one before it, whole, and the entry is the same one.
    transcript.take_changed()
    again = transcript.apply(acp.Plan((acp.PlanEntry("Change it", status="in_progress"),)))
    assert again is plan and transcript.take_changed() == [plan]
    assert whole(transcript).endswith("\n▍Plan\n  ▸ Change it\n")
    # What is changed is given in the order of the conversation: the plan last.
    transcript.apply(acp.Plan(()))
    transcript.note("stopped: cancelled")
    assert [entry.kind for entry in transcript.take_changed()] == ["note", "plan"]
    assert whole(transcript).endswith("\nOne message.\n\nstopped: cancelled\n")
    # The oldest entries can be dropped, and the plan stays.
    transcript.drop(1)
    assert [entry.kind for entry in transcript.entries] == ["agent", "note", "plan"]


def test_a_thought_is_folded_to_one_line() -> None:
    transcript = Transcript("A")
    first = transcript.apply(acp.AgentThoughtChunk(acp.Text("The user wants ")))
    assert (
        transcript.apply(acp.AgentThoughtChunk(acp.Text("an answer.\nI will give one."))) is first
    )
    transcript.apply(chunk("Here it is."))
    assert whole(transcript) == "Thinking\n\nHere it is.\n"
    assert faces(transcript, 0) == [("Thinking", "agent-thought")]
    transcript.show_thoughts = True
    assert whole(transcript) == (
        "Thinking\nThe user wants an answer.\nI will give one.\n\nHere it is.\n"
    )
    assert faces(transcript, 0) == [
        ("Thinking\nThe user wants an answer.\nI will give one.", "agent-thought")
    ]
    # An option that changes what is drawn has every entry drawn again.
    transcript.take_changed()
    transcript.touch_all()
    assert [entry.kind for entry in transcript.take_changed()] == ["thought", "agent"]


def test_a_notice_and_a_compaction_are_each_one_line() -> None:
    transcript = Transcript("A")
    notice = transcript.apply(acp.Notice("warning", "Nearly out of quota", "Three\nrequests left"))
    assert notice is not None and notice.severity == "warning"
    assert whole(transcript) == "Nearly out of quota: Three requests left\n"
    assert faces(transcript, 0) == [("Nearly out of quota: Three requests left", "agent-notice")]
    running = transcript.apply(acp.Compaction("c1", "running"))
    assert whole(transcript).endswith("\nCompacting the context\n")
    assert transcript.apply(acp.Compaction("c1", "completed")) is running
    assert whole(transcript).endswith("\nContext compacted\n")
    transcript.apply(acp.Compaction("c2", "failed", error="too little to shorten"))
    assert whole(transcript).endswith("\nContext not compacted: too little to shorten\n")
    assert len(transcript.entries) == 3


def test_a_header_of_an_agent_that_does_not_ask() -> None:
    transcript = Transcript("A")
    transcript.header(["A · /work · mode: No questions · no approvals", "Not passed to A: KEY"])
    assert faces(transcript, 0) == [
        ("A · /work · mode: No questions · no approvals\nNot passed to A: KEY", "dim")
    ]
    transcript.header(
        ["A · /work · mode: No questions · no approvals", "Not passed to A: KEY"], unguarded=True
    )
    assert faces(transcript, 0) == [
        ("A · /work · mode: No questions · no approvals", "agent-unguarded"),
        ("\nNot passed to A: KEY", "dim"),
    ]


def test_the_outline_of_a_conversation() -> None:
    transcript = Transcript("A")
    transcript.header(["A · /work"])
    transcript.user("\nFix the marker line\nand the test")
    transcript.apply(chunk("I will."))
    transcript.apply(acp.ToolCall("t1", "rig/git.py", kind="read"))
    transcript.apply(acp.ToolCall("t2", "python -m pytest", kind="execute"))
    transcript.apply(acp.Plan((acp.PlanEntry("Fix it"),)))
    transcript.apply(acp.ToolCall("t3", "Read notes.txt", kind="read", status="completed"))
    transcript.user("thanks")
    named = [(name, kind, parent) for _, name, kind, parent in transcript.outline()]
    # A tool call is the words of its line, its verb said once, and its kind
    # is its tool's, which a frontend draws as a symbol (doc/CONSISTENCY.md stage 5).
    assert named == [
        ("Fix the marker line", "heading", None),
        ("Read rig/git.py", "tool-read", 0),
        ("Run python -m pytest", "tool-execute", 0),
        ("Read notes.txt", "tool-read", 0),
        ("thanks", "heading", None),
        ("Plan", "section", None),
    ]


def test_turns_that_begin_alike_say_when_each_was_sent() -> None:
    transcript = Transcript("A")
    eight = datetime(2026, 12, 12, 20, 10).timestamp()
    transcript.user("run the tests", sent=eight)
    transcript.user("run the tests\nagain", sent=eight + 3600)
    transcript.user("something else", sent=eight + 7200)
    names = [name for _, name, _, _ in transcript.outline()]
    assert names == ["run the tests · 8:10 PM", "run the tests · 9:10 PM", "something else"]
    # One whose time is not known, replayed from the agent's history, has none.
    transcript.user("something else", sent=0)
    assert [name for _, name, _, _ in transcript.outline()][2:] == [
        "something else · 10:10 PM",
        "something else",
    ]


def test_a_prompt_that_steered_a_turn_says_so_after_its_words() -> None:
    transcript = Transcript("Scripted agent")
    sent = transcript.user("first")
    transcript.apply(chunk("Working"))
    steered = transcript.user("use the other file", steered=True)
    # It is in its place among what the turn says, drawn as the user's words are.
    assert transcript.entries[-1] is steered and steered.kind == "user"
    assert transcript.draw(steered).text == "\nuse the other file\n"
    tags = [(a, m) for a, _, m in transcript.draw(steered).marks if "after_text" in m]
    assert tags == [(19, {"after_text": "  · steered", "face": "dim"})]
    assert any(m.get("line", {}).get("face") for _, _, m in transcript.draw(steered).marks)
    # A prompt that started its turn says nothing of the kind.
    assert not any("after_text" in m for _, _, m in transcript.draw(sent).marks)


def test_queued_prompts_are_after_the_plan_and_after_what_arrives_later() -> None:
    transcript = Transcript("Scripted agent")
    assert transcript.queue([]) is None  # nothing is queued, and nothing is made for it
    transcript.user("first")
    transcript.apply(chunk("Working"))
    foot = transcript.queue(["second\n", "third"])
    assert foot is not None and foot.kind == "plan"
    assert transcript.draw(foot).text == "\nsecond\n\nthird\n"
    # Each is drawn as what the user said is, and says that it waits.
    marks = transcript.draw(foot).marks
    assert [(a, m) for a, _, m in marks if "after_text" in m] == [
        (7, {"after_text": "  · queued", "face": "dim"}),
        (14, {"after_text": "  · queued", "face": "dim"}),
    ]
    assert not any("before_text" in m for _, _, m in marks)  # and no dot
    # What the turn still says goes above them, and so does the plan.
    transcript.apply(acp.ToolCall("t1", "notes.txt", "read", "pending"))
    transcript.apply(acp.Plan((acp.PlanEntry("Read the file", "high", "pending"),)))
    assert [entry.kind for entry in transcript.entries] == ["user", "agent", "tool", "plan"]
    assert whole(transcript).endswith(
        "notes.txt  waiting\n\n▍Plan\n  · Read the file\n\nsecond\n\nthird\n"
    )
    # A prompt that is sent is queued no longer, and is in its place among the turns.
    transcript.queue(["third"])
    transcript.user("second")
    assert whole(transcript).endswith("\nsecond\n\n▍Plan\n  · Read the file\n\nthird\n")
    transcript.queue([])
    assert whole(transcript).endswith("\nsecond\n\n▍Plan\n  · Read the file\n")
    # The plan alone is in the outline.
    assert [name for _, name, _, _ in transcript.outline()][-1] == "Plan"


def test_a_queued_prompt_has_a_button_that_takes_it_out_of_the_queue() -> None:
    # (doc/ACP.md 9.3, ALG-219.)
    transcript = Transcript("Scripted agent")
    transcript.owner = "kit-1"
    transcript.user("first")
    foot = transcript.queue(["second\nline", "third"], [4, 7])
    assert foot is not None
    drawn = transcript.draw(foot)
    assert drawn.text == "\nsecond\nline\n\nthird\n"
    rows = [(at, m["line"]) for at, _, m in drawn.marks if "line" in m]
    # The button is on the last row of each, the one that says it waits.
    buttons = [(at, row["button"]["command"]) for at, row in rows if "button" in row]
    assert buttons == [(8, ["agent.unqueue", "kit-1", "4"]), (14, ["agent.unqueue", "kit-1", "7"])]
    assert all(
        row["button"]["icon"] == "stop" and row["button"]["title"] == UNQUEUE_TITLE
        for _, row in rows
        if "button" in row
    )
    # Each prompt is marked with its key, from its first character to the
    # end of its last line, where the cursor can be.
    keys = [(a, b, m[QUEUED_KEY]) for a, b, m in drawn.marks if QUEUED_KEY in m]
    assert keys == [(1, 13, 4), (14, 20, 7)]
    # A prompt that has no key, or a conversation with no label, has no button.
    transcript.queue(["second"])
    assert not any("button" in m.get("line", {}) for _, _, m in transcript.draw(foot).marks)
    transcript.owner = ""
    transcript.queue(["second"], [4])
    assert not any("button" in m.get("line", {}) for _, _, m in transcript.draw(foot).marks)


def test_an_edit_under_unsaved_text_is_said_under_the_tool_call() -> None:
    transcript = Transcript("Scripted agent")
    entry = transcript.apply(acp.ToolCall("t1", "notes.txt", "edit", "completed"))
    assert entry is not None
    entry.collides = ("notes.txt",)
    drawn = transcript.draw(entry)
    line = "differs from your unsaved text: notes.txt"
    # It wants the user, so it is shown, whether or not its group was opened.
    assert drawn.text == f"Edited notes.txt\n    {line}\n"
    assert [(drawn.text[a:b], props[LINK]) for a, b, props in drawn.links] == [
        ("Edited notes.txt\n", ("group",)),  # to the end of the line, where its sign is
        (line, ("unsaved", "notes.txt")),
    ]


def test_a_transcript_that_takes_the_place_of_another_is_numbered_after_it() -> None:
    earlier = Transcript("Scripted agent")
    earlier.user("one")
    earlier.apply(acp.ToolCall("t1", "Read a.py", "read", "completed"))
    earlier.end_turn()
    assert (earlier.serial, earlier.tool_changes) == (3, 1)
    later = Transcript("Scripted agent")
    assert later.base == 0
    later.follow(earlier)
    assert (later.serial, later.base, later.tool_changes) == (3, 3, 1)
    # Every entry of the later one is after what was seen of the earlier.
    assert later.user("again").serial == 4
    assert later.end_turn() is later.entries[-1] and later.entries[-1].ended == 5
    # The header is before everything, and a turn does not end at it.
    empty = Transcript("Scripted agent")
    empty.header(["Scripted agent"])
    assert empty.end_turn() is None and empty.serial == 0


def test_an_agents_message_is_drawn_as_markdown_as_it_arrives() -> None:
    transcript = Transcript("A")
    transcript.user("say **this** as it is")
    user = transcript.entries[0]
    # What the user wrote is not drawn as Markdown: it has its ground only.
    drawn = transcript.draw(user).marks
    assert not [m for _, _, m in drawn if "invisible" in m or m.get("face") is not None]
    entry = transcript.apply(chunk("Here is **bo", "m1"))
    assert entry is not None and entry.streaming

    def hidden() -> list[str]:
        drawn = transcript.draw(entry)
        return [drawn.text[a:b] for a, b, props in drawn.marks if props.get("invisible")]

    # The marks are in the entry's text, after its heading.  What is open at
    # the end of a message that is arriving is drawn as if it were closed.
    drawn = transcript.draw(entry)
    assert drawn.text == "\nHere is **bo\n"
    assert hidden() == ["**"]
    assert [drawn.text[a:b] for a, b, p in drawn.marks if p.get("face") == "bold"] == ["bo"]
    transcript.apply(chunk("ld** and `co", "m1"))
    assert hidden() == ["**", "**", "`"]
    transcript.take_changed()
    # When the turn ends, what is open is text, and the message is drawn again.
    assert transcript.end_turn() is entry and not entry.streaming
    assert transcript.take_changed() == [entry]
    assert hidden() == ["**", "**"]


def test_a_message_that_another_entry_follows_has_ended() -> None:
    transcript = Transcript("A")
    first = transcript.apply(chunk("Done **now**."))
    assert first is not None and first.streaming
    transcript.take_changed()
    transcript.apply(acp.ToolCall("t1", "a.py", kind="read"))
    # It has ended, and as nothing was open at its end it is not drawn again.
    assert not first.streaming
    assert first not in transcript.take_changed()
    second = transcript.apply(chunk("Then **mo"))
    assert second is not None and second.streaming
    transcript.take_changed()
    transcript.note("A note.")
    assert not second.streaming and second in transcript.take_changed()


def test_below_a_turn_that_ended_is_how_long_it_took() -> None:
    assert [elapsed(n) for n in (0, 0.4, 4, 59.6, 65, 3600, 7385)] == [
        "0s",
        "0s",
        "4s",
        "1m 0s",
        "1m 5s",
        "1h 0m",
        "2h 3m",
    ]
    ended = datetime(2026, 12, 12, 20, 10, 30).timestamp()
    assert turn_took(1.2, ended) == "✻ Worked for 1s · done 8:10 PM"
    assert turn_took(65, datetime(2026, 12, 12, 0, 5).timestamp()).endswith("done 12:05 AM")
    transcript = Transcript("A")
    transcript.user("go")
    transcript.apply(chunk("Line one.\nLine two."))
    transcript.take_changed()
    entry = transcript.end_turn((65, ended))
    # The entry is drawn again, with the line under its last line, and its text is as it was.
    assert entry is not None and transcript.take_changed() == [entry]
    drawn = transcript.draw(entry)
    assert drawn.text == "\nLine one.\nLine two.\n"
    below = [(a, m["line"]["below"]) for a, _, m in drawn.marks if "below" in m.get("line", {})]
    assert below == [
        (
            11,
            [{"t": "text", "rows": [[["✻ Worked for 1m 5s · done 8:10 PM", "dim"]]], "space": 0.5}],
        )
    ]
    # A turn that ended with nothing to say how long it took has no line.
    assert transcript.end_turn() is entry and transcript.take_changed() == []


def _below(transcript: Transcript, entry: Any) -> list[Any]:
    return [
        m["line"]["below"][0]["rows"]
        for _, _, m in transcript.draw(entry).marks
        if "below" in m.get("line", {})
    ]


def test_below_a_tool_call_whose_command_runs_is_what_it_uses() -> None:
    transcript = Transcript("A")
    transcript.user("go")
    entry = transcript.apply(acp.ToolCall("t1", "`npm test`", kind="execute", status="completed"))
    assert entry is not None and _below(transcript, entry) == []
    entry.running = ("npm test", "CPU 140% · 312 MB · 30s")
    assert _below(transcript, entry) == [[[["Running · CPU 140% · 312 MB · 30s", "dim"]]]]
    # It comes before the line that says how long the turn took.
    transcript.end_turn((4, datetime(2026, 12, 12, 20, 10).timestamp()))
    rows = _below(transcript, entry)[0]
    assert [row[0][0] for row in rows] == [
        "Running · CPU 140% · 312 MB · 30s",
        "✻ Worked for 4s · done 8:10 PM",
    ]


def test_below_a_closed_group_is_each_command_that_runs_with_its_name() -> None:
    transcript = Transcript("A")
    transcript.user("go")
    first = transcript.apply(acp.ToolCall("t1", "`make`", kind="execute", status="completed"))
    second = transcript.apply(acp.ToolCall("t2", "`npm test`", kind="execute", status="completed"))
    assert first is not None and second is not None and second.group is first
    second.running = ("npm test", "CPU 1% · 2 MB · 3s")
    assert _below(transcript, first) == [[[["Running npm test · CPU 1% · 2 MB · 3s", "dim"]]]]
    # An open group says it under the tool call itself.
    first.group_open = True
    assert _below(transcript, first) == []
    assert _below(transcript, second) == [[[["Running · CPU 1% · 2 MB · 3s", "dim"]]]]


def test_the_line_of_a_turn_has_a_button_that_copies_its_answer() -> None:
    transcript = Transcript("A")
    transcript.owner = "kit"
    transcript.user("go")
    transcript.apply(chunk("First, **this**.", "m1"))
    transcript.apply(acp.ToolCall("t1", "date", kind="execute", status="completed"))
    transcript.apply(chunk("Then that.\n", "m2"))
    entry = transcript.end_turn((4, datetime(2026, 12, 12, 20, 10).timestamp()))
    assert entry is not None
    # The answer is what the agent said in the turn, as it sent it.
    assert transcript.answer(entry.serial) == "First, **this**.\n\nThen that."
    below = next(m["line"]["below"] for _, _, m in transcript.draw(entry).marks if "line" in m)
    action = {
        "command": ["agent.copy_answer", "kit", str(entry.serial)],
        "title": "Copy this answer",
        "icon": "copy",
    }
    assert below[0]["rows"] == [
        [["✻ Worked for 4s · done 8:10 PM", "dim"], ["Copy", "dim", action]]
    ]
    # The turn before it is a turn of its own.
    transcript.user("again")
    transcript.apply(chunk("Second.", "m3"))
    second = transcript.end_turn((1, datetime(2026, 12, 12, 20, 11).timestamp()))
    assert second is not None and transcript.answer(second.serial) == "Second."
    assert transcript.answer(entry.serial) == "First, **this**.\n\nThen that."
    # A turn in which the agent said nothing has no button.
    transcript.user("quiet")
    tool = transcript.apply(acp.ToolCall("t2", "ls", kind="execute", status="completed"))
    assert tool is not None and transcript.answer(tool.serial) == ""
    ended = transcript.end_turn((1, datetime(2026, 12, 12, 20, 12).timestamp()))
    assert ended is not None
    rows = [
        m["line"]["below"][0]["rows"]
        for _, _, m in transcript.draw(ended).marks
        if "line" in m and "below" in m["line"]
    ]
    assert all(len(row) == 1 for found in rows for row in found)


def test_tool_calls_that_follow_one_another_are_a_group_that_opens() -> None:
    transcript = Transcript("A")
    transcript.user("go")
    calls = [
        acp.ToolCall("t1", "date", kind="execute", status="completed"),
        acp.ToolCall("t2", "uname -m", kind="execute", status="completed"),
        acp.ToolCall(
            "t3", "demo.txt", kind="edit", status="completed",
            content=(acp.Diff("/s/demo.txt", "a\nb\n", None),),
        ),
        acp.ToolCall("t4", "Read demo.txt", kind="read", status="completed"),
        acp.ToolCall(
            "t5", "Edit demo.txt", kind="edit", status="completed",
            content=(acp.Diff("/s/demo.txt", "a\nb\nc\n", "a\nb\n"),),
        ),
    ]  # fmt: skip
    tools = [transcript.apply(call) for call in calls]
    assert all(tool is not None and tool.group is tools[0] for tool in tools)
    # Closed: one line, which says what the group did, and the counts of all
    # its changes, with a sign that it opens.
    assert whole(transcript) == "go\n\nCreated, read, and edited demo.txt, ran 2 commands  +3\n"
    head = transcript.draw(transcript.entries[1])
    # The sign is before the line, as the file tree has it.  The line is
    # not Markdown.
    assert head.marks == (
        (1, 1, {"before_text": "▸ ", "face": "clickable"}),
        (1, 55, {"plain": True}),
    )
    # Open: a line for each, in a box with a rule between them.  The box is
    # rounded at its top and its bottom.
    transcript.toggle_group(transcript.entries[3])  # any of them opens it
    assert whole(transcript).split("\n")[2:-1] == [
        "Created, read, and edited demo.txt, ran 2 commands  +3",
        "Ran date",
        "Ran uname -m",
        "Created demo.txt  +2",
        "Read demo.txt",
        "Edited demo.txt  +1",
    ]
    rows = [
        m["line"]
        for e in transcript.entries[1:]
        for _, _, m in transcript.draw(e).marks
        if "line" in m
    ]
    assert [(row.get("corners"), row.get("rule")) for row in rows] == [
        ("top", None),
        (None, "top"),
        (None, "top"),
        (None, "top"),
        ("bottom", "top"),
    ]
    assert all(row["face"] == "agent-tool-box" for row in rows)
    # A tool call's line opens its details, under it in the box.
    transcript.toggle_details(transcript.entries[5])
    assert whole(transcript).endswith(
        "Edited demo.txt  +1\n    /s/demo.txt\n    1   a\n    2   b\n    3 + c\n"
    )
    rows = [m["line"] for _, _, m in transcript.draw(transcript.entries[5]).marks if "line" in m]
    assert rows[0].get("corners") is None and rows[-1]["corners"] == "bottom"
    # Closed again, the duration of a turn that ended at its last tool call
    # is under the group's line.
    transcript.toggle_group(transcript.entries[1])
    transcript.end_turn((4, datetime(2026, 12, 12, 9, 0).timestamp()))
    head = transcript.draw(transcript.entries[1])
    assert transcript.draw(transcript.entries[5]).text == ""
    assert any("below" in m.get("line", {}) for _, _, m in head.marks)


def test_what_a_group_of_tool_calls_says_that_it_did() -> None:
    def tool(kind: str, title: str = "", path: str | None = None, new: bool = False) -> Any:
        found = (acp.Diff(path, "x\n", None if new else ""),) if path and kind == "edit" else ()
        where = (acp.Location(path),) if path and kind != "edit" else ()
        return Transcript("A").apply(
            acp.ToolCall("t", title, kind=kind, status="completed", content=found, locations=where)
        )

    assert (
        summary([tool("read", path="/a/x.py"), tool("edit", path="/a/x.py")])
        == "Read and edited x.py"
    )
    assert summary([tool("read", path="/a/x.py"), tool("read", path="/a/y.py")]) == "Read 2 files"
    assert (
        summary(
            [tool("read", path="/a/x.py"), tool("edit", path="/a/y.py", new=True), tool("execute")]
        )
        == "Read x.py, created y.py, ran a command"
    )
    assert summary([tool("search"), tool("search"), tool("fetch"), tool("other")]) == (
        "Searched 2 times, fetched a page, used a tool"
    )
    assert summary([tool("think")]) == "Thought"
    # Each verb is bold, and nothing else is (ALG-234).
    three = [
        tool("edit", path="/a/x.py", new=True),
        tool("read", path="/a/x.py"),
        tool("edit", path="/a/x.py"),
        tool("execute"),
        tool("execute"),
    ]
    assert summary(three) == "Created, read, and edited x.py, ran 2 commands"
    assert [text for text, face in summary_pieces(three) if face == "agent-tool-name"] == [
        "Created",
        "read",
        "edited",
        "ran",
    ]
    assert {face for _, face in summary_pieces(three)} == {"agent-tool-name", None}


def test_the_tool_of_a_tool_calls_line_is_bold() -> None:
    def spans(title: str, kind: str) -> list[tuple[str, Any]]:
        transcript = Transcript("A")
        transcript.apply(acp.ToolCall("t", title, kind=kind, status="completed"))
        return faces(transcript, 0)

    # A verb that says what the tool did is the tool.
    assert spans("rg -n pattern", "execute") == [
        ("Ran", "agent-tool-name"),
        ("rg -n pattern", "agent-literal"),
    ]
    assert spans("notes.txt", "read") == [("Read", "agent-tool-name")]
    # "Used" says nothing, so the tool's own name is bold, and "Used" is dim.
    assert spans("ToolSearch", "other") == [
        ("Used", "agent-tool"),
        ("ToolSearch", "agent-tool-name"),
    ]
    assert spans('Skill "review"', "other") == [
        ("Used", "agent-tool"),
        ("Skill ", "agent-tool-name"),
        ('"review"', "agent-tool-name"),
        ('"review"', "agent-literal"),
    ]
    # With no name, the verb is the tool.
    assert spans("", "other") == [("Used", "agent-tool-name")]


def test_a_group_whose_leader_was_dropped_is_led_by_the_next() -> None:
    transcript = Transcript("A")
    transcript.user("go")
    first = transcript.apply(acp.ToolCall("t1", "a", kind="execute", status="completed"))
    second = transcript.apply(acp.ToolCall("t2", "b", kind="execute", status="completed"))
    assert first is not None and second is not None
    transcript.drop(2)  # the prompt and the first tool call
    assert second.group is second and second.members == [second]
    assert whole(transcript) == "Ran b\n"


def test_a_commands_output_that_codex_sends_in_meta_is_the_tool_calls_output() -> None:
    """`codex-acp` 2.14.1 names its command's terminal in the content, and
    sends what the command writes in the updates' `_meta`, as it did on
    2026-12-12 for `date`."""
    call = {
        "sessionUpdate": "tool_call",
        "toolCallId": "exec-1",
        "name": "exec_command",
        "kind": "execute",
        "title": "date",
        "status": "in_progress",
        "content": [{"type": "terminal", "terminalId": "exec-1"}],
        "rawInput": {"command": "date", "cwd": "/w"},
        "_meta": {"terminal_info": {"cwd": "/w", "terminal_id": "exec-1"}},
    }
    done = {
        "sessionUpdate": "tool_call_update",
        "toolCallId": "exec-1",
        "status": "completed",
        "_meta": {
            "terminal_output_delta": {
                "data": "Sat Dec 12 14:16:11 CST 2026\n",
                "terminal_id": "exec-1",
            },
            "terminal_exit": {"exit_code": 0, "signal": None, "terminal_id": "exec-1"},
        },
    }
    transcript = Transcript("Codex")
    transcript.user("run date")
    entry = transcript.apply(acp.session_update({"sessionId": "s", "update": call}).update)
    # Before it has written anything, there is no output, and no name of a terminal.
    assert entry is not None and entry.output == []
    transcript.apply(acp.session_update({"sessionId": "s", "update": done}).update)
    assert entry.output == ["Sat Dec 12 14:16:11 CST 2026"]
    # It is shown when the call is opened, under its line, and not when it is closed.
    assert transcript.draw(entry).text == "\nRan date\n"
    entry.group_open = entry.open = True
    assert transcript.draw(entry).text == "\nRan date\n    Sat Dec 12 14:16:11 CST 2026\n"
    # What comes in pieces is put together, and an exit status that is not 0 is said.
    more = {"sessionUpdate": "tool_call_update", "toolCallId": "exec-1", "status": "failed"}
    for piece, code in (("one\n", None), ("two\n", 2)):
        meta: dict[str, Any] = {"terminal_output_delta": {"data": piece}}
        if code is not None:
            meta["terminal_exit"] = {"exit_code": code}
        transcript.apply(
            acp.session_update({"sessionId": "s", "update": {**more, "_meta": meta}}).update
        )
    assert entry.output == ["Sat Dec 12 14:16:11 CST 2026", "one", "two", "Exit status 2"]


# -- pictures and PDFs (doc/ACP.md 10.10) ----------------------------------------------

# The smallest PNG: one pixel.
PNG = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="


def shown_marks(transcript: Transcript, index: int) -> list[tuple[str, dict[str, Any]]]:
    """Each object that the entry INDEX shows, as the text in its place and what it is."""
    drawn = transcript.draw(transcript.entries[index])
    return [(drawn.text[a:b], p["display"]) for a, b, p in drawn.marks if "display" in p]


def with_resources() -> tuple[Transcript, Resources]:
    transcript = Transcript("A")
    transcript.resources = Resources()
    return transcript, transcript.resources


def test_a_picture_that_a_tool_gave_is_shown_under_its_closed_group() -> None:
    transcript, resources = with_resources()
    picture = acp.Image(PNG, "image/png")
    transcript.apply(
        acp.ToolCall(
            "t1",
            "Read shot.png",
            kind="read",
            status="completed",
            content=(picture, acp.Text("read it")),
            locations=(acp.Location("/nowhere/shot.png"),),
        )
    )
    entry = transcript.entries[0]
    assert len(entry.shown) == 1 and entry.shown[0].kind == "image"
    number = entry.shown[0].resource
    assert resources.describe(number) == ("image", {"mime": "image/png", "data": PNG})
    # The group is closed, and the picture is under its line, named for its file.
    assert shown_marks(transcript, 0) == [("[shot.png]", {"image": number, "alt": "shot.png"})]
    # The output says nothing of the picture: it is drawn in its place.
    assert entry.output == ["read it"]
    # Sent again, it is the same resource.
    transcript.apply(acp.ToolCallUpdate("t1", content=(picture,)))
    assert entry.shown[0].resource == number and len(resources) == 1


def test_a_click_on_a_picture_or_return_on_its_row_shows_it_enlarged() -> None:
    # (doc/ACP.md 10.10, I6.)  The link is the picture's whole row, so that
    # a click on its right half, which is a click after it, is on it too.
    transcript, _ = with_resources()
    transcript.apply(acp.ToolCall("t1", "Read a.png", content=(acp.Image(PNG, "image/png"),)))
    drawn = transcript.draw(transcript.entries[0])
    number = transcript.entries[0].shown[0].resource
    links = [(drawn.text[a:b], p[LINK]) for a, b, p in drawn.links if LINK in p]
    assert ("[image]\n", ("picture", number, "image")) in links


def test_a_picture_is_in_the_box_of_an_open_group() -> None:
    transcript, _ = with_resources()
    transcript.apply(acp.ToolCall("t1", "Read a.png", content=(acp.Image(PNG, "image/png"),)))
    transcript.apply(acp.ToolCall("t2", "Read b.txt"))
    entry = transcript.entries[0]
    entry.group_open = True
    drawn = transcript.draw(entry)
    marks = [(drawn.text[a:b], p) for a, b, p in drawn.marks if "display" in p]
    assert [text for text, _ in marks] == ["[image]"]
    # Its row is a row of the box, indented as the box's details are.
    row = drawn.text.split("\n")[2]
    assert row == "    [image]"


def test_what_is_not_a_picture_is_not_shown() -> None:
    transcript, resources = with_resources()
    transcript.apply(
        acp.ToolCall(
            "t1",
            "x",
            content=(
                acp.Image(PNG, "image/svg+xml"),  # a document, which may hold scripts
                acp.Image("not base64!", "image/png"),
            ),
        )
    )
    assert transcript.entries[0].shown == () and len(resources) == 0


def test_a_pdf_sent_as_bytes_is_kept_in_a_file_that_goes_with_the_conversation() -> None:
    transcript, resources = with_resources()
    pdf = acp.Resource("file:///work/paper.pdf", "application/pdf", blob="JVBERi0xLjQK")
    transcript.apply(acp.ToolCall("t1", "Read paper.pdf", kind="read", content=(pdf,)))
    shown = transcript.entries[0].shown
    assert [(s.name, s.kind) for s in shown] == [("paper.pdf", "pdf")]
    kind, source = resources.describe(shown[0].resource) or ("", {})
    assert kind == "pdf" and source["mime"] == "application/pdf"
    path = Path(source["path"])
    assert path.read_bytes() == b"%PDF-1.4\n"
    number = shown[0].resource
    show = ["media.enlarge", str(number), "paper.pdf"]
    assert shown_marks(transcript, 0) == [
        ("[paper.pdf]", {"pdf": number, "name": "paper.pdf", "show": show})
    ]
    transcript.release()
    assert not path.exists() and len(resources) == 0


def test_a_picture_or_a_pdf_that_a_tool_read_is_shown_from_a_copy(tmp_path: Path) -> None:
    transcript, resources = with_resources()
    picture = tmp_path / "plot.png"
    picture.write_bytes(b"\x89PNG")
    paper = tmp_path / "paper.pdf"
    paper.write_bytes(b"%PDF-1.4\n")
    text = tmp_path / "notes.txt"
    text.write_text("hi")
    for ident, path in (("t1", picture), ("t2", paper), ("t3", text)):
        transcript.apply(
            acp.ToolCall(
                ident, f"Read {path.name}", kind="read", locations=(acp.Location(str(path)),)
            )
        )
    shown = [entry.shown for entry in transcript.entries]
    assert [[(s.name, s.kind) for s in each] for each in shown] == [
        [("plot.png", "image")],
        [("paper.pdf", "pdf")],
        [],
    ]
    # A copy of the file as it was read, which the agent's removing the file
    # does not take away: a window that shows the picture afresh loads it again.
    described = resources.describe(shown[0][0].resource)
    assert described is not None and described[0] == "image"
    copy = Path(described[1]["path"])
    assert copy != picture.resolve() and copy.read_bytes() == b"\x89PNG"
    picture.unlink()
    assert copy.read_bytes() == b"\x89PNG"
    # The same file read again, unchanged, is the same picture; written again, another.
    picture.write_bytes(b"\x89PNG again")
    transcript.apply(
        acp.ToolCall("t5", "Read plot.png", kind="read", locations=(acp.Location(str(picture)),))
    )
    again = transcript.entries[-1].shown[0].resource
    assert again != shown[0][0].resource
    described = resources.describe(again)
    assert described is not None and Path(described[1]["path"]).read_bytes() == b"\x89PNG again"
    # The copies go with the conversation's pictures.
    transcript.release()
    assert not copy.exists() and len(resources) == 0
    # A tool that is not a read shows nothing of the files that it names.
    transcript.apply(
        acp.ToolCall("t4", "Edit", kind="edit", locations=(acp.Location(str(picture)),))
    )
    assert transcript.entries[-1].shown == ()


def test_the_pictures_of_a_prompt_are_in_miniature_under_its_words() -> None:
    # (doc/ACP.md AT16.)  On the message's ground, on one line, each a link
    # that shows it enlarged.
    transcript = Transcript("A")
    shown = (Shown(5, "a.png", "image"), Shown(6, "b.png", "image"))
    transcript.user("look", shown=shown)
    assert whole(transcript) == "look\n[a.png] [b.png]\n"
    assert shown_marks(transcript, 0) == [
        ("[a.png]", {"image": 5, "alt": "a.png", "miniature": True}),
        ("[b.png]", {"image": 6, "alt": "b.png", "miniature": True}),
    ]
    # A click on a picture's right half is on the space or the end after it.
    assert links(transcript, 0) == [
        ("[a.png] ", ("picture", 5, "a.png")),
        ("[b.png]", ("picture", 6, "b.png")),
    ]
    drawn = transcript.draw(transcript.entries[0])
    rows = [p["line"] for _, _, p in drawn.marks if "line" in p]
    assert [row.get("corners") for row in rows] == ["top", "bottom"]
    assert all(row["face"] == rows[0]["face"] for row in rows)
    # A prompt of pictures alone is their line.
    transcript.user("", shown=shown[:1])
    assert transcript.draw(transcript.entries[1]).text == "\n[a.png]\n"


def test_a_picture_in_a_loaded_prompt_is_in_miniature_in_it() -> None:
    transcript, _ = with_resources()
    picture = acp.UserMessageChunk(acp.Image(PNG, "image/png", uri="file:///p/shot.png"), "u1")
    transcript.apply(picture, loading=True)
    transcript.apply(acp.UserMessageChunk(acp.Text("what is this"), "u1"), loading=True)
    assert [entry.kind for entry in transcript.entries] == ["user"]
    assert whole(transcript) == "what is this\n[shot.png]\n"
    number = transcript.entries[0].shown[0].resource
    assert shown_marks(transcript, 0) == [
        ("[shot.png]", {"image": number, "alt": "shot.png", "miniature": True})
    ]


def test_a_picture_in_an_agents_message_is_an_entry_of_its_own() -> None:
    transcript, _ = with_resources()
    transcript.apply(chunk("Here it is:", "m1"))
    transcript.apply(acp.AgentMessageChunk(acp.Image(PNG, "image/png"), "m1"))
    assert [entry.kind for entry in transcript.entries] == ["agent", "shown"]
    assert whole(transcript) == "Here it is:\n\n[image]\n"


def test_a_prompt_draws_its_command_and_references_as_the_cell_did() -> None:
    # The parts are where they are in the text that was sent, and the
    # message's first lines, which are left out, do not move them (ACP 10.4).
    transcript = Transcript("A")
    transcript.header(["A · /work"])
    text = "\n/review @rig/git.py.\nthen @notes.txt"
    transcript.user(text, marked=[(1, 8), (9, 20), (27, 37)])
    drawn = transcript.draw(transcript.entries[1])
    shown = [
        drawn.text[start:end]
        for start, end, props in drawn.marks
        if props.get("face") == "agent-reference"
    ]
    assert shown == ["/review", "@rig/git.py", "@notes.txt"]
    # Each is after the ground, so that its face is drawn over it.
    faces = [props.get("face") or props["line"]["face"] for _, _, props in drawn.marks]
    assert faces.index("agent-reference") > faces.index("agent-user-message")


def test_a_prompt_with_nothing_marked_has_no_reference_marks() -> None:
    transcript = Transcript("A")
    transcript.user("@nothing here")
    drawn = transcript.draw(transcript.entries[0])
    assert all(props.get("face") != "agent-reference" for _, _, props in drawn.marks)

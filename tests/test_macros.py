"""Repeating a command, and keyboard macros (ENGINE 7.6)."""

from __future__ import annotations

import os
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest

from rig import macros
from rig.commands import PrefixArg
from rig.macros import Key, Recorder, Step
from rig.testing import Client, running_engine
from rig.testing.headless import HeadlessUI

SETUP = """
import asyncio
from typing import Annotated
from rig.commands import Ask, Prefix, command
from rig.errors import RigError
from rig.keymap import global_map

@command(name='t.ask')
def _ask(text: Annotated[str, Ask.string('Say: ')]) -> None:
    ed.buffer.insert(ed.view.cursor.pos, text)

@command(name='t.key')
async def _key() -> None:
    key = await ed.read_key()
    ed.buffer.insert(ed.view.cursor.pos, f'[{key}]')

@command(name='t.fail')
def _fail() -> None:
    raise RigError('refused')

@command(name='t.char')
def _char(ch: Annotated[str, Ask.char('Char: ')]) -> None:
    ed.buffer.insert(ed.view.cursor.pos, ch * 2)

for _k, _n in [('<f5>', 't.ask'), ('<f6>', 't.key'), ('<f7>', 't.fail'), ('<f8>', 't.char')]:
    global_map.bind(_k, _n)
"""


@pytest.fixture(scope="module")
def engine() -> Iterator[Path]:
    with running_engine() as path:
        with Client(path) as c:
            c.eval(SETUP)
        yield path


@pytest.fixture
def ui(engine: Path) -> Iterator[HeadlessUI]:
    with HeadlessUI(engine, rows=12, cols=60) as session:
        session.eval(
            f"_b = ed.buffers.new('test'); ed.frames[{session.frame_id}].window.show(_b)\n"
            "ed.macros.last = None; ed.macros.name = None; ed.main_dispatcher.recorder = None"
        )
        yield session
        session.client.notify("ui.detach")
        session.client.eval("ed.buffers.kill(_b)")


def value(ui: HeadlessUI, expr: str) -> Any:
    return eval(ui.client.eval(expr), {"Step": Step, "Key": Key, "PrefixArg": PrefixArg})  # noqa: S307


def text(ui: HeadlessUI) -> str:
    return value(ui, "_b.text")


def fill(ui: HeadlessUI, content: str) -> None:
    ui.eval(f"_b.insert(0, {content!r}); ed.frames[{ui.frame_id}].window.selections.set([(0, 0)])")


def steps(ui: HeadlessUI) -> list[Any]:
    return value(ui, "list(ed.macros.last or ())")


def wait_for(predicate: Callable[[], bool], timeout: float = 5.0) -> None:
    deadline = time.monotonic() + timeout
    while not predicate():
        if time.monotonic() > deadline:
            raise TimeoutError
        time.sleep(0.01)


# -- units -----------------------------------------------------------------------------------


def test_a_recorder_drops_a_step_with_what_followed_it() -> None:
    recorder = Recorder(None)  # type: ignore[arg-type]
    first, second, third = Step("a"), Step("b"), Step("a")
    for step in (first, second, third):
        recorder.add(step)
    recorder.asking += 1
    recorder.add(Step("typed in a prompt"))  # the answer is recorded, not this
    recorder.asking -= 1
    assert recorder.steps == [first, second, third]
    recorder.drop(third)  # by identity: `first` is equal to it, and stays
    assert recorder.steps == [first, second]
    recorder.drop(first)
    assert recorder.steps == []
    recorder.drop(None)


def test_a_macro_is_written_as_python_that_defines_it_again(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    recorded = [
        Step("start_of_line"),
        Step("forward_word", {"n": 3}, extend=True),
        Step("insert_text", {"text": 'say "hi"\n'}),
        Step("files.find", {"path": Path("/tmp/a b.txt")}),
        Step("t.raw", {"raw": PrefixArg(4, False, 1), "list": [1, 2.5, None, True], "t": (1,)}),
        Key("y"),
    ]
    source = macros.to_python("fix_import", recorded, "C-c i")
    assert source.startswith("# The keyboard macro fix_import, written by macro.save.\n")
    assert '        macros.Step("start_of_line"),\n' in source
    assert '        macros.Step("insert_text", {"text": "say \\"hi\\"\\n"}),\n' in source
    made: list[Any] = []
    monkeypatch.setattr(
        macros, "define", lambda name, steps, key=None: made.append((name, steps, key))
    )
    exec(source, {})  # noqa: S102 - the text this test has just made
    assert made == [("fix_import", recorded, "C-c i")]
    assert "key=" not in macros.to_python("plain", recorded[:1])


def test_an_argument_with_no_literal_is_refused_by_step() -> None:
    with pytest.raises(macros.Unwritable, match=r"Step 2 \(odd\): object cannot be written"):
        macros.to_python("m", [Step("fine"), Step("odd", {"x": object()})])


def test_saving_again_replaces_what_was_saved_before() -> None:
    first = macros.to_python("one", [Step("a")])
    again = macros.to_python("one", [Step("b"), Step("c")], "C-c o")
    other = macros.to_python("two", [Step("z")])
    assert macros.merge_into("", "one", first) == first
    init = macros.merge_into("import os\nx = 1", "one", first)
    assert init == "import os\nx = 1\n\n" + first
    init = macros.merge_into(init, "two", other)
    replaced = macros.merge_into(init, "one", again)
    assert replaced == "import os\nx = 1\n\n" + again + "\n" + other
    assert replaced.count("macros.define(") == 2


# -- repeat ----------------------------------------------------------------------------------


def test_repeat_runs_the_last_command_with_its_prefix_argument(ui: HeadlessUI) -> None:
    fill(ui, "0123456789" * 4)
    ui.keys("C-u", "3", "C-f")
    assert ui.cursors() == [(1, 3)]
    ui.keys("C-x", "z")
    assert ui.cursors() == [(1, 6)]
    ui.keys("z", "z")  # the last key of `repeat` repeats again
    assert ui.cursors() == [(1, 12)]
    ui.keys("C-u", "5", "C-x", "z")  # a prefix given to `repeat` replaces the earlier one
    assert ui.cursors() == [(1, 17)]
    ui.keys("C-b", "C-u", "4", "C-x", "z")  # and a command that had none takes one
    assert ui.cursors() == [(1, 12)]
    # The entry now has the prefix, so `z` goes on with it.
    assert value(ui, f"ed.frames[{ui.frame_id}].repeatable") == [Step("backward_char", {"n": 4})]
    ui.keys("z")
    assert ui.cursors() == [(1, 8)]


def test_repeat_types_a_run_of_characters_again_as_one_undo_step(ui: HeadlessUI) -> None:
    ui.type("abc")
    ui.keys("C-x", "z")
    assert text(ui) == "abcabc"
    ui.keys("C-u", "2", "C-x", "z")
    assert text(ui) == "abcabcabcabc"
    ui.keys("C-/")
    assert text(ui) == "abcabc"
    ui.keys("C-/")
    assert text(ui) == "abc"


def test_a_prefix_given_to_repeat_stays_for_a_run_of_typing(ui: HeadlessUI) -> None:
    ui.type("ab")
    ui.keys("C-u", "2", "C-x", "z")
    assert text(ui) == "ab" * 3
    ui.keys("z")  # twice again, not once
    assert text(ui) == "ab" * 5
    ui.keys("C-e", "x", "C-x", "z")  # another command: its count is its own
    assert text(ui) == "ab" * 5 + "xx"


def test_repeat_does_not_ask_again_for_an_answer(ui: HeadlessUI) -> None:
    ui.keys("<f5>")
    assert ui.prompt is not None
    ui.type("hi\n")
    assert text(ui) == "hi"
    ui.keys("C-x", "z")
    assert ui.prompt is None and text(ui) == "hihi"
    ui.keys("<f8>", "q", "C-x", "z")  # a character asked for is an argument as well
    assert text(ui) == "hihiqqqq"


def test_repeat_leaves_its_entry_alone_when_a_question_is_answered_meanwhile(
    ui: HeadlessUI,
) -> None:
    ui.keys("<f6>", "a")  # `t.key` waits for a key in its body
    assert text(ui) == "[a]"
    ui.keys("C-x", "z", "b")  # so repeating it asks again
    assert text(ui) == "[a][b]"
    ui.keys("C-x", "z", "c")  # and again: the keys that answered are not the entry
    assert text(ui) == "[a][b][c]"
    assert value(ui, f"ed.frames[{ui.frame_id}].repeatable") == [Step("t.key")]


def test_repeat_with_nothing_to_repeat_says_so(engine: Path) -> None:
    with HeadlessUI(engine, rows=8, cols=40) as fresh:
        fresh.keys("C-x", "z")
        assert fresh.message == "Nothing to repeat"
        fresh.client.notify("ui.detach")


# -- macros ----------------------------------------------------------------------------------


def test_a_macro_is_recorded_and_run_and_one_run_is_one_undo_step(ui: HeadlessUI) -> None:
    fill(ui, "one\ntwo\nthree\nfour\nfive\n")
    ui.keys("<f3>")
    assert ui.message == "Recording a macro"
    ui.keys("C-a", "-", "<space>", "C-n")
    ui.keys("<f4>")
    assert ui.message == "Macro recorded: 4 steps"
    assert [s.name for s in steps(ui)] == [
        "start_of_line",
        "self_insert",
        "self_insert",
        "next_line",
    ]
    assert steps(ui)[1].args == {"text": "-"}  # no prefix was typed: none is recorded
    ui.keys("<f4>")
    assert text(ui) == "- one\n- two\nthree\nfour\nfive\n"
    ui.keys("C-u", "2", "C-x", "e")
    assert text(ui) == "- one\n- two\n- three\n- four\nfive\n"
    ui.keys("C-/")  # one run
    assert text(ui) == "- one\n- two\n- three\nfour\nfive\n"
    ui.keys("C-/", "C-/")
    assert text(ui) == "- one\ntwo\nthree\nfour\nfive\n"


def test_a_macro_with_a_search_and_a_prompt(ui: HeadlessUI) -> None:
    fill(ui, "a foo\nb foo\nc foo\nd\n")
    ui.keys("C-x", "(", "C-s", "f", "o", "o", "<return>", "C-e", "<f5>")
    ui.type("!\n")
    ui.keys("C-x", ")")
    assert text(ui) == "a foo!\nb foo\nc foo\nd\n"
    # The search waits in its body, so what answered it is recorded.  The
    # prompt is a parameter's, so its answer is and the typing is not.
    assert steps(ui) == [
        Step("search_forward"),
        Step("self_insert", {"text": "f"}),
        Step("self_insert", {"text": "o"}),
        Step("self_insert", {"text": "o"}),
        Step("minibuffer.submit"),
        Step("end_of_line"),
        Step("t.ask", {"text": "!"}),
    ]
    ui.keys("C-x", "e")
    assert text(ui) == "a foo!\nb foo!\nc foo\nd\n" and ui.prompt is None


def test_a_macro_that_fails_halfway_stops_there(ui: HeadlessUI) -> None:
    fill(ui, "a foo\nb foo\nd\n")
    ui.keys("<f3>", "C-s", "f", "o", "o", "<return>", "C-e", "!", "<f4>")
    ui.keys("C-u", "3", "<f4>")  # the second of the three finds nothing
    assert text(ui) == "a foo!\nb foo!\nd\n"
    assert ui.message == "The macro stopped at search_forward: No match for foo"
    assert ui.prompt is None  # the search it left open is closed
    assert ui.cursors() == [(2, 6)]  # and the cursor is where the last good run left it
    ui.keys("x")  # the lane is free again
    assert text(ui) == "a foo!\nb foo!x\nd\n"


def test_a_search_that_turned_back_without_going_round_does_not_stop_a_macro(
    ui: HeadlessUI,
) -> None:
    fill(ui, "foo foo foo\nfoo foo foo\n")
    # To the third match, and back to the second: none of it round the end.
    ui.keys(
        "<f3>", "C-s", "f", "o", "o", "C-s", "C-s", "C-r", "<return>", "C-e", "!", "C-f", "<f4>"
    )
    assert text(ui) == "foo foo foo!\nfoo foo foo\n" and ui.cursors() == [(2, 0)]
    ui.keys("<f4>")
    assert text(ui) == "foo foo foo!\nfoo foo foo!\n"
    ui.keys("<f4>")  # nothing further on: the search goes round, and that stops it
    assert ui.message == "The macro stopped at search_forward: No match for foo"
    assert text(ui) == "foo foo foo!\nfoo foo foo!\n"


def test_a_search_that_keeps_matches_and_goes_round_stops_a_macro(ui: HeadlessUI) -> None:
    fill(ui, "foo foo\nfoo foo\n")
    # Two matches kept with M-m, then typed over: a cursor at each.
    ui.keys("<f3>", "C-s", "f", "o", "o", "M-m", "<return>", "X", "C-g", "C-e", "C-f", "<f4>")
    assert text(ui) == "X X\nfoo foo\n" and ui.cursors() == [(2, 0)]
    ui.keys("<f4>")
    assert text(ui) == "X X\nX X\n"
    # One match ahead of the cursor and one behind it: keeping the first
    # takes the search round to the second.
    ui.eval(
        "_b.replace(0, len(_b), 'foo a\\nb foo\\n')\n"
        f"ed.frames[{ui.frame_id}].window.selections.set([(4, 4)])"
    )
    ui.keys("<f4>")
    assert ui.message == "The macro stopped at search_forward: No match for foo"
    assert text(ui) == "foo a\nb foo\n" and ui.cursors() == [(1, 4)]


def test_run_to_end_stops_when_a_command_fails_or_the_buffer_ends(ui: HeadlessUI) -> None:
    fill(ui, "a foo\nb foo\nc foo\nd\n")
    ui.keys("<f3>", "C-s", "f", "o", "o", "<return>", "C-e", "!", "<f4>")
    ui.keys("C-u", "0", "<f4>")
    assert text(ui) == "a foo!\nb foo!\nc foo!\nd\n"
    assert ui.message == (
        "Ran the macro 2 times: The macro stopped at search_forward: No match for foo"
    )
    ui.eval("_b.replace(0, len(_b), 'a\\nb\\nc')")
    ui.keys("M-<", "<f3>", "C-e", ";", "C-f", "<f4>", "M-<")
    ui.call("macro.run_to_end")
    assert text(ui) == "a;;\nb;\nc;" and ui.message == "Ran the macro 3 times: the buffer ended"
    ui.keys("<f3>", "C-a", "<f4>")
    ui.call("macro.run_to_end")
    assert ui.message == "Ran the macro 1 time: a run changed nothing"


def test_what_fails_or_is_cancelled_while_recording_is_left_out(ui: HeadlessUI) -> None:
    ui.keys("<f3>", "a", "<f7>")  # an error
    assert ui.message == "refused"
    ui.keys("C-s", "z", "C-g")  # a search that is given up, with what was typed in it
    ui.keys("<f5>", "n", "o", "C-g")  # a prompt that is given up
    ui.keys("b", "<f4>")
    assert steps(ui) == [Step("self_insert", {"text": "a"}), Step("self_insert", {"text": "b"})]


def test_c_g_with_nothing_to_cancel_abandons_the_recording(ui: HeadlessUI) -> None:
    ui.keys("<f3>", "a", "<f4>")
    ui.keys("<f3>", "b", "C-<space>", "C-b", "C-g")  # stops selecting: recorded
    assert value(ui, "ed.main_dispatcher.recorder is not None")
    ui.keys("C-g")
    assert ui.message == "Quit: the macro is not kept"
    assert value(ui, "ed.main_dispatcher.recorder is None")
    assert steps(ui) == [Step("self_insert", {"text": "a"})]


def test_a_macro_recorded_with_one_cursor_runs_at_every_cursor(ui: HeadlessUI) -> None:
    fill(ui, "one\ntwo\nthree\n")
    ui.keys("<f3>", "C-e", "!", "<f4>", "C-/")
    ui.keys("M-<", "C-M-n", "C-M-n", "<f4>")
    assert text(ui) == "one!\ntwo!\nthree!\n"
    ui.keys("C-/")
    assert text(ui) == "one\ntwo\nthree\n"


def test_a_key_that_answered_read_key_is_a_step(ui: HeadlessUI) -> None:
    ui.keys("<f3>", "<f6>", "y", "<f4>")
    assert steps(ui) == [Step("t.key"), Key("y")]
    ui.keys("<f4>")
    assert text(ui) == "[y][y]"


def test_a_macro_is_named_bound_and_saved(ui: HeadlessUI) -> None:
    ui.keys("<f3>", "h", "i", "<f4>")
    ui.call("macro.bind", "<f19>")
    assert ui.message == "Name the macro first (macro.name)"
    ui.call("macro.name", "files.find")
    assert ui.message == "files.find is a command already"
    ui.call("macro.name", "t.greet")
    ui.call("macro.bind", "C-x C-f")
    assert ui.message == "C-x C-f runs files.find already"
    ui.call("macro.bind", "<f19>")
    assert ui.message == "<f19> runs t.greet"
    ui.keys("<f3>", "x", "<f4>")  # another macro: the named one stays
    ui.keys("<f19>", "C-u", "2", "<f19>")
    assert text(ui) == "hixhihihi"
    ui.call("macro.save")
    assert ui.message == "Name the macro first (macro.name)"  # the last one has no name
    ui.call("macro.name", "t.x")
    ui.call("macro.save")
    init = Path(value(ui, "str(__import__('rig.paths').paths.init_file())"))
    assert init.read_text(encoding="utf-8") == macros.to_python(
        "t.x", [Step("self_insert", {"text": "x"})]
    )
    ui.eval("from rig.macros import defined; defined.pop('t.x'); ed.commands.pop('t.x')")
    ui.eval(init.read_text(encoding="utf-8"))  # as the next start would
    ui.call("t.x")
    assert text(ui) == "hixhihihix"
    os.unlink(init)


def test_a_prompt_of_a_command_run_by_name_is_answered_by_the_steps_after_it(
    ui: HeadlessUI,
) -> None:
    ui.keys("<f3>", "M-x")
    ui.type("t.ask\n")
    assert ui.prompt == "Say: "
    ui.type("yo\n")
    ui.keys("<f4>")
    # `execute_command` called `t.ask`, which has no step of its own: its
    # question is answered by what was typed, and that is recorded.
    assert steps(ui) == [
        Step("execute_command", {"name": "t.ask"}),
        Step("self_insert", {"text": "y"}),
        Step("self_insert", {"text": "o"}),
        Step("minibuffer.submit"),
    ]
    ui.keys("<f4>")
    assert text(ui) == "yoyo" and ui.prompt is None


def test_what_the_mouse_does_is_not_recorded(ui: HeadlessUI) -> None:
    fill(ui, "abc\ndef\n")
    ui.keys("<f3>", "x")
    ui.mouse(2, 1)
    ui.keys("<f4>")
    assert ui.message == "Macro recorded: 1 step, without what the mouse did"
    assert steps(ui) == [Step("self_insert", {"text": "x"})]


def test_running_while_recording_and_with_no_macro_is_refused(ui: HeadlessUI) -> None:
    ui.keys("C-x", "e")
    assert ui.message == "No macro has been recorded"
    ui.keys("C-x", ")")
    assert ui.message == "No macro is being recorded"
    ui.keys("<f3>", "<f3>")
    assert ui.message == "A macro is being recorded already"
    ui.keys("C-x", "e")
    assert ui.message == "A macro is being recorded: end it first"
    ui.keys("<f4>")
    assert ui.message == "Nothing was recorded: the last macro is kept"


def test_a_macro_is_not_saved_under_an_init_file_with_unsaved_changes(ui: HeadlessUI) -> None:
    init = Path(value(ui, "str(__import__('rig.paths').paths.init_file())"))
    init.parent.mkdir(parents=True, exist_ok=True)
    init.write_text("x = 1\n", encoding="utf-8")
    ui.keys("<f3>", "y", "<f4>")
    ui.call("macro.name", "t.unsaved")
    ui.eval(f"_i = ed.buffers.visit({str(init)!r}); _i.insert(0, '# not saved yet\\n')")
    ui.call("macro.save")
    assert ui.message.endswith("init.py has changes that are not saved: save it first")
    assert init.read_text(encoding="utf-8") == "x = 1\n"
    ui.eval("ed.buffers.kill(_i)")
    ui.call("macro.save")
    assert init.read_text(encoding="utf-8").startswith("x = 1\n\n# The keyboard macro t.unsaved")
    os.unlink(init)


def test_the_key_of_a_macro_belongs_to_whoever_defined_the_macro() -> None:
    from rig.keymap import global_map
    from rig.ownership import ownership

    macros.define("t.owned", [Step("start_of_line")], key="<f20>", owner="t_some_module")
    try:
        assert global_map.lookup(["<f20>"]) == "t.owned"
        # Taken out of its module, the command goes, and its key with it.
        ownership.release("t_some_module")
        assert global_map.lookup(["<f20>"]) is None
    finally:
        macros.defined.pop("t.owned", None)
        global_map.unbind("<f20>")

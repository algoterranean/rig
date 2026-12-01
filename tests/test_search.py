"""Searching text: patterns and switches, replacing, a project's files (SEARCH 10)."""

from __future__ import annotations

import os
import re
import subprocess
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest

from rig import search
from rig.frontends.session import label_text
from rig.search import BadPattern, Hit, Switches
from rig.testing import running_engine
from rig.testing.headless import HeadlessUI

# -- with no engine: matching ----------------------------------------------------


def spans(text: str, pattern: str, **switches: bool) -> list[tuple[int, int]]:
    on = Switches(**switches)
    word = search.is_word if on.word else None
    return search.find(text, search.compile_pattern(pattern, on), word=word)


def test_literal_text_is_matched_as_it_is_typed() -> None:
    assert spans("a.c abc a.c", "a.c") == [(0, 3), (8, 11)]
    assert spans("aaaa", "aa") == [(0, 2), (2, 4)]  # no overlaps
    assert spans("x", "") == [] and spans("", "x") == []


def test_case_is_ignored_until_the_pattern_has_a_capital_or_the_switch_is_on() -> None:
    text = "Thing thing THING"
    assert spans(text, "thing") == [(0, 5), (6, 11), (12, 17)]
    assert spans(text, "Thing") == [(0, 5)]
    assert spans(text, "thing", case=True) == [(6, 11)]
    # In a regular expression a letter after a backslash is not a capital.
    assert search.folds(r"\Wthing\S", regexp=True) and not search.folds(r"\Wthing\S")
    assert spans(text, r"thing\b", regexp=True) == [(0, 5), (6, 11), (12, 17)]
    assert spans(text, r"T\w+", regexp=True) == [(0, 5), (12, 17)]


def test_whole_word_asks_for_no_word_character_on_either_side() -> None:
    text = "cat concat cat_ cats cat"
    assert spans(text, "cat", word=True) == [(0, 3), (21, 24)]
    assert spans(text, "c.t", word=True, regexp=True) == [(0, 3), (21, 24)]
    # The test of a word character is the caller's: a syntax table's, for a buffer.
    found = search.find(text, search.compile_pattern("cat"), word=lambda ch: ch.isalnum())
    assert found == [(0, 3), (11, 14), (21, 24)]


def test_a_regular_expression_is_one_of_python_and_works_by_the_line() -> None:
    text = "one 1\ntwo 22\nthree 333\n"
    assert spans(text, r"\d+", regexp=True) == [(4, 5), (10, 12), (19, 22)]
    assert spans(text, r"^t\w+", regexp=True) == [(6, 9), (13, 18)]
    assert spans(text, r"\d$", regexp=True) == [(4, 5), (11, 12), (21, 22)]
    assert spans(text, r"o.t", regexp=True) == []  # `.` does not cross a line end
    assert spans(text, r"\d\nt", regexp=True) == [(4, 7), (11, 14)]  # a pattern may
    assert spans("a+b", "a+", regexp=False) == [(0, 2)]


def test_a_pattern_that_does_not_compile_is_a_bad_pattern() -> None:
    with pytest.raises(BadPattern, match="unterminated"):
        search.compile_pattern("(a", Switches(regexp=True))
    assert search.compile_pattern("(a").pattern == r"\(a"  # as text it is fine


def test_a_pattern_that_matches_nothing_at_all_does_not_loop() -> None:
    assert spans("abc", "x*", regexp=True) == []
    assert spans("axxb", "x*", regexp=True) == [(1, 3)]
    assert spans("a\n\nb", "^", regexp=True) == []
    compiled = search.compile_pattern("x*", Switches(regexp=True))
    assert search.find("axb", compiled, empty=True) == [(0, 0), (1, 2), (2, 2), (3, 3)]
    assert search.find("a\nb", search.compile_pattern("$", Switches(regexp=True)), empty=True) == [
        (1, 1),
        (3, 3),
    ]


def test_a_search_can_be_kept_to_a_part_of_the_text() -> None:
    compiled = search.compile_pattern("a")
    assert search.find("aaaaa", compiled, start=1, end=3) == [(1, 2), (2, 3)]


def test_only_literal_text_in_a_small_buffer_is_searched_directly() -> None:
    assert search.quick("x" * search.QUICK, Switches())
    assert not search.quick("x" * (search.QUICK + 1), Switches())
    assert not search.quick("x", Switches(regexp=True))


def test_work_in_the_background_gives_its_result_or_its_error() -> None:
    assert search.in_background(divmod, 7, 2).result(5) == (3, 1)
    # Whoever stops waiting cannot cancel it: the thread still has a future to answer.
    gate = threading.Event()
    waited = search.in_background(lambda: gate.wait(5))
    assert waited.cancel() is False
    gate.set()
    assert waited.result(5) is True
    with pytest.raises(ZeroDivisionError):
        search.in_background(lambda: 1 // 0).result(5)


# -- with no engine: replacing ---------------------------------------------------


def replaced(text: str, pattern: str, new: str, **switches: bool) -> str:
    on = Switches(**switches)
    compiled = search.compile_pattern(pattern, on)
    word = search.is_word if on.word else None
    found = search.replacements(text, compiled, search.expander(compiled, new, on), word=word)
    for start, end, by in reversed(found):
        text = text[:start] + by + text[end:]
    return text


def test_a_replacement_is_text_unless_regular_expressions_are_on() -> None:
    assert replaced("a.b a.b", "a.b", r"\1") == r"\1 \1"
    assert replaced("x=1, y=22", r"(\w)=(\d+)", r"\2=\1", regexp=True) == "1=x, 22=y"
    assert replaced("x=1", r"(?P<name>\w)=", r"\g<name>: ", regexp=True) == "x: 1"
    assert replaced("a b", " ", r"\n", regexp=True) == "a\nb"
    assert replaced("Cat cat", "cat", "dog") == "dog dog"  # the case is not carried over


def test_an_empty_match_can_be_replaced() -> None:
    assert replaced("a\nb\n", "^", "# ", regexp=True) == "# a\n# b\n# "
    assert replaced("a\nb", "$", ";", regexp=True) == "a;\nb;"
    assert replaced("axb", "x*", "-", regexp=True) == re.sub("x*", "-", "axb")


def test_a_template_that_names_a_group_the_pattern_has_not_is_refused() -> None:
    on = Switches(regexp=True)
    compiled = search.compile_pattern("(a)", on)
    with pytest.raises(BadPattern, match="Bad replacement"):
        search.expander(compiled, r"\2", on)
    with pytest.raises(BadPattern, match="Bad replacement"):
        search.expander(compiled, r"\g<nobody>", on)
    assert search.expander(compiled, r"\2", Switches())(None) == r"\2"  # type: ignore[arg-type]


# -- with no engine: the lines of a result -----------------------------------------


def test_the_lines_that_match_have_their_number_their_column_and_their_matches() -> None:
    text = "one two\nnothing\ntwo and two\r\nlast two"
    found = search.hits(text, search.compile_pattern("two"))
    assert found == [
        Hit(1, 4, "one two", ((4, 7),)),
        Hit(3, 0, "two and two", ((0, 3), (8, 11))),
        Hit(4, 5, "last two", ((5, 8),)),
    ]
    assert search.hits(text, search.compile_pattern("two"), limit=2) == found[:2]
    assert search.hits(text, search.compile_pattern("absent")) == []


def test_a_match_over_several_lines_is_listed_once_at_its_first() -> None:
    compiled = search.compile_pattern(r"b\nc", Switches(regexp=True))
    assert search.hits("a b\nc d\n", compiled) == [Hit(1, 2, "a b", ((2, 3),))]


def test_a_long_line_is_cut_around_its_first_match() -> None:
    line = "x" * 500 + "needle" + "y" * 500 + "needle"
    (hit,) = search.hits(line, search.compile_pattern("needle"))
    assert hit.column == 500 and len(hit.text) == search.MAX_LINE + 2
    assert hit.text.startswith("…x") and hit.text.endswith("y…")
    assert [hit.text[a:b] for a, b in hit.spans] == ["needle"]  # the second is cut off
    (short,) = search.hits("needle" + "y" * 500, search.compile_pattern("needle"))
    assert short.text.startswith("needle") and short.spans == ((0, 6),)


def test_the_results_of_a_file_are_a_heading_and_a_line_for_each() -> None:
    lines = [Hit(3, 4, "one two", ((4, 7),)), Hit(120, 0, "two", ((0, 3),))]
    text, marks = search.group("src/a.py", "/p/src/a.py", lines)
    assert text == "src/a.py\n    3: one two\n  120: two\n"
    shown = [(text[a:b], props) for a, b, props in marks]
    assert shown == [
        ("src/a.py", {"face": "heading", "jump": ("/p/src/a.py", 1)}),
        ("    3: one two", {"jump": ("/p/src/a.py", 3, 4), "result": True}),
        ("    3", {"face": "dim"}),
        ("two", {"face": "match"}),
        ("  120: two", {"jump": ("/p/src/a.py", 120, 0), "result": True}),
        ("  120", {"face": "dim"}),
        ("two", {"face": "match"}),
    ]


def test_files_are_searched_and_the_ones_that_are_not_text_are_passed_over(tmp_path: Path) -> None:
    (tmp_path / "a.txt").write_text("needle one\r\nneedle two\r\n")
    (tmp_path / "b.txt").write_text("nothing here\n")
    (tmp_path / "c.bin").write_bytes(b"needle\0needle")
    (tmp_path / "d.txt").write_text("saved text\n")
    (tmp_path / "e.txt").write_bytes(b"bad \xff needle\n")
    names = ["a.txt", "b.txt", "c.bin", "d.txt", "e.txt", "gone.txt"]
    compiled = search.compile_pattern("needle")
    unsaved = {os.path.realpath(tmp_path / "d.txt"): "an unsaved needle\n"}
    found = search.search_files(tmp_path, names, unsaved, compiled)
    assert [(name, [(h.line, h.text) for h in lines]) for name, lines in found] == [
        ("a.txt", [(1, "needle one"), (2, "needle two")]),
        ("d.txt", [(1, "an unsaved needle")]),
        ("e.txt", [(1, "bad � needle")]),
    ]
    # A link to a file with unsaved text is searched as that text is.
    (tmp_path / "link.txt").symlink_to(tmp_path / "d.txt")
    linked = search.search_files(tmp_path, ["link.txt"], unsaved, compiled)
    assert [(name, [h.text for h in lines]) for name, lines in linked] == [
        ("link.txt", ["an unsaved needle"])
    ]
    assert search.search_files(tmp_path, ["link.txt"], {}, compiled) == []
    limited = search.search_files(tmp_path, names, {}, compiled, limit=1)
    assert [(name, len(lines)) for name, lines in limited] == [("a.txt", 1)]
    (tmp_path / "big.txt").write_bytes(b"needle\n" * (search.MAX_FILE // 7 + 1))
    assert search.search_files(tmp_path, ["big.txt"], {}, compiled) == []


def test_the_switches_that_are_on_are_named_before_a_label_drawn_as_text() -> None:
    switches = [
        {"name": "regexp", "text": ".*", "on": True},
        {"name": "case", "text": "Aa", "on": False},
        {"name": "word", "text": "W", "on": True},
    ]
    label = [[None, "Search: ", 0]]
    assert label_text({"label": label, "switches": switches}) == "[.* W] Search: "
    assert label_text({"label": label, "switches": [{**s, "on": False} for s in switches]}) == (
        "Search: "
    )
    assert label_text({"label": label}) == "Search: " and label_text({}) == ""
    assert search.describe(Switches(regexp=True, word=True)) == ".* W"


# -- against a running engine ------------------------------------------------------

TEXT = """one two three
Two plus two is four
twofold, and one more
"""


@pytest.fixture(scope="module")
def engine() -> Iterator[Path]:
    with running_engine() as path:
        yield path


@pytest.fixture
def ui(engine: Path, tmp_path: Path) -> Iterator[HeadlessUI]:
    with HeadlessUI(engine, rows=20, cols=70) as session:
        path = tmp_path / "sample.txt"
        path.write_text(TEXT)
        session.eval(f"_w = ed.frames[{session.frame_id}].window")
        session.open(path)
        session.eval("_b = _w.buffer")
        # The switches are kept for the session: each test starts with them off.
        session.eval("from rig.live import forget as _forget; _forget('search.switches')")
        session.eval("ed.options.search_timeout = 2.0")
        yield session
        session.eval("ed.buffers.kill(_b); _w.show(ed.buffers.get('*scratch*'))")


def value(ui: HeadlessUI, expr: str) -> Any:
    return eval(ui.client.eval(expr))  # noqa: S307 - a repr from our own engine


def until(ui: HeadlessUI, test: Callable[[], bool], seconds: float = 10.0) -> None:
    """Wait for something that the engine does in its own time."""
    deadline = time.monotonic() + seconds
    while not test():
        assert time.monotonic() < deadline, "timed out"
        time.sleep(0.02)
        ui.idle()


MATCHES = "[_b[s.start:s.end] for s in sorted(_b.layer('search'), key=lambda s: s.start)]"


def test_the_three_switches_of_the_search_box(ui: HeadlessUI) -> None:
    ui.keys("C-s")
    ui.type("two")
    assert ui.prompt == "Search [1/4]: two"
    ui.keys("M-w")  # whole words
    assert ui.prompt == "[W] Search [1/3]: two" and value(ui, MATCHES) == ["two", "Two", "two"]
    ui.keys("M-c")  # and this case
    assert ui.prompt == "[Aa W] Search [1/2]: two" and value(ui, MATCHES) == ["two", "two"]
    ui.keys("M-w", "M-c", "M-r")  # a regular expression, and nothing else
    assert ui.prompt == "[.*] Search [1/4]: two"
    ui.keys("C-a", "^")
    assert ui.prompt == "[.*] Search [1/2]: ^two" and value(ui, MATCHES) == ["Two", "two"]
    assert value(ui, "_b.line_of(_w.cursor.pos)") == 2
    ui.keys("C-e", "(")
    # Said in the label, and nothing is raised.
    assert ui.prompt_label() == ("[.*] Bad pattern (missing ), unterminated subpattern): ")
    assert value(ui, MATCHES) == []
    ui.keys("<backspace>", "f", "?")
    assert value(ui, MATCHES) == ["Two", "twof"]
    # What the frontend is told, to draw the switches as it likes.
    told = next(iter(ui.model.minibuffers.values()), None) or ui.model.prompt
    assert told is not None
    assert [(s["name"], s["text"], s["on"], s["command"]) for s in told[1]["switches"]] == [
        ("regexp", ".*", True, "search.toggle_regexp"),
        ("case", "Aa", False, "search.toggle_case"),
        ("word", "W", False, "search.toggle_word"),
    ]
    ui.keys("<return>")
    assert value(ui, "_w.selections.primary.text") == "Two"
    # The switches are as they were left, the next time.
    ui.keys("C-s")
    assert ui.prompt == "[.*] Search: "
    ui.keys("M-r")
    assert ui.prompt == "Search: "
    ui.keys("C-g")
    assert value(ui, "ed.buffers.get('*traceback*') is None")


def test_a_pattern_that_matches_only_nothing_finds_nothing(ui: HeadlessUI) -> None:
    ui.keys("C-s", "M-r")
    ui.type("x*")
    assert ui.prompt == "[.*] No match: x*" and value(ui, MATCHES) == []
    ui.keys("C-a", "s")
    assert ui.prompt == "[.*] Search [1/2]: sx*" and value(ui, MATCHES) == ["s", "s"]
    ui.keys("C-g")


def test_c_w_in_a_regular_expression_takes_the_word_as_text(ui: HeadlessUI) -> None:
    ui.eval("_b.insert(0, 'a.b a.b axb\\n'); _w.selections.set([(0, 0)])")
    ui.keys("C-s", "M-r")
    ui.type("a")
    ui.keys("C-w")
    assert (ui.prompt or "").endswith(r"a\.b") and value(ui, MATCHES) == ["a.b", "a.b"]
    ui.keys("C-g")


def test_a_pattern_that_is_too_slow_is_given_up_and_the_keys_are_still_answered(
    ui: HeadlessUI,
) -> None:
    ui.eval(f"_b.insert(0, {'a' * 25 + 'b'!r} + '\\n'); _w.selections.set([(0, 0)])")
    ui.eval("ed.options.search_timeout = 0.3")
    ui.keys("C-s", "M-r")
    began = time.monotonic()
    ui.type("(a+)+$")
    assert ui.prompt == "[.*] Searching: (a+)+$"
    assert time.monotonic() - began < 1.5  # the engine did not wait for it
    until(ui, lambda: ui.prompt == "[.*] Pattern too slow: (a+)+$")
    assert value(ui, MATCHES) == []
    # A pattern that is quick is found as before, while the slow one is still going.
    ui.keys("C-a", "C-k")
    ui.type("t.o")
    assert ui.prompt == "[.*] Search [1/4]: t.o"
    ui.keys("C-g")


def test_a_search_that_takes_a_while_is_shown_when_it_answers(ui: HeadlessUI) -> None:
    ui.eval(f"_b.insert(0, {'a' * 21 + 'b'!r} + '\\n'); _w.selections.set([(0, 0)])")
    ui.keys("C-s", "M-r")
    ui.type("(a+)+$|four")
    until(ui, lambda: ui.prompt == "[.*] Search [1/1]: (a+)+$|four")
    assert value(ui, "_w.selections.primary.text") == "four"
    ui.keys("C-g")


# -- against a running engine: replacing ---------------------------------------------


def replace(
    ui: HeadlessUI, pattern: str, new: str, *, key: str = "M-%", switches: str = ""
) -> None:
    """Run a replace command and answer its two prompts."""
    ui.keys(key)
    assert ui.prompt_label().endswith("Replace: ")
    for switch in switches.split():
        ui.keys(switch)
    ui.type(pattern)
    ui.keys("<return>")
    assert ui.prompt_label() == f"Replace {pattern} with: "
    ui.type(new)
    ui.keys("<return>")


def test_replace_stops_at_each_match_and_asks(ui: HeadlessUI) -> None:
    replace(ui, "two", "2")
    assert ui.prompt is None and ui.message == "Replace with 2? (y, n, !, ., q) [1/4]"
    assert value(ui, "(_w.selections.primary.start, _w.selections.primary.text)") == (4, "two")
    assert value(ui, MATCHES) == ["Two", "two", "two"]  # the ones still to come
    ui.keys("y")
    assert ui.message == "Replace with 2? (y, n, !, ., q) [2/4]"
    assert value(ui, "_w.selections.primary.text") == "Two"
    ui.keys("x")  # not an answer: the question is asked again
    assert ui.message.startswith("y replaces, n skips") and ui.message.endswith("stops [2/4]")
    assert value(ui, "_w.selections.primary.text") == "Two"
    ui.keys("n", "!")
    assert ui.message == "Replaced 3 of 4 matches"
    assert value(ui, "_b.text") == "one 2 three\nTwo plus 2 is four\n2fold, and one more\n"
    assert value(ui, MATCHES) == []
    # One run of the command is one undo step.
    ui.keys("C-/")
    assert value(ui, "_b.text") == TEXT


def test_replace_counts_by_what_the_buffer_took_and_not_by_what_it_was_given(
    ui: HeadlessUI,
) -> None:
    # A buffer makes `\r\n` one line end, so the text grows by less than the
    # replacement is long.  The matches after it are still where they are.
    replace(ui, "two", r"\r\n", switches="M-r")
    ui.keys("y", "y", "y", "q")
    assert ui.message == "Replaced 3 of 4 matches"
    assert value(ui, "_b.text") == "one \n three\n\n plus \n is four\ntwofold, and one more\n"
    ui.keys("C-/")
    assert value(ui, "_b.text") == TEXT


def test_replace_can_be_stopped_and_keeps_what_it_did(ui: HeadlessUI) -> None:
    replace(ui, "two", "2")
    ui.keys("y", "q")
    assert ui.message == "Replaced 1 of 4 matches"
    assert value(ui, "_b.text").startswith("one 2 three\nTwo plus two")
    ui.keys("C-/")
    ui.eval("_w.selections.set([(0, 0)])")
    replace(ui, "two", "2")
    ui.keys(".")  # this one, and no more
    assert ui.message == "Replaced 1 of 4 matches"
    ui.keys("C-/")
    ui.eval("_w.selections.set([(0, 0)])")
    replace(ui, "two", "2")
    ui.keys("n", "y", "C-g")
    assert ui.message == "Replaced 1 of 4 matches"
    assert value(ui, "_b.text").startswith("one two three\n2 plus two")
    ui.keys("C-/")
    assert value(ui, "_b.text") == TEXT


def test_replace_all_does_not_ask_and_starts_at_the_cursor(ui: HeadlessUI) -> None:
    ui.eval("_p = _b.text.index('Two'); _w.selections.set([(_p, _p)])")
    replace(ui, "two", "2", key="C-M-%")
    assert ui.message == "Replaced 3 matches"
    assert value(ui, "_b.text") == "one two three\n2 plus 2 is four\n2fold, and one more\n"
    ui.keys("C-/")
    assert value(ui, "_b.text") == TEXT


def test_a_selection_of_more_than_one_line_is_all_that_is_searched(ui: HeadlessUI) -> None:
    ui.eval("_p = _b.line_start(2); _w.selections.set([(_p, _b.line_start(3) + 3)])")
    replace(ui, "(t)(w)o", r"\2\1\g<1>", key="C-M-%", switches="M-r M-c")
    assert ui.message == "Replaced 2 matches"
    assert value(ui, "_b.text") == "one two three\nTwo plus wtt is four\nwttfold, and one more\n"
    ui.keys("C-/")
    # The start of every line of the selection: a match of no width.
    ui.eval("_w.selections.set([(0, _b.line_start(2) + 1)])")
    replace(ui, "^", "> ", key="C-M-%")
    assert (
        value(ui, "_b.text") == "> one two three\n> Two plus two is four\ntwofold, and one more\n"
    )
    ui.keys("C-/")
    assert value(ui, "_b.text") == TEXT


def test_what_cannot_be_replaced_is_said_and_nothing_changes(ui: HeadlessUI) -> None:
    replace(ui, "(two)", r"\3", switches="M-r")
    assert ui.message.startswith("Bad replacement (invalid group reference 3")
    ui.keys("M-%")
    ui.type("(two")
    ui.keys("<return>")
    assert ui.prompt is None and ui.message.startswith("missing ), unterminated subpattern")
    ui.keys("M-%", "M-r")  # as text, it is a pattern like any other
    assert ui.prompt_label() == "Replace: "
    ui.type("(two")
    ui.keys("<return>", "x", "<return>")
    assert ui.message == "No match after the cursor"
    ui.keys("M-%", "<return>")
    assert ui.message == "No pattern given"
    assert value(ui, "(_b.text, _b.modified)") == (TEXT, False)
    ui.eval("_b.read_only = True")
    ui.keys("M-%")
    assert ui.prompt is None and "read-only" in ui.message
    ui.eval("_b.read_only = False")


# -- against a running engine: a project ---------------------------------------------

WORKBENCH = {"capabilities": ["panels", "workbench"]}
RESULTS = "ed.buffers.get('*search*')"


@pytest.fixture
def project(tmp_path: Path) -> Path:
    root = (tmp_path / "alpha").resolve()
    files = {
        ".gitignore": "ignored/\n",
        "a.py": "alpha needle\nbeta\nNeedle again needle\n",
        "src/b.txt": "nothing\nneedle here\n",
        "ignored/x.txt": "needle that git ignores\n",
    }
    for name, text in files.items():
        file = root / name
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(text)
    (root / "bin.dat").write_bytes(b"needle\0needle\n")
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)
    return root


@pytest.fixture
def pui(tmp_path: Path) -> Iterator[HeadlessUI]:
    env = {"RIG_DATA_DIR": str(tmp_path / "data")}
    with (
        running_engine(env=env) as path,
        HeadlessUI(path, rows=24, cols=90, attach=WORKBENCH) as session,
    ):
        session.eval(f"_f = ed.frames[{session.frame_id}]")
        yield session


def search_project(ui: HeadlessUI, pattern: str, *switches: str) -> str:
    """Search the project and give the text of the results when it is done."""
    ui.keys("s-F", *switches)
    assert ui.prompt_label().endswith("Search project: ")
    ui.type(pattern)
    ui.keys("<return>")
    return finished(ui)


def finished(ui: HeadlessUI) -> str:
    until(ui, lambda: value(ui, f"{RESULTS}.locals['search'].finished"))
    return value(ui, f"{RESULTS}.text")


def place(ui: HeadlessUI) -> tuple[str, int, int]:
    """The buffer, line and column that the main area's cursor is at."""
    return value(ui, "(_f.window.buffer.name, *_f.window.buffer.line_offset(_f.window.cursor.pos))")


def test_a_project_is_searched_and_each_result_is_a_link(pui: HeadlessUI, project: Path) -> None:
    ui = pui
    ui.call("project.add", str(project))
    # A buffer with unsaved changes is searched in place of its file.
    ui.open(project / "src" / "b.txt")
    ui.eval("_f.window.buffer.insert(0, 'an unsaved needle\\n')")
    text = search_project(ui, "needle")
    assert text == (
        "Search: needle\n"
        "\n"
        "a.py\n"
        "    1: alpha needle\n"
        "    3: Needle again needle\n"
        "src/b.txt\n"
        "    1: an unsaved needle\n"
        "    3: needle here\n"
        "\n"
        "4 results in 2 files.\n"
    )
    assert ui.message == "4 results in 2 files."
    assert value(ui, f"({RESULTS}.read_only, {RESULTS}.mode.name, ed.view.buffer.name)") == (
        True,
        "search-results",
        "*search*",
    )
    faces = f"[(s.get('face'), {RESULTS}[s.start:s.end]) for s in {RESULTS}.layer('results')]"
    marked = [found for face, found in value(ui, faces) if face == "match"]
    assert marked == ["needle", "Needle", "needle", "needle", "needle"]
    assert ("heading", "src/b.txt") in value(ui, faces)
    # Return on a line goes to its place: the line, and the column of the match.
    ui.eval(f"_p = {RESULTS}.text.index('    3: Needle'); ed.view.selections.set([(_p, _p)])")
    ui.keys("<return>")
    assert place(ui) == ("a.py", 3, 0) and value(ui, "ed.view is _f.window")
    # The next result is the one after it, from any window.
    ui.keys("M-g", "n")
    assert place(ui) == ("b.txt", 1, 11)
    ui.keys("M-g", "n")
    assert place(ui) == ("b.txt", 3, 0)
    ui.keys("M-g", "n")
    assert ui.message == "No more results" and place(ui) == ("b.txt", 3, 0)
    ui.keys("M-g", "p", "M-g", "p")
    assert place(ui) == ("a.py", 3, 0)
    ui.keys("M-g", "p", "M-g", "p")
    assert ui.message == "No earlier results" and place(ui) == ("a.py", 1, 6)
    # The list shows which result that is.
    assert value(ui, f"[{RESULTS}[s.start:s.end] for s in {RESULTS}.layer('result-current')]") == [
        "    1: alpha needle"
    ]
    # A file's name is a link to the file.
    ui.eval(f"_v = ed.show({RESULTS}, 'search', focus=True)")
    ui.eval(f"_p = {RESULTS}.text.index('src/b.txt'); _v.selections.set([(_p, _p)])")
    ui.keys("<return>")
    assert place(ui) == ("b.txt", 1, 0)


def test_a_project_search_has_the_switches_and_a_limit(pui: HeadlessUI, project: Path) -> None:
    ui = pui
    ui.call("project.add", str(project))
    text = search_project(ui, r"^\w+ needle$", "M-r", "M-c")
    assert text == (
        "Search: ^\\w+ needle$  [.* Aa]\n\na.py\n    1: alpha needle\n\n1 result in 1 file.\n"
    )
    ui.keys("M-g", "n")  # a new search starts from its first result
    assert place(ui) == ("a.py", 1, 0)
    text = search_project(ui, "absent", "M-r", "M-c")
    assert text == "Search: absent\n\n\nNo results in 4 files.\n"
    ui.keys("M-g", "n")
    assert ui.message == "No results"
    ui.eval("ed.options.search_result_limit = 2")
    text = search_project(ui, "needle")
    assert text.endswith("    3: Needle again needle\n\nStopped at 2 results: there may be more.\n")
    assert "src/b.txt" not in text
    ui.keys("s-F")
    ui.type("(")
    ui.keys("M-r", "<return>")
    assert ui.message.startswith("missing ), unterminated subpattern")


def test_a_project_search_shows_results_as_they_arrive_and_can_be_stopped(
    pui: HeadlessUI, tmp_path: Path
) -> None:
    ui = pui
    root = (tmp_path / "many").resolve()
    root.mkdir()
    for number in range(100):
        (root / f"f{number:03}.txt").write_text(f"needle {number}\n")
    ui.call("project.add", str(root))
    # Each group of files takes a while, as a large project's would.
    ui.eval(
        "import time as _time, rig.search as _s; _real = _s.search_files\n"
        "def _slow(*args, **kwargs):\n"
        "    _time.sleep(0.4)\n"
        "    return _real(*args, **kwargs)\n"
        "_s.search_files = _slow"
    )
    ui.keys("s-F")
    ui.type("needle")
    ui.keys("<return>")
    until(ui, lambda: "f039.txt" in value(ui, f"{RESULTS}.text"))
    assert value(ui, f"{RESULTS}.locals['search'].finished") is False
    assert value(ui, "[t.name for t in ed.tasks]").count("search") == 1
    assert value(ui, "ed.view.buffer.name") == "*search*"
    ui.keys("M-g", "n")  # the results there are can be used meanwhile
    assert place(ui) == ("f000.txt", 1, 0)
    ui.eval(f"ed.show({RESULTS}, 'search', focus=True)")
    ui.keys("C-g")
    text = finished(ui)
    stopped = re.search(r"\nStopped: (\d+) results so far\.\n$", text)
    assert stopped is not None and int(stopped.group(1)) in (40, 80)
    until(ui, lambda: "search" not in value(ui, "[t.name for t in ed.tasks]"))
    # `g` searches again, for the same pattern.
    ui.eval("_s.search_files = _real")
    ui.keys("g")
    assert finished(ui).endswith("\n100 results in 100 files.\n")
    ui.keys("C-g")  # with nothing running it is the C-g of any buffer
    assert ui.message == "Quit"

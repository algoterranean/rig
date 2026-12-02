"""Completion of words from open text, and the popup at the cursor (doc/TYPING.md 4)."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from rig import words
from rig.testing import running_engine
from rig.testing.headless import HeadlessUI

# -- the candidates: no engine -----------------------------------------------------------


def complete(text: str, others: list[tuple[str, str]] | None = None, **kw: Any) -> list[str]:
    """The candidates for the word that ends at the `|` in TEXT."""
    pos = text.index("|")
    text = text.replace("|", "")
    start = pos
    while start > 0 and (text[start - 1].isalnum() or text[start - 1] in "_-'"):
        start -= 1
    found = words.candidates(text[start:pos], text, pos, others or [], **kw)
    return [word for word, _ in found]


def test_the_nearest_word_is_first() -> None:
    assert complete("alpha albatross x al| alone xx xx almond") == [
        "alone",  # one character after the cursor
        "albatross",  # three before it
        "almond",
        "alpha",
    ]
    # Of two that are as near, the one before the cursor is first.
    assert complete("abc a|  abd") == ["abc", "abd"]
    # A word is given once, by its nearest use.
    assert complete("nab nob x x x n| x x nob nab") == ["nob", "nab"]


def test_what_is_not_offered() -> None:
    # The prefix itself, though it is a word of the text, and the word the cursor is in.
    assert complete("al also al| al") == ["also"]
    assert complete("value val|id valid") == ["valid", "value"]
    # A word that only has the prefix inside it.
    assert complete("signal al| metal") == []
    assert words.candidates("", "some text", 4) == []


def test_case() -> None:
    assert complete("Table tablet TABLE ta|") == ["TABLE", "tablet", "Table"]
    assert complete("Table tablet TABLE Ta|") == ["Table"]


def test_what_a_word_is_comes_from_the_syntax_table() -> None:
    assert complete("foo_bar foo-baz fo|") == ["foo", "foo_bar"]
    assert complete("foo_bar foo-baz fo|", word_chars="_-") == ["foo-baz", "foo_bar"]
    assert complete("don't doesn't do|", word_chars="'") == ["doesn't", "don't"]
    assert complete("foo_bar foo fo|", word_chars="") == ["foo"]
    assert complete("naïve naïveté na|") == ["naïveté", "naïve"]


def test_the_words_of_other_texts_follow() -> None:
    found = words.candidates(
        "re",
        "result re",
        9,
        [("a.py", "return result render"), ("b.py", "render repeat")],
    )
    assert found == [("result", ""), ("return", "a.py"), ("render", "a.py"), ("repeat", "b.py")]


def test_no_more_of_the_other_texts_is_read_than_is_looked_at(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class Text:
        """Something with a length that gives its text a piece at a time, as a buffer is."""

        def __init__(self, text: str) -> None:
            self.text = text
            self.taken = 0

        def __len__(self) -> int:
            return len(self.text)

        def __getitem__(self, piece: slice) -> str:
            found = self.text[piece]
            self.taken += len(found)
            return found

    monkeypatch.setattr(words, "LIMIT", 40)
    monkeypatch.setattr(words, "OTHERS_LIMIT", 100)
    others = [Text(f"word{n} " * 20) for n in range(6)]
    found = words.candidates("wo", "wo", 2, [(f"t{n}", text) for n, text in enumerate(others)])
    # (A word that the end of what was taken cuts short is not a word.)
    assert [word for word, _ in found] == ["word0", "word1", "word2"]
    assert [text.taken for text in others] == [40, 40, 20, 0, 0, 0]


def test_a_very_long_text_is_read_around_the_cursor() -> None:
    far = "wordfar " + "x " * words.LIMIT
    text = far + "wordnear wo"
    assert [w for w, _ in words.candidates("wo", text, len(text))] == ["wordnear"]


# -- in a running engine -----------------------------------------------------------------


@pytest.fixture(scope="module")
def engine() -> Iterator[Path]:
    with running_engine() as path:
        yield path


def value(ui: HeadlessUI, expr: str) -> Any:
    return eval(ui.client.eval(expr))  # noqa: S307 - a repr from our own engine


@pytest.fixture
def ui(engine: Path, tmp_path: Path) -> Iterator[HeadlessUI]:
    with HeadlessUI(engine, rows=20, cols=70) as session:
        path = tmp_path / "sample.py"
        path.write_text("configure = 1\nconfig = 2\nother = 3\n")
        (tmp_path / "second.py").write_text("constant = container\n")
        session.eval(f"_w = ed.frames[{session.frame_id}].window; _f = _w.frame")
        session.open(tmp_path / "second.py")
        session.open(path)
        session.eval("_b = _w.buffer; _w.selections.set([(len(_b), len(_b))])")
        yield session
        session.eval(
            "[ed.buffers.kill(b) for b in list(ed.buffers) if b.file is not None]; "
            "_w.show(ed.buffers.get('*scratch*'))"
        )
        session.client.notify("ui.detach")


def last_line(ui: HeadlessUI) -> str:
    return value(ui, "_b.text.split('\\n')[-1]")


def popup(ui: HeadlessUI) -> dict[str, Any] | None:
    return ui.model.popup


def test_complete_word_puts_the_candidates_in_turn(ui: HeadlessUI) -> None:
    ui.type("x = con")
    ui.keys("C-M-/")
    assert last_line(ui) == "x = config"
    # The list is at the start of the word, in the text.
    shown = popup(ui)
    assert shown is not None and shown["view"] == ui.view.id
    assert (shown["line"], shown["offset"], shown["selected"]) == (4, 4, 0)
    assert shown["items"] == [
        ["config", ""],
        ["configure", ""],
        ["constant", "second.py"],
        ["container", "second.py"],
    ]
    ui.keys("C-M-/")
    assert last_line(ui) == "x = configure" and popup(ui)["selected"] == 1  # type: ignore[index]
    ui.keys("C-M-/", "C-M-/")
    assert last_line(ui) == "x = container"
    ui.keys("C-M-/")  # after the last, what was typed
    assert last_line(ui) == "x = con" and popup(ui)["selected"] == -1  # type: ignore[index]
    ui.keys("C-M-/")
    assert last_line(ui) == "x = config" and popup(ui)["selected"] == 0  # type: ignore[index]
    # Any other key leaves the word and does what it always does.
    ui.type(".")
    assert last_line(ui) == "x = config." and popup(ui) is None
    # The presses were one step to undo; the full stop is another.
    ui.keys("C-/", "C-/")
    assert last_line(ui) == "x = con"


def test_the_keys_of_the_list(ui: HeadlessUI) -> None:
    ui.type("con")
    ui.keys("C-M-/", "<down>", "C-n")
    assert last_line(ui) == "constant"
    ui.keys("<up>", "C-p")
    assert last_line(ui) == "config"
    ui.keys("<up>")
    assert last_line(ui) == "con"
    ui.keys("<up>")
    assert last_line(ui) == "container"
    ui.keys("<escape>")  # what was typed is put back
    assert last_line(ui) == "con" and popup(ui) is None
    ui.keys("C-M-/", "C-g")
    assert last_line(ui) == "con" and popup(ui) is None
    # With the list gone, the keys are the buffer's again.
    ui.keys("<up>")
    assert value(ui, "_w.cursor.line") == 3
    # Backwards from the start is the last candidate.
    ui.keys("<down>")
    ui.call("complete_word.previous")
    assert last_line(ui) == "container"
    ui.keys("<return>")
    assert popup(ui) is None and value(ui, "_b.text").endswith("container\n")


def test_nothing_to_complete(ui: HeadlessUI) -> None:
    ui.type("zzz")
    ui.keys("C-M-/")
    assert ui.message == "Nothing that is open completes zzz" and popup(ui) is None
    ui.type(" ")
    ui.keys("C-M-/")
    assert ui.message == "No word before the cursor to complete"
    assert last_line(ui) == "zzz "


def test_every_cursor_with_the_same_word_is_completed(ui: HeadlessUI) -> None:
    ui.eval("_b.replace(len(_b), len(_b), 'oth oth con\\n')")
    ui.eval(
        "_p = _b.text.index('oth oth'); _w.selections.set([(_p + 3, _p + 3), (_p + 7, _p + 7), (_p + 11, _p + 11)], 0)"
    )
    ui.keys("C-M-/")
    assert value(ui, "_b.text").endswith("other other con\n")
    assert popup(ui)["offset"] == 0  # type: ignore[index]
    ui.keys("C-M-/")  # the only candidate: back to what was typed
    assert value(ui, "_b.text").endswith("oth oth con\n")
    assert value(ui, "len(_w.selections)") == 3


def test_a_linked_stop_of_a_snippet_is_completed_in_every_copy(ui: HeadlessUI) -> None:
    ui.type("init\tcon")
    ui.keys("C-M-/", "C-M-/")
    assert value(ui, "_b.text").endswith(
        "def __init__(self, configure):\n    self.configure = configure"
    )
    # TAB is the snippet's: the list does not take it.
    ui.keys("<tab>")
    assert popup(ui) is None
    assert "snippet" not in value(ui, "[m.name for m in _b.minor_modes]")


def test_the_list_goes_when_its_view_loses_the_keyboard(ui: HeadlessUI) -> None:
    ui.type("con")
    ui.keys("C-M-/")
    assert popup(ui) is not None
    ui.keys("M-x")
    # The prompt's own candidates are what is shown now.
    shown = popup(ui)
    assert shown is not None and shown["view"] != ui.view.id
    ui.keys("C-g")
    assert popup(ui) is None and last_line(ui) == "config"


def test_a_popup_of_ones_own(ui: HeadlessUI) -> None:
    """`Frame.show_popup` for anything: the keymap it is given comes first."""
    ui.eval(
        "from rig.completion import Candidate\n"
        "from rig.keymap import Keymap\n"
        "_k = Keymap('mine'); _k.bind('<tab>', 'end_of_line'); _closed = []\n"
        "_w.selections.set([(0, 0)])\n"
        "_p = _f.show_popup(_w, 3, [Candidate('one', 'first'), Candidate('two')], 1,"
        " keymap=_k, on_close=lambda: _closed.append(1))"
    )
    ui.idle()
    assert popup(ui) == {
        "items": [["one", "first"], ["two", ""]],
        "selected": 1,
        "view": ui.view.id,
        "line": 1,
        "offset": 3,
    }
    ui.keys("<tab>")  # the list's binding, not the mode's
    assert value(ui, "_w.cursor.pos") == len("configure = 1")
    assert popup(ui) is not None
    ui.eval("_p.selected = 0; _f.popup_changed()")
    ui.idle()
    assert popup(ui)["selected"] == 0  # type: ignore[index]
    # It goes when the view shows another buffer, and says so.
    ui.eval("_w.show(ed.buffers.get('*scratch*'))")
    ui.idle()
    assert popup(ui) is None and value(ui, "(_closed, _f.popup)") == ([1], None)
    ui.eval("_w.show(_b)")
    ui.eval("_p = _f.show_popup(_w, 0, [Candidate('a')]); _f.hide_popup()")
    ui.idle()
    assert popup(ui) is None


def test_the_terminal_draws_the_list_under_its_place(ui: HeadlessUI) -> None:
    ui.type("x = con")
    ui.keys("C-M-/")
    # The cell of the start of the word, six columns before the cursor's.
    cursor = ui.cursor_position()
    assert cursor is not None and cursor[0] == 3
    assert ui.popup_cell() == (cursor[0], cursor[1] - len("config"))
    ui.keys("M-x")
    assert ui.popup_cell() is None  # the prompt's list has its own place
    ui.keys("C-g")

"""A Markdown file drawn as a document (doc/PREVIEW.md): the engine's part."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from rig.testing import running_engine
from rig.testing.headless import HeadlessUI

DRAWS = {"capabilities": ["panels", "workbench", "preview"]}
PNG = bytes.fromhex(
    "89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c489"
    "0000000d49444154789c6360f8cf00000301010018dd8db00000000049454e44ae426082"
)
TEXT = "# Title\n\nSome *words* here.\n\n- one\n- two\n\nThe last paragraph.\n"


def value(ui: HeadlessUI, expr: str) -> Any:
    return eval(ui.client.eval(expr))  # noqa: S307 - a repr from our own engine


def actions(ui: HeadlessUI) -> list[list[Any]]:
    """What the frame was asked to do to the preview since this was last asked."""
    done = [action for _, action in ui.model.preview_actions]
    ui.model.preview_actions.clear()
    return done


def mode_shown(ui: HeadlessUI) -> str:
    return next(item["text"] for item in ui.model.status[1] if item.get("title") == "Mode")


@pytest.fixture
def ui() -> Iterator[HeadlessUI]:
    with running_engine() as path, HeadlessUI(path, rows=14, cols=80, attach=DRAWS) as session:
        yield session


@pytest.fixture
def long(ui: HeadlessUI, tmp_path: Path) -> Path:
    """A file of a hundred paragraphs, each on an odd line, shown in the window."""
    path = tmp_path / "long.md"
    path.write_text("".join(f"Paragraph {n}.\n\n" for n in range(1, 101)))
    ui.open(path)
    ui.idle()
    return path


@pytest.fixture
def notes(ui: HeadlessUI, tmp_path: Path) -> Path:
    path = tmp_path / "notes.md"
    path.write_text(TEXT)
    ui.open(path)
    ui.idle()
    return path


def test_the_frame_is_sent_the_document_and_then_told_to_stop(ui: HeadlessUI, notes: Path) -> None:
    assert ui.view.preview is None and mode_shown(ui) == "Markdown"
    ui.call("preview.toggle")
    shown = ui.view.preview
    assert shown is not None
    assert [(b["t"], b["line"]) for b in shown["blocks"]] == [
        ("heading", 1), ("p", 3), ("list", 5), ("p", 8),
    ]  # fmt: skip
    assert shown["blocks"][1]["c"][1] == ["em", [["t", "words", 3, 6]]]
    assert value(ui, "ed.window.preview") is True
    assert mode_shown(ui) == "Markdown Preview"
    # It is shown where the cursor is, at the height that it had in the text.
    assert actions(ui) == [["reveal", 1, 0, "same"]]
    ui.call("preview.toggle")
    assert ui.view.preview is None and value(ui, "ed.window.preview") is False
    assert mode_shown(ui) == "Markdown"


def test_the_keys_that_change_between_the_two(ui: HeadlessUI, notes: Path) -> None:
    ui.keys("C-c", "C-c")
    assert ui.view.preview is not None
    ui.keys("C-c", "C-c")
    assert ui.view.preview is None


def test_a_double_click_in_the_text_shows_the_document_there(ui: HeadlessUI, notes: Path) -> None:
    ui.mouse(3, 7)
    ui.mouse(3, 7, clicks=2)
    assert ui.view.preview is not None
    assert actions(ui) == [["reveal", 3, 7, "same"]]
    # The cursor is at the place, and no word was selected.
    assert ui.view.selections == [[3, 7, 3, 7]]


def test_a_double_click_in_the_document_shows_the_text_there(ui: HeadlessUI, notes: Path) -> None:
    ui.call("preview.toggle")
    ui.mouse(8, 4, area="preview")
    # One click moves the cursor in the text, which stays out of sight.
    assert ui.view.selections == [[8, 4, 8, 4]] and ui.view.preview is not None
    ui.mouse(5, 3, area="preview", clicks=2)
    assert ui.view.preview is None
    assert ui.view.selections == [[5, 3, 5, 3]]
    # A place past the end of the text, which a frontend could send, is the end of it.
    ui.call("preview.toggle")
    ui.mouse(99, 0, area="preview", clicks=2)
    assert ui.view.preview is None and ui.cursors() == [(9, 0)]


def test_a_click_in_the_document_gives_its_window_the_keyboard(ui: HeadlessUI, notes: Path) -> None:
    ui.call("preview.toggle")
    ui.call("split_window_right")
    first, second = value(ui, "[w.id for w in ed.frame.windows()]")
    assert value(ui, "ed.window.id") == second
    ui.client.notify("input.mouse", 1, "press", 1, "", first, "preview", 3, 2)
    ui.idle()
    assert value(ui, "ed.window.id") == first


def test_the_text_is_not_changed_from_a_window_that_shows_the_document(
    ui: HeadlessUI, notes: Path
) -> None:
    ui.call("preview.toggle")
    ui.type("x")
    assert "not for editing" in ui.message
    for key in ("<backspace>", "<return>", "C-d", "C-k"):
        ui.keys(key)
        assert "not for editing" in ui.message, key
    ui.call("kill_line")
    assert value(ui, "ed.buffer.text") == TEXT
    assert value(ui, "ed.buffer.modified") is False
    # In the text again, it is changed as ever.
    ui.call("preview.toggle")
    ui.type("x")
    assert value(ui, "ed.buffer.text") == "x" + TEXT


def test_keys_that_move_scroll_the_document(ui: HeadlessUI, notes: Path) -> None:
    ui.call("preview.toggle")
    actions(ui)
    ui.keys("C-v", "M-v", "C-n", "C-p", "M->", "M-<", "<space>")
    assert actions(ui) == [
        ["page_down"], ["page_up"], ["line_down"], ["line_up"], ["bottom"], ["top"], ["page_down"],
    ]  # fmt: skip
    assert ui.cursors() == [(1, 0)]  # the cursor in the text has not moved
    ui.call("preview.toggle")
    ui.keys("C-n")
    assert actions(ui) == [] and ui.cursors() == [(2, 0)]


def test_another_window_on_the_same_file_goes_on_showing_the_text(
    ui: HeadlessUI, notes: Path
) -> None:
    ui.call("preview.toggle")
    version = ui.view.preview["version"] if ui.view.preview else None
    ui.call("split_window_right")
    first, second = value(ui, "[w.id for w in ed.frame.windows()]")
    assert ui.model.views[first].preview is not None
    assert ui.model.views[second].preview is None
    # What is typed in the one is drawn in the other.
    ui.type("New ")
    assert value(ui, "ed.buffer.text") == "New " + TEXT
    shown = ui.model.views[first].preview
    assert shown is not None and shown["version"] != version
    assert shown["blocks"][0]["t"] == "p" and shown["blocks"][0]["c"][0][1] == "New # Title"
    # A newer state of the same document is not scrolled anywhere.
    assert [a for _, a in ui.model.preview_actions if a[0] == "reveal"] == [
        ["reveal", 1, 0, "same"]
    ]


def test_the_document_is_sent_once_for_each_state_of_the_text(ui: HeadlessUI, notes: Path) -> None:
    ui.call("preview.toggle")
    shown = ui.view.preview
    ui.view.preview = {"marker": True}
    ui.eval("ed.message('something else to draw')")
    ui.eval("ed.update_frames()")
    ui.idle()
    assert ui.view.preview == {"marker": True}  # not sent again
    # A frontend that asks for everything again is sent it again, at the place it was.
    ui.client.notify("preview.viewport", ui.view.id, 5, 8)
    ui.client.call("ui.resync")
    ui.idle()
    assert ui.view.preview == shown
    assert actions(ui)[-1] == ["reveal", 5, 0, "top"]


def test_each_tab_of_a_window_keeps_its_own_choice(ui: HeadlessUI, notes: Path) -> None:
    ui.call("preview.toggle")
    other = notes.with_name("other.md")
    other.write_text("# Other\n")
    ui.open(other)
    ui.idle()
    assert ui.view.preview is None
    ui.open(notes)
    ui.idle()
    assert ui.view.preview is not None and ui.view.preview["blocks"][0]["c"] == [
        ["t", "Title", 1, 2]
    ]


def test_going_back_shows_the_text_where_the_document_was(ui: HeadlessUI, long: Path) -> None:
    # By key, with the cursor (on line 1) not among the lines that the
    # document showed: the first of those lines is at the top, with the cursor.
    ui.call("preview.toggle")
    ui.client.notify("preview.viewport", ui.view.id, 41, 60)
    ui.call("preview.toggle")
    assert ui.view.preview is None
    assert (ui.view.top_line, ui.cursors()) == (41, [(41, 0)])
    # With the cursor among them, it stays where it is.
    ui.call("preview.toggle")
    ui.client.notify("preview.viewport", ui.view.id, 35, 50)
    ui.call("preview.toggle")
    assert ui.cursors() == [(41, 0)]
    # By a double click, the place clicked is shown where it was.  The reveal
    # of the cursor that follows every command does not move it to the nearest edge.
    ui.call("preview.toggle")
    placed = "(ed.window.hide_preview(ed.buffer.position(91, 3)), ed.window._reveal)[1]"
    assert value(ui, placed) == (91, 3, "same")
    ui.call("preview.toggle")
    ui.mouse(151, 3, area="preview", clicks=2)
    assert (ui.view.top_line, ui.cursors()) == (151, [(151, 3)])


def test_going_to_the_document_by_key_shows_what_the_text_showed(
    ui: HeadlessUI, long: Path
) -> None:
    # The cursor is on the first line.  The window has been scrolled away from it.
    ui.client.notify("view.viewport", ui.view.id, 41, 54, 14)
    ui.call("preview.toggle")
    assert actions(ui) == [["reveal", 41, 0, "top"]]


def test_a_picture_on_this_machine_is_a_resource_and_one_elsewhere_is_not(
    ui: HeadlessUI, tmp_path: Path
) -> None:
    (tmp_path / "dot one.png").write_bytes(PNG)
    (tmp_path / "secret.txt").write_text("not a picture")
    path = tmp_path / "pictures.md"
    path.write_text(
        "![here](dot%20one.png) ![there](https://example.com/a.png)\n"
        "![text](secret.txt) ![missing](nothing.png)\n"
    )
    ui.open(path)
    ui.call("preview.toggle")
    assert ui.view.preview is not None
    here, _, there, _, text, _, missing = ui.view.preview["blocks"][0]["c"]
    assert here[:4] == ["img", "dot%20one.png", "here", ""]
    resource = here[6]
    assert ui.model.resources[resource] == (
        "image",
        {"path": str((tmp_path / "dot one.png").resolve()), "mime": "image/png"},
    )
    assert there[6:] == [None, ""] and text[6:] == [None, ""] and missing[6:] == [None, ""]


def test_only_a_mode_that_has_a_document_is_shown_as_one(ui: HeadlessUI, tmp_path: Path) -> None:
    path = tmp_path / "plain.txt"
    path.write_text("some words\n")
    ui.open(path)
    ui.call("preview.toggle")
    assert ui.view.preview is None and "has no preview" in ui.message
    # And a double click there selects the word, as it always did.
    ui.mouse(1, 2)
    ui.mouse(1, 2, clicks=2)
    assert ui.view.selections == [[1, 0, 1, 4]]


def test_a_frontend_that_does_not_draw_one_is_not_sent_one(tmp_path: Path) -> None:
    path = tmp_path / "notes.md"
    path.write_text(TEXT)
    with running_engine() as engine, HeadlessUI(engine, rows=14, cols=80) as ui:
        ui.open(path)
        ui.call("preview.toggle")
        assert ui.view.preview is None and "cannot draw a preview" in ui.message
        ui.mouse(3, 7)
        ui.mouse(3, 7, clicks=2)
        assert ui.view.preview is None
        assert ui.view.selections == [[3, 6, 3, 11]]  # the word
        ui.type("x")
        assert value(ui, "ed.buffer.text") != TEXT


def test_the_modeline_says_which_of_the_two_is_shown(tmp_path: Path) -> None:
    path = tmp_path / "notes.md"
    path.write_text(TEXT)
    drawing = {"capabilities": ["panels", "preview"]}  # no status bar: each window has a modeline
    with running_engine() as engine, HeadlessUI(engine, rows=14, cols=80, attach=drawing) as ui:
        ui.open(path)
        ui.idle()
        assert "(markdown)" in ui.modeline
        ui.call("preview.toggle")
        assert "(markdown preview)" in ui.modeline
        # With a status bar, the modeline is there when asked for, and says the same.
        assert value(ui, "ed.window._modeline_items()[-1][1]") == "Markdown Preview"


def test_undo_in_a_window_that_shows_the_document_loses_nothing(
    ui: HeadlessUI, notes: Path
) -> None:
    ui.type("ab")
    assert value(ui, "ed.buffer.text") == "ab" + TEXT
    ui.call("preview.toggle")
    ui.call("undo")
    assert "not for editing" in ui.message and value(ui, "ed.buffer.text") == "ab" + TEXT
    # The step that was refused is still there to be undone, in the text.
    ui.call("preview.toggle")
    ui.call("undo")
    assert value(ui, "ed.buffer.text") == TEXT
    # And one that was undone is still there to be done again.
    ui.call("preview.toggle")
    ui.call("redo")
    assert value(ui, "ed.buffer.text") == TEXT
    ui.call("preview.toggle")
    ui.call("redo")
    assert value(ui, "ed.buffer.text") == "ab" + TEXT


def test_a_file_saved_elsewhere_has_the_pictures_that_are_beside_it_there(
    ui: HeadlessUI, tmp_path: Path
) -> None:
    (tmp_path / "one").mkdir()
    (tmp_path / "two").mkdir()
    (tmp_path / "one" / "dot.png").write_bytes(PNG)
    (tmp_path / "two" / "dot.png").write_bytes(PNG + b"\0")
    path = tmp_path / "one" / "notes.md"
    path.write_text("![dot](dot.png)\n")
    ui.open(path)
    ui.call("preview.toggle")
    assert ui.view.preview is not None
    first = ui.view.preview["blocks"][0]["c"][0][6]
    assert ui.model.resources[first][1]["path"] == str((tmp_path / "one" / "dot.png").resolve())
    # The same text, in a file that is somewhere else.
    ui.call("preview.toggle")
    ui.eval(f"ed.buffer.file = __import__('pathlib').Path({str(tmp_path / 'two' / 'notes.md')!r})")
    ui.call("preview.toggle")
    assert ui.view.preview is not None
    second = ui.view.preview["blocks"][0]["c"][0][6]
    assert ui.model.resources[second][1]["path"] == str((tmp_path / "two" / "dot.png").resolve())

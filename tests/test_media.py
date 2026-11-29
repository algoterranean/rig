"""Files that are looked at, not edited (doc/MEDIA.md): the engine's part."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from rig import media
from rig.testing import running_engine
from rig.testing.client import RemoteError
from rig.testing.headless import HeadlessUI

WORKBENCH = {"capabilities": ["panels", "workbench"]}
PNG = bytes.fromhex(
    "89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c489"
    "0000000d49444154789c6360f8cf00000301010018dd8db00000000049454e44ae426082"
)


def value(ui: HeadlessUI, expr: str) -> Any:
    return eval(ui.client.eval(expr))  # noqa: S307 - a repr from our own engine


@pytest.fixture
def ui() -> Iterator[HeadlessUI]:
    with running_engine() as path, HeadlessUI(path, rows=14, cols=80, attach=WORKBENCH) as session:
        yield session


def test_which_files_are_looked_at() -> None:
    kinds = {name: (media.kind_of(name) or ("text", ""))[0] for name in (
        "a.png", "A.JPG", "b.jpeg", "c.gif", "d.webp", "e.svg", "f.avif", "g.ico", "h.bmp",
        "doc.pdf", "s.mp3", "s.wav", "s.flac", "s.ogg", "s.m4a", "v.mp4", "v.webm", "v.mov", "v.mkv",
        "notes.txt", "code.py", "Makefile", "archive.tiff", ".png", "x.pdf.txt",
    )}  # fmt: skip
    assert {name for name, kind in kinds.items() if kind == "image"} == {
        "a.png", "A.JPG", "b.jpeg", "c.gif", "d.webp", "e.svg", "f.avif", "g.ico", "h.bmp",
    }  # fmt: skip
    assert kinds["doc.pdf"] == "pdf"
    assert {name for name, kind in kinds.items() if kind == "audio"} == {
        "s.mp3",
        "s.wav",
        "s.flac",
        "s.ogg",
        "s.m4a",
    }
    assert {name for name, kind in kinds.items() if kind == "video"} == {
        "v.mp4",
        "v.webm",
        "v.mov",
        "v.mkv",
    }
    assert {name for name, kind in kinds.items() if kind == "text"} == {
        "notes.txt", "code.py", "Makefile", "archive.tiff", ".png", "x.pdf.txt",
    }  # fmt: skip
    assert media.kind_of("e.svg") == ("image", "image/svg+xml")
    assert [media.readable_size(n) for n in (0, 512, 1536, 5 * 1024**2, None)] == [
        "0 bytes", "512 bytes", "1.5 KiB", "5.0 MiB", "size unknown",
    ]  # fmt: skip


def test_a_file_that_is_looked_at_is_not_read(ui: HeadlessUI, tmp_path: Path) -> None:
    film = tmp_path / "film.mp4"
    with film.open("wb") as out:  # two gigabytes that are not there: it would not do to read them
        out.truncate(2 * 1024**3)
    ui.open(film)
    ui.idle()
    assert value(ui, "(ed.buffer.name, ed.buffer.media.kind, ed.buffer.media.mime)") == (
        "film.mp4",
        "video",
        "video/mp4",
    )
    assert value(ui, "(len(ed.buffer) < 400, ed.buffer.read_only, ed.buffer.modified, ed.buffer.mode.name)") == (
        True, True, False, "video",
    )  # fmt: skip
    # What a frontend that draws nothing shows: what the file is, and nothing from inside it.
    assert ui.lines_of(ui.view)[:2] == ["film.mp4", "Video (video/mp4), 2.0 GiB"]
    assert ui.model.status[1][-3]["text"] == "Video"  # the mode, in the status bar


def test_the_frame_is_told_what_to_draw_and_where_it_is(ui: HeadlessUI, tmp_path: Path) -> None:
    picture = tmp_path / "dot.png"
    picture.write_bytes(PNG)
    ui.open(picture)
    ui.idle()
    shown = ui.view.info["media"]
    assert shown == {
        "kind": "image", "resource": shown["resource"], "mime": "image/png", "name": "dot.png",
        "size": len(PNG), "version": shown["version"],
    }  # fmt: skip
    assert ui.model.resources[shown["resource"]] == (
        "image",
        {"path": str(picture.resolve()), "mime": "image/png"},
    )
    # Written again, it is another version, for the frontend to fetch again.
    picture.write_bytes(PNG + b"\0")
    ui.eval("ed.update_frames()")
    ui.idle()
    again = ui.view.info["media"]
    assert again["version"] != shown["version"] and again["size"] == len(PNG) + 1
    assert again["resource"] == shown["resource"]
    # A text file has none of this.
    (tmp_path / "notes.txt").write_text("hello\n")
    ui.open(tmp_path / "notes.txt")
    ui.idle()
    assert "media" not in ui.view.info and value(ui, "ed.buffer.media") is None


def test_it_cannot_be_changed_or_saved(ui: HeadlessUI, tmp_path: Path) -> None:
    picture = tmp_path / "dot.png"
    picture.write_bytes(PNG)
    ui.open(picture)
    ui.type("x")
    ui.idle()
    assert "read-only" in ui.message
    ui.call("files.save")
    ui.idle()
    assert "shown, not edited" in ui.message
    with pytest.raises(RemoteError, match="shown, not edited"):
        ui.client.eval("ed.buffer.save()")
    assert picture.read_bytes() == PNG  # the note about the file was not written over the file


def test_each_kind_has_its_mode_and_its_keys(ui: HeadlessUI, tmp_path: Path) -> None:
    for name in ("a.png", "b.pdf", "c.mp3", "d.webm"):
        (tmp_path / name).write_bytes(b"\0")
    modes = {}
    for name in ("a.png", "b.pdf", "c.mp3", "d.webm"):
        ui.open(tmp_path / name)
        modes[name] = value(ui, "ed.buffer.mode.name")
    assert modes == {"a.png": "image", "b.pdf": "pdf", "c.mp3": "audio", "d.webm": "video"}
    # An image's size, by key: the frontend is told what to do to its viewer.
    ui.open(tmp_path / "a.png")
    ui.idle()
    ui.model.media_actions.clear()
    ui.keys("+", "-", "0", "1")
    ui.idle()
    view = ui.view.id
    assert ui.model.media_actions == [
        (view, "zoom_in"),
        (view, "zoom_out"),
        (view, "zoom_fit"),
        (view, "zoom_actual"),
    ]
    ui.open(tmp_path / "d.webm")
    ui.idle()
    ui.model.media_actions.clear()
    ui.keys("<space>")
    ui.idle()
    assert ui.model.media_actions == [(ui.view.id, "play_pause")]
    # A key of one kind is not another's.
    ui.keys("+")
    ui.idle()
    assert ui.model.media_actions == [(ui.view.id, "play_pause")] and "read-only" in ui.message
    ui.call("media.zoom_in")
    ui.idle()
    assert "not an image" in ui.message


def test_an_svg_is_an_image_and_text_when_asked(ui: HeadlessUI, tmp_path: Path) -> None:
    drawing = tmp_path / "shape.svg"
    drawing.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg"><rect width="4" height="4"/></svg>\n'
    )
    ui.open(drawing)
    ui.idle()
    assert value(ui, "(ed.buffer.mode.name, ed.buffer.media.mime)") == ("image", "image/svg+xml")
    ui.keys("C-c", "C-c")  # `media.as_text`
    ui.idle()
    assert value(ui, "(ed.buffer.mode.name, ed.buffer.media, ed.buffer.read_only, ed.buffer.name)") == (
        "xml", None, False, "shape.svg",
    )  # fmt: skip
    assert ui.lines_of(ui.view)[0].startswith("<svg") and "media" not in ui.view.info
    ui.type("<!-- mine -->")
    ui.call("media.view")
    ui.idle()
    assert "Save the buffer first" in ui.message and value(ui, "ed.buffer.media") is None
    ui.call("files.save")
    ui.call("media.view")
    ui.idle()
    assert value(ui, "ed.buffer.media.kind") == "image" and ui.view.info["media"]["kind"] == "image"
    assert drawing.read_text().startswith("<!-- mine --><svg")
    ui.open(tmp_path / "plain.txt")
    ui.call("media.view")
    ui.idle()
    assert "not a file that can be shown" in ui.message


def test_what_is_not_there_or_not_a_file_is_opened_as_ever(ui: HeadlessUI, tmp_path: Path) -> None:
    ui.open(tmp_path / "new.png")  # a file to be: there is nothing to look at yet
    assert value(ui, "(ed.buffer.media, ed.buffer.read_only)") == (None, False)


def test_a_session_brings_one_back(tmp_path: Path) -> None:
    picture = tmp_path / "proj" / "dot.png"
    picture.parent.mkdir()
    picture.write_bytes(PNG)
    env = {"RIG_DATA_DIR": str(tmp_path / "data"), "RIG_META_DIR": str(tmp_path / "meta")}
    with (
        running_engine(env=env) as path,
        HeadlessUI(path, rows=14, cols=80, attach=WORKBENCH) as first,
    ):
        first.call("project.add", str(picture.parent))
        first.open(picture)
        first.idle()
    with (
        running_engine(env=env) as path,
        HeadlessUI(path, rows=14, cols=80, attach=WORKBENCH) as second,
    ):
        second.idle()
        assert value(second, "[(b.name, b.media.kind) for b in ed.buffers if b.media]") == [
            ("dot.png", "image")
        ]


def test_a_renamed_file_is_shown_under_its_new_name(ui: HeadlessUI, tmp_path: Path) -> None:
    picture = tmp_path / "dot.png"
    picture.write_bytes(PNG)
    ui.open(picture)
    ui.idle()
    before = ui.view.info["media"]
    moved = tmp_path / "spot.png"
    picture.rename(moved)
    ui.eval(f"ed.buffer.file = __import__('pathlib').Path({str(moved)!r}); ed.update_frames()")
    ui.idle()
    after = ui.view.info["media"]
    assert (
        after["name"] == "spot.png"
        and after["size"] == len(PNG)
        and after["resource"] != before["resource"]
    )
    assert ui.model.resources[after["resource"]][1]["path"] == str(moved.resolve())
    assert value(ui, "str(ed.buffer.media.path)") == str(moved)


def test_a_refused_save_as_leaves_it_visiting_what_it_visits(
    ui: HeadlessUI, tmp_path: Path
) -> None:
    picture = tmp_path / "dot.png"
    picture.write_bytes(PNG)
    ui.open(picture)
    with pytest.raises(RemoteError, match="shown, not edited"):
        ui.client.eval(f"ed.buffer.save({str(tmp_path / 'other.txt')!r})")
    assert value(ui, "str(ed.buffer.file)") == str(picture.resolve())
    assert not (tmp_path / "other.txt").exists()

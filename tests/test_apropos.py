"""Search everything (doc/SEARCH.md): matching, order and use, with no
engine; then the prompt itself against a running one."""

from __future__ import annotations

import json
import subprocess
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest

from rig import apropos
from rig.apropos import HALF_LIFE, Item, Usage
from rig.testing import running_engine
from rig.testing.headless import HeadlessUI

WORKBENCH = {"capabilities": ["panels", "workbench"]}

# -- matching and order: no engine ------------------------------------------------------------


def item(kind: str, text: str, note: str = "") -> Item:
    return Item(kind, text, text, note)


def test_how_well_a_text_matches() -> None:
    save = item("command", "files.save_as", "Save the buffer under another name")
    assert apropos.quality(item("command", "files.save"), "files.save") == 0  # it is the query
    assert apropos.quality(save, "FILES.sa") == 1  # it starts with it, whatever the case
    assert apropos.quality(save, "save as") == 2  # each word starts a part of it
    assert apropos.quality(save, "ave") == 3  # each word is somewhere in it
    assert apropos.quality(save, "save another") == 4  # with the note's help
    assert apropos.quality(save, "save nothing") is None
    assert apropos.quality(item("file", "src/app/main.py"), "main") == 2  # after a slash
    assert apropos.quality(save, "") == 3  # nothing typed: everything, none better


def test_a_first_character_narrows_the_search_to_a_kind() -> None:
    assert apropos.split("> save") == (("mode", "command"), "save")
    assert apropos.split("@neo") == (("project",), "neo")
    assert apropos.split("/main.py") == (("file",), "main.py")
    assert apropos.split("#scratch") == (("buffer",), "scratch")
    assert apropos.split("=wrap") == (("setting", "local"), "wrap")
    assert apropos.split("?save") == (("help",), "save")
    assert apropos.split("^C-x") == (("key",), "C-x")
    general = apropos.split("save")
    assert general == (apropos.GENERAL, "save") and "help" not in general[0]
    assert "key" not in general[0]


@pytest.mark.parametrize("query", ["C-x", "C-x C-s", "M-", "s-p", "<f5>", "go C-c"])
def test_a_query_written_as_a_key_searches_the_keys_too(query: str) -> None:
    assert "key" in apropos.split(query)[0]


@pytest.mark.parametrize("query", ["save", "c", "x-ray", "a-b", "Control"])
def test_a_query_that_is_not_a_key_does_not(query: str) -> None:
    assert "key" not in apropos.split(query)[0]


def test_the_order_is_exact_then_used_then_how_well_then_kind() -> None:
    items = [
        item("command", "tabs.next"),
        item("file", "next.txt"),
        item("buffer", "next"),
        item("command", "project.next"),
        item("setting", "unrelated"),
    ]
    none: Callable[[Item], float] = lambda _: 0.0  # noqa: E731
    # Nothing used: the exact one, then those that start with it, then by kind and length.
    assert [i.text for i in apropos.order(items, "next", none)] == [
        "next", "next.txt", "tabs.next", "project.next",
    ]  # fmt: skip
    # One that has been used comes before a better match that has not, and
    # after the exact one.
    used = {"command\tproject.next": 2.0, "command\ttabs.next": 0.5}
    ordered = apropos.order(items, "next", lambda i: used.get(i.identity, 0.0))
    assert [i.text for i in ordered] == ["next", "project.next", "tabs.next", "next.txt"]


def test_two_things_that_read_alike_are_told_apart_by_their_kind() -> None:
    assert item("buffer", "notes").identity != item("file", "notes").identity
    assert Item("file", "/a/notes", "notes") != Item("file", "/b/notes", "notes")


def test_a_thing_that_several_kinds_list_is_listed_once_as_the_nearest() -> None:
    def thing(kind: str, same: str) -> Item:
        return Item(kind, f"{kind} x", "x", same=same)

    every = [
        thing("setting", "option\tx"), thing("mode", "option\tx"), thing("local", "option\tx"),
        thing("command", "command\tx"), thing("mode", "command\tx"),
        thing("file", "file\t/x"), thing("buffer", "file\t/x"),
        thing("help", ""), thing("help", ""),
    ]  # fmt: skip
    assert [(i.kind, i.same) for i in apropos.once(every)] == [
        ("local", "option\tx"), ("mode", "command\tx"), ("buffer", "file\t/x"),
        ("help", ""), ("help", ""),
    ]  # fmt: skip
    # What the lines that went said of the thing is still searched, though not shown.
    lines = [
        Item(
            "setting", "auto_pair", "auto_pair", "True  Insert the partner of a bracket", same="o"
        ),
        Item("local", "option auto_pair", "auto_pair", "False  from the buffer", same="o"),
    ]
    (kept,) = apropos.once(lines)
    assert kept.kind == "local" and kept.note == "False  from the buffer"
    assert apropos.quality(kept, "partner") == 4 and apropos.quality(lines[1], "partner") is None
    # Among the kinds that were asked for only: with no nearer kind there, the setting stays.
    assert [i.kind for i in apropos.once(every[:1])] == ["setting"]
    assert [i.kind for i in apropos.once(every[:2])] == ["mode"]
    # And use is counted against the thing, whichever kind listed it.
    assert thing("file", "file\t/x").identity == thing("buffer", "file\t/x").identity


def test_a_kind_that_an_extension_adds_is_searched_and_goes_with_the_extension(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from rig.ownership import ownership

    monkeypatch.setattr(apropos, "sources", {k: list(v) for k, v in apropos.sources.items()})

    def recipes(editor: Any, frame: Any) -> list[Item]:
        return [Item("recipe", "soup", "soup")]

    recipes.__module__ = "an_extension"
    assert "recipe" not in apropos.split("soup")[0]
    apropos.source("recipe")(recipes)
    assert "recipe" in apropos.split("soup")[0] and "recipe" in apropos.split("C-x")[0]
    assert "recipe" not in apropos.split(">soup")[0]  # a narrowed search is of its kinds only
    # Registered twice (its module evaluated again), it is there once.
    apropos.source("recipe")(recipes)
    assert len(apropos.sources["recipe"]) == 1
    # Disabling the extension takes its source away.
    assert ("apropos source", ("recipe", "an_extension", recipes.__qualname__)) in ownership.owned(
        "an_extension"
    )
    ownership.release("an_extension")
    assert "recipe" not in apropos.sources and "recipe" not in apropos.split("soup")[0]


# -- use: no engine ----------------------------------------------------------------------------


class Clock:
    def __init__(self) -> None:
        self.now = 1_000_000.0

    def __call__(self) -> float:
        return self.now


def test_a_use_counts_and_fades(tmp_path: Path) -> None:
    clock = Clock()
    usage = Usage(tmp_path / "apropos.json", clock)
    often, lately = item("command", "often"), item("command", "lately")
    assert usage.score(often) == 0
    for _ in range(3):
        assert usage.used(often)
    assert usage.score(often) == 3
    clock.now += HALF_LIFE
    assert usage.score(often) == 1.5  # half, a half-life on
    usage.used(lately)
    assert usage.score(lately) < usage.score(often)  # three uses then outdo one now
    clock.now += 2 * HALF_LIFE
    usage.used(lately)
    assert usage.score(lately) > usage.score(often)  # and in time they do not


def test_what_was_used_is_kept_for_the_next_time(tmp_path: Path) -> None:
    file = tmp_path / "data" / "apropos.json"
    clock = Clock()
    first = Usage(file, clock)
    first.used(item("file", "/work/app.py"))
    first.used(item("file", "/work/app.py"))
    again = Usage(file, clock)
    assert again.score(item("file", "/work/app.py")) == 2
    assert again.score(item("buffer", "/work/app.py")) == 0  # another kind is another thing
    assert json.loads(file.read_text())["version"] == 1 and not list(file.parent.glob("*.partial"))
    assert again.forget() and Usage(file, clock).entries == {}


@pytest.mark.parametrize(
    "text", ["", "not json", "[1, 2]", '{"items": 7}', '{"items": {"a": "b", "c": [1]}}']
)
def test_a_file_that_is_not_ours_is_passed_over(tmp_path: Path, text: str) -> None:
    file = tmp_path / "apropos.json"
    file.write_text(text)
    usage = Usage(file)
    assert usage.entries == {}
    assert usage.used(item("command", "x")) and Usage(file).score(item("command", "x")) > 0.99


def test_only_so_many_are_remembered_and_the_least_used_go(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(apropos, "MAX_REMEMBERED", 3)
    clock = Clock()
    usage = Usage(tmp_path / "apropos.json", clock)
    for name in ("a", "b", "b", "c", "c", "d"):
        clock.now += 1
        usage.used(item("command", name))
    assert sorted(i.split("\t")[1] for i in usage.entries) == ["b", "c", "d"]


def test_a_file_that_cannot_be_written_is_said_and_not_fatal(tmp_path: Path) -> None:
    blocked = tmp_path / "a-file"
    blocked.write_text("in the way")
    usage = Usage(blocked / "apropos.json")
    assert usage.used(item("command", "x")) is False
    assert usage.score(item("command", "x")) == 1  # still counted, for this run


def test_walking_a_directory_leaves_out_what_nobody_means(tmp_path: Path) -> None:
    for name in (
        "a.txt",
        "src/b.py",
        ".git/config",
        "node_modules/x/y.js",
        "src/__pycache__/b.pyc",
        ".hidden",
    ):
        file = tmp_path / name
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text("")
    assert apropos._walk(tmp_path) == [".hidden", "a.txt", "src/b.py"]  # pyright: ignore[reportPrivateUsage]


# -- the prompt, against an engine -------------------------------------------------------------


def value(ui: HeadlessUI, expr: str) -> Any:
    return eval(ui.client.eval(expr))  # noqa: S307 - a repr from our own engine


def wait_for(condition: Callable[[], bool], what: str = "it", timeout: float = 10.0) -> None:
    deadline = time.monotonic() + timeout
    while not condition():
        if time.monotonic() > deadline:
            raise AssertionError(f"{what} did not happen")
        time.sleep(0.02)


@pytest.fixture
def project(tmp_path: Path) -> Path:
    root = (tmp_path / "alpha").resolve()
    for name, text in (("main.py", "print('main')\n"), ("src/helper.py", "x = 1\n"),
                       ("notes.txt", "notes\n"), ("build/out.log", "log\n")):  # fmt: skip
        file = root / name
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(text)
    return root


@pytest.fixture
def ui(tmp_path: Path) -> Iterator[HeadlessUI]:
    env = {"RIG_DATA_DIR": str(tmp_path / "data")}
    with (
        running_engine(env=env) as path,
        HeadlessUI(path, rows=14, cols=90, attach=WORKBENCH) as session,
    ):
        session.eval(f"_f = ed.frames[{session.frame_id}]")
        yield session


def found(ui: HeadlessUI, query: str) -> list[tuple[str, str]]:
    """Open the search, type QUERY, and say what is listed: (text, kind)."""
    ui.client.notify("engine.call", "apropos.search", [])
    wait_for(lambda: (ui.idle(), ui.prompt_label() == "Search: ")[1], "the search opening")
    ui.type(query)
    # The candidates are found by a task of the prompt's own, which may ask
    # git: wait until it has answered, and the frontend has been told.
    done = (
        "all(m._completion is None or m._completion.done() "
        "for f in ed.frames.values() for m in f.minibuffers.values())"
    )
    wait_for(lambda: (ui.idle(), value(ui, done))[1], "the candidates")
    ui.idle()
    popup = ui.model.popup
    return [(text, note.split("  ", 1)[0]) for text, note in (popup["items"] if popup else [])]


def found_here(ui: HeadlessUI, query: str) -> list[tuple[str, str]]:
    """Type QUERY in the search that is open, and say what is listed."""
    ui.type(query)
    done = (
        "all(m._completion is None or m._completion.done() "
        "for f in ed.frames.values() for m in f.minibuffers.values())"
    )
    wait_for(lambda: (ui.idle(), value(ui, done))[1], "the candidates")
    ui.idle()
    popup = ui.model.popup
    return [(text, note.split("  ", 1)[0]) for text, note in (popup["items"] if popup else [])]


def choose(ui: HeadlessUI, query: str, text: str) -> None:
    """Search for QUERY, move to the line that reads TEXT, and choose it."""
    listed = [t for t, _ in found(ui, query)]
    assert text in listed, listed
    for _ in range(listed.index(text)):
        ui.keys("<down>")
    ui.keys("<return>")


def test_a_search_finds_things_of_every_kind_and_says_what_each_is(
    ui: HeadlessUI, project: Path
) -> None:
    ui.call("project.add", str(project))
    listed = found(ui, "main")
    assert ("main.py", "file") in listed
    ui.keys("C-g")
    listed = found(ui, "save")
    assert ("files.save", "command") in listed and ("files.save_as", "command") in listed
    ui.keys("C-g")
    assert ("alpha", "project") in found(ui, "alph")
    ui.keys("C-g")
    assert ("*scratch*", "buffer") in found(ui, "scratch")
    ui.keys("C-g")
    assert ("wrap", "setting") in found(ui, "wrap")
    ui.keys("C-g")
    # Help and keys are not among them unless they are asked for.
    kinds = {kind for _, kind in found(ui, "save")}
    assert kinds <= {"command", "mode", "setting", "file", "buffer", "project", "local"}
    ui.keys("C-g")


def test_choosing_a_file_visits_it_and_a_visited_file_is_listed_as_its_buffer(
    ui: HeadlessUI, project: Path
) -> None:
    ui.call("project.add", str(project))
    choose(ui, "helper", "src/helper.py")
    assert value(ui, "str(ed.buffer.file)") == str(project / "src" / "helper.py")
    listed = found(ui, "helper")
    assert ("helper.py", "buffer") in listed and ("src/helper.py", "file") not in listed
    ui.keys("C-g")


def test_the_files_are_those_git_lists_where_there_is_a_repository(
    ui: HeadlessUI, project: Path
) -> None:
    (project / ".gitignore").write_text("build/\n")
    subprocess.run(["git", "init", "-q"], cwd=project, check=True)
    ui.call("project.add", str(project))
    listed = [text for text, kind in found(ui, "/") if kind == "file"]
    ui.keys("C-g")
    assert sorted(listed) == [".gitignore", "main.py", "notes.txt", "src/helper.py"]


def test_with_no_repository_the_files_are_those_under_the_root(
    ui: HeadlessUI, project: Path
) -> None:
    ui.call("project.add", str(project))
    listed = [text for text, _ in found(ui, "/log")]
    ui.keys("C-g")
    assert listed == ["build/out.log"]


def test_choosing_a_command_runs_it_and_a_project_shows_it(ui: HeadlessUI, project: Path) -> None:
    ui.call("project.add", str(project))
    ui.eval("_f.switch(ed.workspaces.none)")
    choose(ui, "@alpha", "alpha")
    assert value(ui, "_f.workspace.name") == "alpha"
    choose(ui, ">view.toggle_details", "view.toggle_details_sidebar")
    assert value(ui, "_f.regions['details']['shown']") in (True, False)
    before = value(ui, "_f.regions['details']['shown']")
    choose(ui, ">view.toggle_details", "view.toggle_details_sidebar")
    assert value(ui, "_f.regions['details']['shown']") is (not before)


def test_what_was_chosen_comes_first_the_next_time(ui: HeadlessUI, project: Path) -> None:
    ui.call("project.add", str(project))
    first = [text for text, _ in found(ui, "/")]
    ui.keys("C-g")
    assert first[0] != "notes.txt"
    choose(ui, "/notes", "notes.txt")
    ui.eval("ed.buffers.kill(ed.buffers.get('notes.txt'))")  # a file again, not a buffer
    again = [text for text, _ in found(ui, "/")]
    ui.keys("C-g")
    assert again[0] == "notes.txt"
    # With nothing typed, what was used is there before anything is asked for.
    assert "notes.txt" in [text for text, _ in found(ui, "")]
    ui.keys("C-g")
    # And it is kept in the data directory.
    kept = value(ui, "sorted(__import__('rig.apropos').apropos.usage_of(ed).entries)")
    assert f"file\t{project / 'notes.txt'}" in kept
    ui.call("apropos.forget")
    assert value(ui, "__import__('rig.apropos').apropos.usage_of(ed).entries") == {}


def test_help_is_asked_for_with_a_question_mark(ui: HeadlessUI) -> None:
    listed = found(ui, "?files.save")
    assert listed[0] == ("files.save", "help")
    ui.keys("<return>")
    assert value(ui, "ed.buffer.name") == "*help*"
    assert value(ui, "ed.buffer.text").startswith("files.save\n")


def test_a_key_is_found_by_being_typed_as_one_and_runs_its_command(ui: HeadlessUI) -> None:
    listed = found(ui, "C-x 2")
    assert ("C-x 2", "key") in listed
    ui.keys("C-g")
    before = value(ui, "len(_f.views)")
    choose(ui, "^C-x 2", "C-x 2")
    assert value(ui, "len(_f.views)") == before + 1  # the window was split


def test_a_setting_opens_the_settings_view_with_it_found(ui: HeadlessUI) -> None:
    choose(ui, "=wrap", "wrap")
    ui.idle()
    assert ui.model.settings is not None and ui.model.settings["find"] == ["wrap", 1]
    # Asked for again, the count tells it apart from the first time.
    choose(ui, "=tab_width", "tab_width")
    ui.idle()
    assert ui.model.settings is not None and ui.model.settings["find"] == ["tab_width", 2]
    ui.call("settings.close")
    ui.call("settings.open")
    assert ui.model.settings is not None and "find" not in ui.model.settings


def test_what_is_a_buffers_own_is_found_and_shown(ui: HeadlessUI) -> None:
    ui.eval("ed.buffer.locals['marker'] = 42\ned.buffer.locals['_private'] = 1")
    ui.eval("ed.buffer.options.tab_width = 3")
    listed = found(ui, "=")
    assert ("marker", "local") in listed and ("_private", "local") not in listed
    # An option with a value of the buffer's own is listed as that, and once.
    assert ("tab_width", "local") in listed and ("tab_width", "setting") not in listed
    ui.keys("C-g")
    choose(ui, "=marker", "marker")
    text = ui.client.eval("ed.buffer.text")
    assert value(ui, "ed.buffer.name") == "*help*" and "Value: 42" in text


def test_nothing_found_says_so_and_cancelling_does_nothing(ui: HeadlessUI) -> None:
    assert found(ui, "zzzqqq-no-such-thing") == []
    ui.keys("<return>")
    assert ui.message == "Nothing matches zzzqqq-no-such-thing"
    found(ui, "files.save")
    ui.keys("C-g")
    assert not ui.prompt_label() and value(ui, "ed.buffer.name") == "*scratch*"


def test_a_frontend_with_no_settings_view_is_shown_the_options_help(tmp_path: Path) -> None:
    env = {"RIG_DATA_DIR": str(tmp_path / "data")}
    with running_engine(env=env) as path, HeadlessUI(path, rows=14, cols=90) as plain:
        choose(plain, "=wrap", "wrap")
        assert value(plain, "ed.buffer.name") == "*help*"
        assert value(plain, "ed.buffer.text").startswith("wrap\n")


def test_what_belongs_to_the_buffers_mode_is_listed_as_the_modes(
    ui: HeadlessUI, project: Path
) -> None:
    (project / "dot.png").write_bytes(b"\x89PNG\r\n\x1a\n")
    ui.call("project.add", str(project))
    # In a text buffer, a command for looking at pictures is a command like any other.
    assert ("media.zoom_in", "command") in found(ui, ">media.zoom")
    ui.keys("C-g")
    ui.eval(f"ed.show(ed.buffers.visit({str(project / 'dot.png')!r}), focus=True)")
    # In a picture's buffer it is the mode's own, listed once, with the mode's name.
    listed = found(ui, ">media.zoom")
    assert ("media.zoom_in", "mode") in listed and ("media.zoom_in", "command") not in listed
    popup = ui.model.popup
    assert popup is not None
    assert next(note for text, note in popup["items"] if text == "media.zoom_in").startswith(
        "mode  image mode  "
    )
    ui.keys("C-g")


def test_a_narrowed_search_hides_nothing_that_a_kind_not_asked_for_would_list(
    ui: HeadlessUI, project: Path
) -> None:
    ui.call("project.add", str(project))
    ui.eval(f"ed.show(ed.buffers.visit({str(project / 'main.py')!r}), focus=True)")
    mode_owned = value(
        ui,
        "sorted(__import__('rig.apropos').apropos._mode_things(ed, ed.buffer)[1])",
    )
    if not mode_owned:
        pytest.skip("no mode of a Python buffer defines an option")
    for name in mode_owned:
        # `=` asks for settings and locals, not the mode's.  The option is
        # there all the same, once: as the buffer's own if its value here is,
        # and as a setting if not.
        narrowed = [kind for text, kind in found(ui, f"={name}") if text == name]
        ui.keys("C-g")
        assert len(narrowed) == 1 and narrowed[0] in ("setting", "local"), (name, narrowed)
        # A general search asks for the mode's too: once again, as the nearest.
        general = [kind for text, kind in found(ui, name) if text == name]
        ui.keys("C-g")
        assert len(general) == 1 and general[0] in ("mode", "local"), (name, general)
        assert (narrowed[0] == "local") == (general[0] == "local")


def test_a_commands_key_is_one_that_runs_it_here(ui: HeadlessUI, project: Path) -> None:
    ui.call("project.add", str(project))
    ui.eval(f"ed.show(ed.buffers.visit({str(project / 'main.py')!r}), focus=True)")

    def note_of(command: str) -> str:
        found(ui, f">{command}")
        popup = ui.model.popup
        ui.keys("C-g")
        assert popup is not None
        return next(note for text, note in popup["items"] if text == command)

    # In a program's buffer Return runs `newline_and_indent`, whatever the
    # global keymap says it runs: `newline` is not said to be on Return.
    assert "RET" in note_of("newline_and_indent") or "<return>" in note_of("newline_and_indent")
    plain = note_of("newline")
    assert "RET" not in plain and "<return>" not in plain


def test_a_search_opened_from_a_search_is_about_the_same_buffer(ui: HeadlessUI) -> None:
    ui.eval("ed.buffer.locals['marker'] = 42")
    found(ui, "")
    ui.keys("s-p")  # a second search, from the first one's prompt
    ui.idle()
    assert ("marker", "local") in found_here(ui, "=marker")  # it is about the buffer still
    ui.keys("C-g")  # the inner one goes
    ui.idle()
    assert ui.prompt_label() == "Search: "
    assert ("marker", "local") in found_here(ui, "=marker")  # and so is the outer one
    ui.keys("C-g")


def test_a_variable_chosen_in_a_search_opened_from_a_search_is_the_buffers(
    ui: HeadlessUI,
) -> None:
    ui.eval("ed.buffer.locals['marker'] = 42")
    found(ui, "")
    ui.keys("s-p")
    ui.idle()
    assert ("marker", "local") in found_here(ui, "=marker")
    ui.keys("<return>")
    ui.idle()
    # It is looked for in the buffer the searches are about, not in the outer prompt's.
    assert "Value: 42" in value(ui, "ed.buffers.get('*help*').text")


def test_a_kind_nobody_knows_what_to_do_with_says_so(ui: HeadlessUI) -> None:
    ui.eval(
        "from rig import apropos as _a\n"
        "@_a.source('recipe')\n"
        "def _recipes(editor, frame):\n"
        "    return [_a.Item('recipe', 'soup', 'soup-of-the-day')]\n"
    )
    assert found(ui, "soup-of") == [("soup-of-the-day", "recipe")]
    ui.keys("<return>")
    assert ui.message == "Nothing is known to do with a recipe"


# -- the symbols of the buffer (ALG-38) ------------------------------------------------------------

SYMBOLS = """\
import os


class Shape:
    def area(self):
        return 0

    def draw(self):
        pass


def main():
    return Shape()
"""


def test_a_dollar_narrows_the_search_to_symbols_and_nothing_else_lists_them() -> None:
    assert apropos.split("$area") == (("symbol",), "area")
    assert "symbol" not in apropos.split("area")[0]


def test_things_that_match_equally_are_in_the_order_of_their_positions() -> None:
    items = [
        Item("symbol", "b\t2", "zeta", position=2),
        Item("symbol", "b\t0", "omega", position=0),
        Item("symbol", "b\t1", "alpha", position=1),
    ]
    assert [i.text for i in apropos.order(items, "", lambda _: 0.0)] == ["omega", "alpha", "zeta"]
    # What matches better still comes first.
    assert [i.text for i in apropos.order(items, "al", lambda _: 0.0)] == ["alpha"]


def test_the_symbols_of_the_buffer_are_listed_in_its_order_and_one_is_gone_to(
    ui: HeadlessUI, tmp_path: Path
) -> None:
    file = tmp_path / "shapes.py"
    file.write_text(SYMBOLS)
    ui.eval("ed.options.tree_sitter = 'never'")
    ui.open(file)
    ui.eval("_w = _f.window")
    ui.client.notify("engine.call", "symbol.search", [])
    wait_for(lambda: (ui.idle(), ui.prompt_label() == "Search: ")[1], "the search opening")
    listed = found_here(ui, "")
    assert listed == [
        ("Shape", "symbol"),
        ("area", "symbol"),
        ("draw", "symbol"),
        ("main", "symbol"),
    ]
    popup = ui.model.popup
    assert popup is not None
    assert [note for _, note in popup["items"]] == [
        "symbol  class, line 4",
        "symbol  method in Shape, line 5",
        "symbol  method in Shape, line 8",
        "symbol  function, line 12",
    ]
    assert found_here(ui, "dr") == [("draw", "symbol")]
    ui.keys("<return>")
    assert value(ui, "_w.buffer.line_offset(_w.cursor.pos)") == (8, 8)  # on the name
    ui.keys("M-,")  # and the place that was left is in the jump list
    assert value(ui, "_w.buffer.line_offset(_w.cursor.pos)") == (1, 0)
    # A symbol that was chosen is not counted as a use.
    assert (
        value(
            ui,
            "[k for k in __import__('rig.apropos').apropos.usage_of(ed).entries if 'symbol' in k]",
        )
        == []
    )


def test_a_symbol_inside_a_closed_fold_opens_the_fold_when_it_is_gone_to(
    ui: HeadlessUI, tmp_path: Path
) -> None:
    file = tmp_path / "shapes.py"
    file.write_text(SYMBOLS)
    ui.eval("ed.options.tree_sitter = 'never'")
    ui.open(file)
    ui.eval("_w = _f.window")
    ui.call("fold.close_all")
    closed_folds = (
        "[[f.first, f.last] for f in __import__('rig.folding').folding.of(_w.buffer).closed]"
    )
    assert value(ui, closed_folds) == [[4, 9], [5, 6], [8, 9], [12, 13]]
    ui.client.notify("engine.call", "apropos.search", ["$draw"])
    wait_for(lambda: (ui.idle(), ui.prompt_label() == "Search: ")[1], "the search opening")
    assert found_here(ui, "") == [("draw", "symbol")]
    ui.keys("<return>")
    assert value(ui, "_w.buffer.line_offset(_w.cursor.pos)") == (8, 8)
    # The class that hid the method is open.  The method is still folded: its
    # first line, where the cursor is, was never hidden by its own fold.
    assert value(ui, closed_folds) == [[5, 6], [8, 9], [12, 13]]

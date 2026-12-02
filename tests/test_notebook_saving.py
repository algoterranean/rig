"""A notebook that is changed and saved (ALG-44, doc/NOTEBOOKS.md section 4):
what is written, and everything that compares the buffer with its file."""

from __future__ import annotations

import difflib
import json
import os
import shutil
import signal
import subprocess
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest

from rig.testing import running_engine
from rig.testing.headless import HeadlessUI
from rig.text.buffer import stamp_of

DATA = Path(__file__).parent / "data" / "notebooks"
WORKBENCH = {"capabilities": ["panels", "workbench", "preview"]}
GIT_ENV = {
    "GIT_AUTHOR_NAME": "T", "GIT_AUTHOR_EMAIL": "t@example.org",
    "GIT_COMMITTER_NAME": "T", "GIT_COMMITTER_EMAIL": "t@example.org",
    "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_SYSTEM": os.devnull,
}  # fmt: skip


def value(ui: HeadlessUI, expr: str) -> Any:
    return eval(ui.client.eval(expr))


def wait_for(predicate: Callable[[], bool], what: str = "it", timeout: float = 10.0) -> None:
    deadline = time.monotonic() + timeout
    while not predicate():
        if time.monotonic() > deadline:
            raise TimeoutError(f"waited {timeout} s for {what}")
        time.sleep(0.01)


def write(file: Path, data: bytes) -> None:
    """Write FILE as another program would, at a time that is not the one it had."""
    before = stamp_of(file)
    file.write_bytes(data)
    if before is not None and stamp_of(file) == before:
        os.utime(file, ns=(before[0] + 1_000_000, before[0] + 1_000_000))


def run_git(root: Path, *args: str) -> str:
    done = subprocess.run(
        ["git", "-C", str(root), *args],
        check=True, capture_output=True, text=True, env={**os.environ, **GIT_ENV},
    )  # fmt: skip
    return done.stdout


@pytest.fixture
def ui(monkeypatch: pytest.MonkeyPatch) -> Iterator[HeadlessUI]:
    for name, setting in GIT_ENV.items():
        monkeypatch.setenv(name, setting)
    with running_engine() as path, HeadlessUI(path, rows=30, cols=90, attach=WORKBENCH) as session:
        session.eval(f"_f = ed.frames[{session.frame_id}]")
        yield session


@pytest.fixture
def jupyter(ui: HeadlessUI, tmp_path: Path) -> Path:
    """The notebook that Jupyter wrote, open in the window."""
    file = tmp_path / "work.ipynb"
    shutil.copy(DATA / "jupyter.ipynb", file)
    ui.open(file)
    ui.idle()
    return file


def code(
    source: str, ident: str, outputs: list[Any] | None = None, count: int | None = None
) -> dict[str, Any]:
    return {
        "cell_type": "code", "execution_count": count, "id": ident, "metadata": {},
        "outputs": outputs or [], "source": source,
    }  # fmt: skip


def stream(text: str) -> dict[str, Any]:
    return {"name": "stdout", "output_type": "stream", "text": text}


def as_file(cells: list[dict[str, Any]]) -> bytes:
    whole = {"cells": cells, "metadata": {}, "nbformat": 4, "nbformat_minor": 5}
    return (json.dumps(whole, indent=1, sort_keys=True) + "\n").encode()


def changed_lines(old: bytes, new: bytes) -> list[str]:
    diff = difflib.unified_diff(
        old.decode().split("\n"), new.decode().split("\n"), lineterm="", n=0
    )
    return [line for line in diff if line[:1] in "+-" and line[:3] not in ("+++", "---")]


def line_of(ui: HeadlessUI, text: str) -> int:
    return value(ui, "ed.buffer.text").split("\n").index(text) + 1


def below_text(ui: HeadlessUI, line: int) -> list[str]:
    blocks = (ui.view.line(line) or [{}, []])[0].get("below", [])
    return [
        "".join(text for text, _ in row)
        for block in blocks
        if block["t"] == "text"
        for row in block["rows"]
    ]


def type_at(ui: HeadlessUI, line: int, text: str) -> None:
    """Type TEXT at the end of LINE."""
    ui.call("goto_line", line)
    ui.keys("C-e")
    ui.type(text)


# -- saving ---------------------------------------------------------------------------------------


def test_a_change_to_a_cell_is_saved_and_nothing_else_in_the_file_changes(
    ui: HeadlessUI, jupyter: Path
) -> None:
    before = jupyter.read_bytes()
    assert value(ui, "(ed.buffer.read_only, ed.buffer.modified)") == (False, False)
    type_at(ui, line_of(ui, "x = 6 * 7"), "  # typed")
    assert value(ui, "ed.buffer.modified") is True
    assert jupyter.read_bytes() == before  # nothing is written until it is saved
    ui.call("files.save")
    ui.idle()
    after = jupyter.read_bytes()
    assert changed_lines(before, after) == ['-    "x = 6 * 7\\n",', '+    "x = 6 * 7  # typed\\n",']
    assert value(ui, "ed.buffer.modified") is False
    # The outputs of the cell are still drawn, and still in the file.
    assert below_text(ui, line_of(ui, "x")) == ["the answer is 42", "42"]
    json.loads(after)  # and it is JSON that Jupyter can read


def test_a_notebook_that_is_saved_with_no_change_is_the_same_file(
    ui: HeadlessUI, jupyter: Path
) -> None:
    before = jupyter.read_bytes()
    ui.eval("ed.buffer.save()")
    assert jupyter.read_bytes() == before
    # Typed and taken out again: the text is what it was, and so is the file.
    type_at(ui, 2, "!")
    ui.keys("<backspace>")
    ui.call("files.save")
    assert jupyter.read_bytes() == before


def test_cells_made_and_removed_as_text_are_cells_of_the_file(
    ui: HeadlessUI, tmp_path: Path
) -> None:
    file = tmp_path / "n.ipynb"
    file.write_bytes(
        as_file(
            [
                code("print(1)", "one", [stream("1\n")], 1),
                code("gone = 0", "two"),
                code("z = 3", "three"),
            ]
        )
    )
    ui.open(file)
    ui.idle()
    # The second cell is deleted, and a Markdown cell is typed in after the first.
    ui.eval("_b = ed.buffer; _b.delete(_b.line_start(3), _b.line_start(5))")
    ui.eval("_b.insert(_b.line_start(3), '# %% [markdown]\\n# New\\n\\nwords\\n')")
    ui.call("files.save")
    written = json.loads(file.read_bytes())["cells"]
    assert [(cell["cell_type"], cell["source"]) for cell in written] == [
        ("code", "print(1)"), ("markdown", ["# New\n", "\n", "words"]), ("code", "z = 3"),
    ]  # fmt: skip
    assert (
        written[0]["outputs"] == [stream("1\n")]
        and written[0]["id"] == "one"
        and written[2]["id"] == "three"
    )
    assert "outputs" not in written[1] and len(written[1]["id"]) == 8
    # Undo brings the cell back with the record that it had.
    ui.call("undo")
    ui.call("undo")
    ui.call("files.save")
    assert file.read_bytes() == as_file(
        [
            code("print(1)", "one", [stream("1\n")], 1),
            code("gone = 0", "two"),
            code("z = 3", "three"),
        ]
    )


def test_spaces_at_the_ends_of_lines_are_kept_whatever_the_option_says(
    ui: HeadlessUI, tmp_path: Path
) -> None:
    file = tmp_path / "n.ipynb"
    markdown = {
        "cell_type": "markdown",
        "id": "m",
        "metadata": {},
        "source": "a line that breaks  \nhere",
    }
    file.write_bytes(as_file([markdown, code("x = 1", "c")]))
    ui.eval("ed.options.trim_trailing_whitespace = True")
    ui.open(file)
    type_at(ui, 5, "0")
    ui.call("files.save")
    written = json.loads(file.read_bytes())["cells"]
    assert written[0]["source"] == "a line that breaks  \nhere" and written[1]["source"] == "x = 10"


def test_a_file_that_is_not_laid_out_as_jupyter_writes_says_so_and_is_written_whole(
    ui: HeadlessUI, tmp_path: Path
) -> None:
    file = tmp_path / "odd.ipynb"
    whole = {"cells": [code("x = 1", "c")], "metadata": {}, "nbformat": 4, "nbformat_minor": 5}
    file.write_text(json.dumps(whole, indent=4, sort_keys=True).replace('"x = 1"', '"x = 1"  '))
    ui.open(file)
    ui.idle()
    assert "odd.ipynb is not laid out as Jupyter writes a notebook" in ui.message
    type_at(ui, 2, "2")
    ui.call("files.save")
    assert file.read_text() == json.dumps(
        {**whole, "cells": [code("x = 12", "c")]}, indent=4, sort_keys=True
    )


def test_the_json_is_not_shown_while_the_cells_have_changes_that_are_not_saved(
    ui: HeadlessUI, jupyter: Path
) -> None:
    type_at(ui, 2, "!")
    ui.call("notebook.as_json")
    assert "Save the buffer first" in ui.message and value(ui, "ed.buffer.mode.name") == "notebook"
    ui.call("files.save")
    ui.call("notebook.as_json")
    ui.idle()
    assert value(ui, "ed.buffer.mode.name") == "json" and '    "# A notebook!\\n",' in ui.lines_of(
        ui.view
    )


# -- the file and the buffer compared -----------------------------------------------------------------


def test_a_changed_notebook_is_not_read_again_until_asked_and_then_as_cells(
    ui: HeadlessUI, tmp_path: Path
) -> None:
    file = tmp_path / "n.ipynb"
    file.write_bytes(as_file([code("print(1)", "one", [stream("1\n")], 1), code("x = 2", "two")]))
    ui.open(file)
    ui.eval("ed.options.auto_revert_interval = 0.1\ned.disk._timer.cancel()\ned.disk._arm()")
    type_at(ui, 4, "0")
    write(
        file,
        as_file(
            [
                code("print(1)", "one", [stream("other\n")], 2),
                code("x = 2", "two"),
                code("y", "three"),
            ]
        ),
    )
    wait_for(
        lambda: (ui.idle(), "changed on disk, and has changes that are not saved" in ui.message)[1],
        "the warning",
    )
    assert value(ui, "ed.buffer.line_text(4)") == "x = 20"
    ui.call("files.revert")
    wait_for(lambda: value(ui, "ed.buffer.line_count") == 6, "the notebook to be read again")
    ui.idle()
    assert value(ui, "(ed.buffer.line_text(4), ed.buffer.modified)") == ("x = 2", False)
    assert below_text(ui, 2) == ["other"]
    assert value(ui, "ed.buffer.encoded()") == file.read_bytes()


def test_comparing_with_the_file_compares_cells_with_cells(ui: HeadlessUI, jupyter: Path) -> None:
    type_at(ui, line_of(ui, "x = 6 * 7"), "7")
    ui.call("diff.with_file")
    ui.idle()
    old, new = value(ui, "(_f.diff.old_buffer.text, _f.diff.new_buffer.text)")
    assert [
        pair for pair in zip(old.split("\n"), new.split("\n"), strict=True) if pair[0] != pair[1]
    ] == [("x = 6 * 7", "x = 6 * 77")]
    assert "1 change" in ui.message


def test_unsaved_cells_come_back_from_the_journal_with_their_outputs(tmp_path: Path) -> None:
    data = tmp_path / "data"
    file = tmp_path / "work.ipynb"
    shutil.copy(DATA / "jupyter.ipynb", file)
    before = file.read_bytes()

    def journal() -> str:
        found = [json.loads(p.read_text()) for p in sorted((data / "journal").glob("*/*.json"))]
        return next((e["text"] for e in found if e["name"] == "work.ipynb"), "")

    with (
        running_engine(env={"RIG_DATA_DIR": str(data)}) as path,
        HeadlessUI(path, rows=12, cols=100) as ui,
    ):
        ui.eval("ed.options.journal_delay = 0.02")
        ui.open(file)
        type_at(ui, line_of(ui, "x = 6 * 7"), "  # never saved")
        wait_for(lambda: "# never saved" in journal(), "the journal")
        os.kill(value(ui, "__import__('os').getpid()"), signal.SIGKILL)
        time.sleep(0.2)
    assert file.read_bytes() == before

    with (
        running_engine(env={"RIG_DATA_DIR": str(data)}) as path,
        HeadlessUI(path, rows=12, cols=100) as ui,
    ):
        ui.keys("M-x")
        ui.type("recover")
        ui.keys("<return>")
        ui.eval(
            "_r = ed.buffers.get('*recover*'); _p = _r.text.index('work.ipynb'); ed.view.selections.set([(_p, _p)])"
        )
        ui.keys("<return>")
        assert value(ui, "(ed.buffer.mode.name, ed.buffer.modified)") == ("notebook", True)
        ui.call("files.save")
        # What was typed is saved, and every cell has the outputs that it had.
        assert changed_lines(before, file.read_bytes()) == [
            '-    "x = 6 * 7\\n",',
            '+    "x = 6 * 7  # never saved\\n",',
        ]


# -- git ------------------------------------------------------------------------------------------


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    root = (tmp_path / "repo").resolve()
    root.mkdir()
    (root / "n.ipynb").write_bytes(
        as_file(
            [
                code("print(1)", "one", [stream("1\n")], 1),
                code("x = 2", "two"),
                code("y = 3", "three"),
            ]
        )
    )
    run_git(root, "init", "-q", "-b", "main")
    run_git(root, "add", ".")
    run_git(root, "commit", "-q", "-m", "first")
    return root


def gutter_marks(ui: HeadlessUI) -> list[tuple[int, str]]:
    return value(
        ui,
        "sorted((ed.buffer.line_offset(s.start)[0], s.props['gutter']['face']) for s in ed.buffer.layer('git'))",
    )


def test_the_marks_of_what_git_does_not_have_are_on_the_cells_lines(
    ui: HeadlessUI, repo: Path
) -> None:
    ui.call("project.add", str(repo))
    ui.open(repo / "n.ipynb")
    ui.idle()
    time.sleep(0.3)
    ui.idle()
    assert gutter_marks(ui) == []  # the cells are the index's: nothing is marked
    type_at(ui, 4, "0")
    wait_for(lambda: gutter_marks(ui) == [(4, "warning")], "the mark of the changed line")
    ui.call("files.save")
    wait_for(
        lambda: (ui.idle(), gutter_marks(ui) == [(4, "warning")])[1], "the mark after the save"
    )
    assert run_git(repo, "diff", "--stat").count("n.ipynb") == 1


def test_a_diff_with_git_is_of_cells_and_a_hunk_is_not_chosen_by_the_cursor(
    ui: HeadlessUI, repo: Path
) -> None:
    ui.call("project.add", str(repo))
    ui.open(repo / "n.ipynb")
    type_at(ui, 4, "0")
    ui.call("files.save")
    ui.call("git.diff", "n.ipynb")
    ui.idle()
    old, new = value(ui, "(_f.diff.old_buffer.text, _f.diff.new_buffer.text)")
    assert old == new.replace("x = 20", "x = 2") and old.startswith("# %% [code] ")
    assert "staged ↔ file. 1 change" in ui.message
    ui.call("git.stage_hunk")
    assert "is shown as cells, and git counts the lines of the file" in ui.message
    assert run_git(repo, "diff", "--cached", "--stat") == ""


def test_what_git_puts_back_is_read_as_cells(ui: HeadlessUI, repo: Path) -> None:
    ui.call("project.add", str(repo))
    ui.open(repo / "n.ipynb")
    type_at(ui, 4, "0")
    ui.call("files.save")
    ui.client.notify("engine.call", "git.discard", ["n.ipynb"])
    wait_for(lambda: (ui.idle(), ui.prompt is not None)[1], "git.discard asking")
    ui.type("y")
    ui.keys("<return>")
    wait_for(lambda: value(ui, "ed.buffer.line_text(4)") == "x = 2", "the cell to be put back")
    assert value(ui, "(ed.buffer.mode.name, ed.buffer.modified)") == ("notebook", False)
    assert value(ui, "ed.buffer.encoded()") == (repo / "n.ipynb").read_bytes()


# -- points from the review of this stage ---------------------------------------------------------

NOTEBOOK = "__import__('rig.notebook.notebook').notebook.notebook.of(ed.buffer)"


def test_spaces_at_the_ends_of_lines_are_kept_when_the_buffer_itself_is_set_to_trim(
    ui: HeadlessUI, tmp_path: Path
) -> None:
    file = tmp_path / "n.ipynb"
    markdown = {
        "cell_type": "markdown",
        "id": "m",
        "metadata": {},
        "source": "a line that breaks  \nhere",
    }
    file.write_bytes(as_file([markdown, code("x = 1", "c")]))
    ui.open(file)
    # A setting of the buffer, as one of the project is, is over the mode's.
    ui.eval("ed.buffer.options.trim_trailing_whitespace = True")
    assert value(ui, "ed.buffer.options.trim_trailing_whitespace") is True
    type_at(ui, 5, "0")
    ui.call("files.save")
    written = json.loads(file.read_bytes())["cells"]
    assert written[0]["source"] == "a line that breaks  \nhere" and written[1]["source"] == "x = 10"


def test_a_cell_that_only_the_file_has_keeps_its_outputs_when_it_is_taken_from_a_comparison(
    ui: HeadlessUI, tmp_path: Path
) -> None:
    file = tmp_path / "n.ipynb"
    file.write_bytes(as_file([code("x = 1", "one")]))
    ui.open(file)
    # Another program adds a cell that has an output and metadata.
    added = code("print(2)", "two", [stream("2\n")], 4)
    added["metadata"] = {"tags": ["kept"]}
    write(file, as_file([code("x = 1", "one"), added]))
    ui.call("diff.with_file")
    ui.idle()
    old = value(ui, "_f.diff.old_buffer.text")
    marker = next(line for line in old.split("\n")[2:] if line.startswith("# %% [code] "))
    # The cell is taken into the buffer as text, as `diff.take` takes it.
    ui.eval(
        f"_n = _f.diff.new_buffer; _n.insert(len(_n), {chr(10) + marker + chr(10) + 'print(2)'!r})"
    )
    encoded = value(ui, "_f.diff.new_buffer.encoded().decode()")
    assert json.loads(encoded)["cells"][1] == added


def test_a_cell_that_only_git_has_keeps_its_outputs_when_it_is_compared(
    ui: HeadlessUI, repo: Path
) -> None:
    # The file has lost a cell that the index has, before it is opened.
    write(repo / "n.ipynb", as_file([code("x = 2", "two"), code("y = 3", "three")]))
    ui.call("project.add", str(repo))
    ui.open(repo / "n.ipynb")
    ui.call("git.diff", "n.ipynb")
    ui.idle()
    old = value(ui, "_f.diff.old_buffer.text")
    marker = old.split("\n")[0]
    assert marker.startswith("# %% [code] ") and old.split("\n")[1] == "print(1)"
    ui.eval(f"_n = _f.diff.new_buffer; _n.insert(0, {marker + chr(10) + 'print(1)' + chr(10)!r})")
    encoded = value(ui, "_f.diff.new_buffer.encoded().decode()")
    assert json.loads(encoded)["cells"][0] == code("print(1)", "one", [stream("1\n")], 1)


def test_a_cell_that_was_typed_and_saved_is_not_a_difference_from_the_file(
    ui: HeadlessUI, tmp_path: Path
) -> None:
    file = tmp_path / "n.ipynb"
    file.write_bytes(as_file([code("x = 1", "one")]))
    ui.open(file)
    ui.eval("ed.buffer.insert(len(ed.buffer), '\\n# %% [code]\\ny = 2\\n# %% [markdown]\\nWords.')")
    ui.call("files.save")
    assert [cell["source"] for cell in json.loads(file.read_bytes())["cells"]] == [
        "x = 1",
        ["y = 2"],
        ["Words."],
    ]
    # The buffer is what the file now says, marker for marker.
    assert value(ui, "ed.buffer.text_of(ed.buffer.file.read_bytes()) == ed.buffer.text") is True
    # A second save writes the same bytes: the cells keep the ids that they were given.
    before = file.read_bytes()
    type_at(ui, 2, "0")
    ui.call("undo")
    ui.call("files.save")
    assert file.read_bytes() == before
    ui.call("diff.with_file")
    ui.idle()
    assert "The two are the same" in ui.message


def test_a_changed_cell_of_a_notebook_without_ids_is_not_a_difference_once_saved(
    ui: HeadlessUI, tmp_path: Path
) -> None:
    file = tmp_path / "n.ipynb"
    cells = [code("x = 1", "one"), code("y = 2", "two")]
    for cell in cells:
        del cell["id"]
    whole = {"cells": cells, "metadata": {}, "nbformat": 4, "nbformat_minor": 2}
    file.write_bytes((json.dumps(whole, indent=1, sort_keys=True) + "\n").encode())
    ui.open(file)
    type_at(ui, 2, "0")
    ui.call("files.save")
    assert json.loads(file.read_bytes())["cells"][0]["source"] == "x = 10"
    assert value(ui, "ed.buffer.text_of(ed.buffer.file.read_bytes()) == ed.buffer.text") is True


def without_ids(cells: list[dict[str, Any]]) -> bytes:
    for cell in cells:
        cell.pop("id", None)
    whole = {"cells": cells, "metadata": {}, "nbformat": 4, "nbformat_minor": 2}
    return (json.dumps(whole, indent=1, sort_keys=True) + "\n").encode()


def swap_sources(ui: HeadlessUI, first: str, second: str) -> None:
    """Exchange the texts of two cells, each one line, and leave their markers."""
    ui.eval(
        f"_b = ed.buffer; _l = _b.text.split(chr(10)); _i = _l.index({first!r}); _j = _l.index({second!r}); "
        f"_l[_i], _l[_j] = _l[_j], _l[_i]; _b.replace(0, len(_b), chr(10).join(_l))"
    )


def test_cells_without_ids_whose_texts_were_exchanged_are_offered_with_their_own_outputs(
    ui: HeadlessUI, tmp_path: Path
) -> None:
    file = tmp_path / "n.ipynb"
    first, second = code("a = 1", "", [stream("A\n")], 1), code("b = 2", "", [stream("B\n")], 2)
    first["metadata"] = {"tags": ["first"]}
    file.write_bytes(without_ids([first, second]))
    ui.open(file)
    markers = [line for line in value(ui, "ed.buffer.text").split("\n") if line.startswith("# %%")]
    swap_sources(ui, "a = 1", "b = 2")
    ui.call("diff.with_file")
    ui.idle()
    old = value(ui, "_f.diff.old_buffer.text")
    # Each cell of the file has the marker that it had, not the marker of
    # the cell that now has its text.
    assert old.split("\n") == [markers[0], "a = 1", markers[1], "b = 2"]
    # What the file has is taken into the buffer: it is the file again.
    ui.eval(f"_n = _f.diff.new_buffer; _n.replace(0, len(_n), {old!r})")
    assert value(ui, "_f.diff.new_buffer.encoded()") == file.read_bytes()


def test_the_same_holds_after_a_cell_was_changed_and_saved(ui: HeadlessUI, tmp_path: Path) -> None:
    file = tmp_path / "n.ipynb"
    file.write_bytes(
        without_ids([code("a = 1", "", [stream("A\n")], 1), code("b = 2", "", [stream("B\n")], 2)])
    )
    ui.open(file)
    markers = [line for line in value(ui, "ed.buffer.text").split("\n") if line.startswith("# %%")]
    type_at(ui, 2, "0")
    ui.call("files.save")
    saved = file.read_bytes()
    assert json.loads(saved)["cells"][0]["source"] == "a = 10"
    swap_sources(ui, "a = 10", "b = 2")
    ui.call("diff.with_file")
    ui.idle()
    old = value(ui, "_f.diff.old_buffer.text")
    assert old.split("\n") == [markers[0], "a = 10", markers[1], "b = 2"]
    ui.eval(f"_n = _f.diff.new_buffer; _n.replace(0, len(_n), {old!r})")
    assert value(ui, "_f.diff.new_buffer.encoded()") == saved


def test_a_deleted_cell_does_not_take_the_place_of_the_cell_that_was_saved(
    ui: HeadlessUI, tmp_path: Path
) -> None:
    file = tmp_path / "n.ipynb"
    # Two cells with the same text and different outputs, and no ids.
    file.write_bytes(
        without_ids([code("x = 1", "", [stream("A\n")], 1), code("x = 1", "", [stream("B\n")], 2)])
    )
    ui.open(file)
    ui.eval("_b = ed.buffer; _b.delete(0, _b.line_start(3))")  # the first cell goes
    ui.call("files.save")
    saved = file.read_bytes()
    assert [cell["outputs"][0]["text"] for cell in json.loads(saved)["cells"]] == ["B\n"]
    # The cell of the file is the cell that the buffer has, not the one that was deleted.
    assert value(ui, "ed.buffer.text_of(ed.buffer.file.read_bytes()) == ed.buffer.text") is True
    ui.call("diff.with_file")
    ui.idle()
    assert "The two are the same" in ui.message
    old = value(ui, "_f.diff.old_buffer.text")
    ui.eval(f"_n = _f.diff.new_buffer; _n.replace(0, len(_n), {old!r})")
    assert value(ui, "_f.diff.new_buffer.encoded()") == saved


def test_cells_with_the_same_text_are_matched_in_the_order_that_was_saved(
    ui: HeadlessUI, tmp_path: Path
) -> None:
    file = tmp_path / "n.ipynb"
    file.write_bytes(
        without_ids([code("x = 1", "", [stream("A\n")], 1), code("x = 1", "", [stream("B\n")], 2)])
    )
    ui.open(file)
    # The two cells change places, markers and all, and the notebook is saved.
    ui.eval(
        "_b = ed.buffer; _l = _b.text.split(chr(10)); _b.replace(0, len(_b), chr(10).join(_l[2:] + _l[:2]))"
    )
    ui.call("files.save")
    saved = file.read_bytes()
    assert [cell["outputs"][0]["text"] for cell in json.loads(saved)["cells"]] == ["B\n", "A\n"]
    assert value(ui, "ed.buffer.text_of(ed.buffer.file.read_bytes()) == ed.buffer.text") is True

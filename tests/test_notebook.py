"""A Jupyter notebook shown as cells with their outputs (ALG-44,
doc/NOTEBOOKS.md): what a frame is sent, through a running engine."""

from __future__ import annotations

import json
import os
import shutil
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


@pytest.fixture
def ui() -> Iterator[HeadlessUI]:
    with running_engine() as path, HeadlessUI(path, rows=30, cols=90, attach=WORKBENCH) as session:
        yield session


@pytest.fixture
def jupyter(ui: HeadlessUI, tmp_path: Path) -> Path:
    """The notebook that Jupyter wrote, open in the window."""
    file = tmp_path / "work.ipynb"
    shutil.copy(DATA / "jupyter.ipynb", file)
    ui.open(file)
    ui.idle()
    return file


def notebook(
    tmp_path: Path, cells: list[dict[str, Any]], name: str = "n.ipynb", **top: Any
) -> Path:
    file = tmp_path / name
    whole = {"cells": cells, "metadata": {}, "nbformat": 4, "nbformat_minor": 5, **top}
    file.write_text(json.dumps(whole, indent=1, sort_keys=True) + "\n")
    return file


def code(
    source: str, ident: str, outputs: list[Any] | None = None, count: int | None = None
) -> dict[str, Any]:
    return {
        "cell_type": "code", "execution_count": count, "id": ident, "metadata": {},
        "outputs": outputs or [], "source": source,
    }  # fmt: skip


def stream(text: str, name: str = "stdout") -> dict[str, Any]:
    return {"name": name, "output_type": "stream", "text": text}


def face_names(ui: HeadlessUI) -> list[str]:
    return value(ui, "['+'.join(n) for n in ed.faces._names]")


def runs_of(ui: HeadlessUI, line: int) -> list[tuple[str, str]]:
    """The text runs of LINE, each (text, the name of its face)."""
    names = face_names(ui)
    runs = (ui.view.line(line) or [{}, []])[1]
    return [(run[1], names[run[2]] if run[2] else "") for run in runs if len(run) == 3]


def below(ui: HeadlessUI, line: int) -> list[dict[str, Any]]:
    return (ui.view.line(line) or [{}, []])[0].get("below", [])


def below_text(ui: HeadlessUI, line: int) -> list[str]:
    return [
        "".join(text for text, _ in row)
        for block in below(ui, line)
        if block["t"] == "text"
        for row in block["rows"]
    ]


def line_of(ui: HeadlessUI, text: str) -> int:
    return ui.lines_of(ui.view).index(text) + 1


# -- the cells ------------------------------------------------------------------------------------


def test_a_notebook_opens_as_its_cells_and_not_as_json(ui: HeadlessUI, jupyter: Path) -> None:
    assert value(ui, "(ed.buffer.mode.name, ed.buffer.read_only, ed.buffer.modified)") == (
        "notebook",
        False,
        False,
    )
    lines = ui.lines_of(ui.view)
    tag = lines[0].rsplit(" ", 1)[1].split(".")[0]
    assert lines[:9] == [
        f"# %% [markdown] {tag}.1",
        "# A notebook",
        "",
        "Some *Markdown* with `code` and a [link](https://example.org).",
        f"# %% [code] {tag}.2  [1]",
        "x = 6 * 7",
        "print('the answer is', x)",
        "x",
        f"# %% [code] {tag}.3  [2]",
    ]
    # The count of a run is not text of the buffer: it is drawn after the marker.
    assert value(ui, "ed.buffer.line_text(5)") == f"# %% [code] {tag}.2"
    assert runs_of(ui, 5) == [
        (f"# %% [code] {tag}.2", "notebook-marker"),
        ("  [1]", "notebook-count"),
    ]
    names = face_names(ui)
    assert names[(ui.view.line(5) or [{}])[0]["face"]] == "notebook-cell"
    assert "face" not in (ui.view.line(6) or [{}])[0]
    assert "Notebook" in [item["text"] for item in ui.model.status[1]]


def test_each_cell_is_coloured_in_its_own_language(ui: HeadlessUI, tmp_path: Path) -> None:
    file = notebook(tmp_path, [
        {"cell_type": "markdown", "id": "a", "metadata": {}, "source": "# Title\n\nisn't `code`"},
        code('def f():\n    return """open', "b"),
        code("import os", "c"),
        {"cell_type": "raw", "id": "d", "metadata": {}, "source": "import raw"},
    ])  # fmt: skip
    ui.open(file)
    ui.idle()
    assert runs_of(ui, 2) == [("# Title", "keyword")]
    assert ("`code`", "string") in runs_of(ui, 4)
    assert runs_of(ui, 6)[0] == ("def", "keyword")
    assert ('"""open', "string") in runs_of(ui, 7)
    # A string that is left open in one cell does not colour the next cell.
    assert runs_of(ui, 9) == [("import", "keyword"), (" os", "")]
    assert runs_of(ui, 11) == [("import raw", "")]


def test_the_language_is_the_one_that_the_notebook_names(ui: HeadlessUI, tmp_path: Path) -> None:
    metadata = {"kernelspec": {"display_name": "JS", "language": "javascript", "name": "js"}}
    file = notebook(tmp_path, [code("const x = 1; // note", "a")], metadata=metadata)
    ui.open(file)
    ui.idle()
    assert value(ui, "ed.buffer.format.language") == "javascript"
    assert ("const", "keyword") in runs_of(ui, 2) and ("// note", "comment") in runs_of(ui, 2)


# -- the outputs ---------------------------------------------------------------------------------


def test_the_outputs_of_a_cell_are_drawn_below_its_last_line(ui: HeadlessUI, jupyter: Path) -> None:
    assert below(ui, 6) == [] and below(ui, 7) == []
    assert below_text(ui, 8) == ["the answer is 42", "42"]
    names = face_names(ui)
    # A cell that printed to both streams: each has its own face.
    last = line_of(ui, "    print('line', i)")
    assert [(names[block["face"]], len(block["rows"])) for block in below(ui, last)] == [
        ("notebook-output", 3),
        ("notebook-stderr", 1),
    ]
    # The outputs are not text: the buffer has the sources and the markers and no more.
    assert "the answer is 42" not in value(ui, "ed.buffer.text")


def test_an_error_is_its_traceback_in_colour(ui: HeadlessUI, jupyter: Path) -> None:
    line = line_of(ui, "f(0)")
    (block,) = below(ui, line)
    names = face_names(ui)
    assert names[block["face"]] == "notebook-error"
    assert below_text(ui, line)[-1] == "ZeroDivisionError: division by zero"
    coloured = {names[face] for row in block["rows"] for _, face in row if face}
    assert coloured and all(name.startswith("term:") for name in coloured)
    # The frame was told what each of those faces is.
    assert all(face in ui.model.faces for row in block["rows"] for _, face in row if face)


def test_an_image_is_a_resource_of_the_frame(ui: HeadlessUI, jupyter: Path) -> None:
    ui.call("goto_line", line_of(ui, "plt.show()"))
    ui.idle()
    (block,) = below(ui, line_of(ui, "plt.show()"))
    assert block["t"] == "image" and block["alt"].startswith("image/png ")
    kind, source = ui.model.resources[block["image"]]
    assert kind == "image" and source["mime"] == "image/png" and source["data"].startswith("iVBOR")
    ui.keys("C-v")
    ui.idle()
    svg_line = next(
        n
        for n in range(1, value(ui, "ed.buffer.line_count") + 1)
        if any(b["t"] == "image" and b["alt"] == "image/svg+xml" for b in below(ui, n))
    )
    kind, source = ui.model.resources[below(ui, svg_line)[0]["image"]]
    assert source["mime"] == "image/svg+xml"


def test_only_so_many_rows_of_an_output_are_drawn(ui: HeadlessUI, tmp_path: Path) -> None:
    text = "".join(f"row {n}\n" for n in range(1, 101))
    ui.open(
        notebook(
            tmp_path, [code("for n in range(100): print('row', n + 1)", "a", [stream(text)], 1)]
        )
    )
    ui.idle()
    assert below_text(ui, 2) == [f"row {n}" for n in range(1, 41)] + [
        "… 60 more rows: notebook.show_output"
    ]
    ui.eval("ed.buffer.options.notebook_output_rows = 2")
    ui.idle()
    assert below_text(ui, 2) == ["row 1", "row 2", "… 98 more rows: notebook.show_output"]
    # All of it is in a buffer when asked for.
    ui.call("notebook.show_output")
    ui.idle()
    assert value(ui, "(ed.buffer.name, ed.buffer.read_only, ed.buffer.line_count)") == (
        "*notebook output*",
        True,
        100,
    )
    assert ui.lines_of(ui.view)[:2] == ["row 1", "row 2"]


def test_a_cursor_steps_over_the_rows_of_an_output(ui: HeadlessUI, jupyter: Path) -> None:
    ui.call("goto_line", 8)
    ui.idle()
    screen = ui.screen()
    at = next(n for n, row in enumerate(screen) if row.split()[:2] == ["8", "x"])
    assert [row.strip() for row in screen[at + 1 : at + 3]] == ["the answer is 42", "42"]
    assert screen[at + 3].split()[:3] == ["9", "#", "%%"]
    ui.keys("C-n")
    assert ui.cursors() == [(9, 0)]
    ui.keys("C-p")
    assert ui.cursors() == [(8, 0)]


def test_a_cell_with_nothing_to_show_has_nothing_below_it(ui: HeadlessUI, tmp_path: Path) -> None:
    ui.open(notebook(tmp_path, [code("x = 1", "a", [], 3), code("", "b", [stream("")])]))
    ui.idle()
    assert [below(ui, n) for n in range(1, 5)] == [[], [], [], []]
    assert runs_of(ui, 1)[-1] == ("  [3]", "notebook-count") and len(runs_of(ui, 3)) == 1


# -- as JSON, and files that are not notebooks ---------------------------------------------------


def test_a_notebook_is_shown_as_json_when_asked_and_as_cells_again(
    ui: HeadlessUI, jupyter: Path
) -> None:
    ui.keys("C-c", "C-v")  # notebook.as_json
    ui.idle()
    assert value(ui, "(ed.buffer.mode.name, ed.buffer.read_only, ed.buffer.format)") == (
        "json",
        False,
        None,
    )
    assert ui.lines_of(ui.view)[:2] == ["{", ' "cells": [']
    ui.call("notebook.as_json")
    assert "not a notebook that is shown as cells" in ui.message
    ui.call("notebook.view")
    ui.idle()
    assert value(ui, "ed.buffer.mode.name") == "notebook"
    assert ui.lines_of(ui.view)[1] == "# A notebook"
    ui.call("notebook.view")
    assert "as cells already" in ui.message


def test_every_view_of_a_notebook_changes_between_cells_and_json(
    ui: HeadlessUI, jupyter: Path
) -> None:
    # The notebook is in the window and in a tab of a panel.
    ui.eval("_side = ed.show(ed.buffer, 'help')")
    ui.idle()
    shown = "sorted((type(v).__name__, v.buffer.mode.name) for f in ed.frames.values() for v in f.views.values() if v.buffer.file is not None)"
    assert value(ui, shown) == [("PanelView", "notebook"), ("Window", "notebook")]
    focus = value(ui, "ed.frame.focus.id")
    ui.call("notebook.as_json")
    ui.idle()
    assert value(ui, shown) == [("PanelView", "json"), ("Window", "json")]
    assert value(ui, "ed.frame.focus.id") == focus  # the keyboard is where it was
    ui.call("notebook.view")
    ui.idle()
    assert value(ui, shown) == [("PanelView", "notebook"), ("Window", "notebook")]
    assert (
        value(
            ui,
            "len({id(v.buffer) for f in ed.frames.values() for v in f.views.values() if v.buffer.file is not None})",
        )
        == 1
    )


def test_the_undo_history_of_the_json_is_not_given_to_the_cells(
    ui: HeadlessUI, jupyter: Path
) -> None:
    # The file is changed and saved as JSON, which stores the undo history of that text.
    ui.call("notebook.as_json")
    ui.idle()
    ui.call("goto_line", 8)
    assert ui.lines_of(ui.view)[7] == '    "# A notebook\\n",'
    ui.keys("C-e", "C-b", "C-b", "C-b", "C-b")
    ui.type("!")  # inside the string, so the file is laid out as it was
    ui.call("files.save")
    wait_for(
        lambda: (
            value(
                ui, "len(list((__import__('rig.paths').paths.data_dir() / 'undo').glob('*.json')))"
            )
            == 1
        ),
        "the history to be stored",
    )
    ui.call("notebook.view")
    ui.idle()
    # The cells are another text of the same bytes: that history is not theirs.
    assert value(ui, "(ed.buffer.mode.name, ed.buffer.undo.can_undo)") == ("notebook", False)
    assert ui.lines_of(ui.view)[1] == "# A notebook!"
    assert value(ui, "ed.buffer.encoded()") == jupyter.read_bytes()
    # It is kept for the JSON, which has it again.
    ui.call("notebook.as_json")
    ui.idle()
    assert value(ui, "(ed.buffer.mode.name, ed.buffer.undo.can_undo)") == ("json", True)


@pytest.mark.parametrize(
    ("content", "why"),
    [
        ('{"nbformat": 3, "worksheets": []}', "only format 4"),
        ("{ this is not json", "not JSON"),
        (
            json.dumps(
                {
                    "cells": [code("# %% [code] a.1", "a")],
                    "metadata": {},
                    "nbformat": 4,
                    "nbformat_minor": 5,
                }
            ),
            "start of a cell",
        ),
    ],
)
def test_a_file_that_cannot_be_shown_as_cells_opens_as_json_with_the_reason(
    ui: HeadlessUI, tmp_path: Path, content: str, why: str
) -> None:
    file = tmp_path / "odd.ipynb"
    file.write_text(content)
    ui.open(file)
    ui.idle()
    assert value(ui, "(ed.buffer.mode.name, ed.buffer.format, ed.buffer.read_only)") == (
        "json",
        None,
        False,
    )
    assert value(ui, "ed.buffer.text") == content
    assert "odd.ipynb is shown as JSON, not as cells" in ui.message and why in ui.message


def test_a_notebook_that_does_not_exist_yet_is_an_empty_json_file(
    ui: HeadlessUI, tmp_path: Path
) -> None:
    ui.open(tmp_path / "new.ipynb")
    ui.idle()
    assert value(ui, "(ed.buffer.mode.name, ed.buffer.text)") == ("json", "")


# -- the file changes on disk ----------------------------------------------------------------------


def test_a_notebook_that_changes_on_disk_is_read_again_as_cells(
    ui: HeadlessUI, tmp_path: Path
) -> None:
    file = notebook(tmp_path, [code("print(1)", "one", [stream("1\n")], 1), code("x = 2", "two")])
    ui.open(file)
    ui.idle()
    before = ui.lines_of(ui.view)
    assert below_text(ui, 2) == ["1"]
    ui.eval("ed.options.auto_revert_interval = 0.1\ned.disk._timer.cancel()\ned.disk._arm()")
    # Another program ran the notebook: a cell was added, and an output changed.
    again = [
        code("print(1)", "one", [stream("1\nagain\n")], 7),
        code("new = 0", "three"),
        code("x = 2", "two"),
    ]
    whole = {"cells": again, "metadata": {}, "nbformat": 4, "nbformat_minor": 5}
    write(file, (json.dumps(whole, indent=1, sort_keys=True) + "\n").encode())
    wait_for(lambda: value(ui, "ed.buffer.line_count") == 6, "the notebook to be read again")
    ui.idle()
    after = ui.lines_of(ui.view)
    # The cells that were there have the markers that they had.
    assert after[0] == before[0].replace("[1]", "[7]") and after[4:] == before[2:]
    assert after[3] == "new = 0" and after[2] not in before
    assert below_text(ui, 2) == ["1", "again"]
    assert value(ui, "(ed.buffer.modified, ed.buffer.mode.name)") == (False, "notebook")
    assert value(ui, "ed.buffer.encoded()") == file.read_bytes()


def test_a_notebook_read_again_in_another_language_is_coloured_and_scanned_in_it(
    ui: HeadlessUI, tmp_path: Path
) -> None:
    cells = [code("x = 1  // one", "a")]
    file = notebook(tmp_path, cells, metadata={"language_info": {"name": "python"}})
    ui.open(file)
    ui.idle()
    assert value(ui, "(ed.buffer.format.language, ed.buffer.syntax.table.line_comment)") == (
        "python",
        "#",
    )
    assert ("// one", "comment") not in runs_of(ui, 2)
    ui.eval("ed.options.auto_revert_interval = 0.1\ned.disk._timer.cancel()\ned.disk._arm()")
    whole = {
        "cells": cells,
        "metadata": {"language_info": {"name": "javascript"}},
        "nbformat": 4,
        "nbformat_minor": 5,
    }
    write(file, (json.dumps(whole, indent=1, sort_keys=True) + "\n").encode())
    wait_for(
        lambda: value(ui, "ed.buffer.format.language") == "javascript",
        "the notebook to be read again",
    )
    ui.idle()
    # The text is the same, and it is drawn again in the other language.
    assert ("// one", "comment") in runs_of(ui, 2)
    # Comments, brackets and words in the buffer are that language's too.
    assert value(ui, "ed.buffer.syntax.table.line_comment") == "//"
    assert value(ui, "ed.buffer.syntax.kind_at(ed.buffer.position(2, 10))") == "comment"


def test_a_picture_that_no_cell_draws_any_more_is_forgotten(ui: HeadlessUI) -> None:
    ui.open(DATA / "jupyter.ipynb")
    ui.idle()
    ui.keys("M->")  # to the end, past the cells that have pictures
    ui.idle()
    before = {number for number, (kind, _) in ui.model.resources.items() if kind == "image"}
    assert before and value(ui, "len(ed.resources)") >= len(before)
    ui.call("notebook.clear_all_outputs")
    ui.idle()
    # The frontend was told to let go of each, and the engine keeps none.
    assert not before & set(ui.model.resources)
    assert value(ui, "len(ed.resources)") == 0

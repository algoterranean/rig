"""The file of a Jupyter notebook (ALG-44, doc/NOTEBOOKS.md section 4): read,
and written back so that what was not changed is the same, byte for byte."""

from __future__ import annotations

import difflib
import json
from pathlib import Path
from typing import Any

import pytest

from rig.notebook import cells, notebook
from rig.notebook import format as nbformat
from rig.notebook.format import NotANotebook, Style

DATA = Path(__file__).parent / "data" / "notebooks"
FILES = ["jupyter.ipynb", "vscode.ipynb"]


def opened(name: str) -> tuple[notebook.Notebook, str, bytes]:
    data = (DATA / name).read_bytes()
    found, text = notebook.read(DATA / name, data)
    return found, text, data


def changed_lines(old: bytes, new: bytes) -> list[str]:
    diff = difflib.unified_diff(
        old.decode().split("\n"), new.decode().split("\n"), lineterm="", n=0
    )
    return [line for line in diff if line[:1] in "+-" and line[:3] not in ("+++", "---")]


def minimal(cells_: list[dict[str, Any]] | None = None, **top: Any) -> dict[str, Any]:
    return {"cells": cells_ or [], "metadata": {}, "nbformat": 4, "nbformat_minor": 5, **top}


def code(source: Any, **more: Any) -> dict[str, Any]:
    """A code cell with its keys in order, as Jupyter and VS Code write them."""
    cell = {
        "cell_type": "code",
        "execution_count": None,
        "metadata": {},
        "outputs": [],
        "source": source,
        **more,
    }
    return dict(sorted(cell.items()))


# -- byte for byte ---------------------------------------------------------------------


@pytest.mark.parametrize("name", FILES)
def test_a_notebook_that_was_not_changed_is_written_back_byte_for_byte(name: str) -> None:
    found, text, data = opened(name)
    assert found.document.faithful
    assert found.encode(text) == data


@pytest.mark.parametrize("name", FILES)
def test_a_change_to_one_cell_changes_only_the_lines_of_that_cell(name: str) -> None:
    found, text, data = opened(name)
    lines = text.split("\n")
    at = next(n for n, line in enumerate(lines) if line.startswith("print("))
    lines[at] = lines[at] + "  # changed"
    written = found.encode("\n".join(lines))
    changes = changed_lines(data, written)
    assert len(changes) == 2 and all("print(" in line for line in changes), changes
    assert json.loads(written)["metadata"] == json.loads(data)["metadata"]


def test_numbers_are_written_as_the_file_wrote_them() -> None:
    # Python would write 1e-07 and 1e+21 as it prints them, and -0 as 0.
    text = '{"a": 1e-7, "b": 1E+21, "c": -0, "d": 1.50, "e": 12345678901234567890, "f": -0.0}'
    assert nbformat.dumps(nbformat.loads(text), Style(indent=None, item_separator=", ")) == text
    assert nbformat.loads(text)["a"] == 1e-7


@pytest.mark.parametrize(
    "style",
    [
        Style(indent="  "),
        Style(indent="\t"),
        Style(indent="    ", final_newline=False),
        Style(indent=None, item_separator=",", key_separator=":"),
        Style(indent=None, item_separator=", ", key_separator=": ", final_newline=False),
        Style(indent=" ", ascii=True),
        Style(indent=" ", newline="\r\n"),
    ],
)
def test_the_layout_of_a_file_is_found_and_kept(style: Style) -> None:
    top = minimal(
        [
            code(["x = 'é𝄞'\n", "x"], id="a1"),
            {"cell_type": "markdown", "id": "b2", "metadata": {}, "source": "one string"},
        ]
    )
    data = nbformat.write(top, style)
    document = nbformat.read(data)
    assert document.faithful
    assert document.style == style
    assert nbformat.write(document.top, document.style) == data


def test_the_order_of_keys_is_kept_when_it_is_not_alphabetical(tmp_path: Path) -> None:
    top = {"nbformat": 4, "nbformat_minor": 5, "metadata": {"z": 1, "a": 2}, "cells": [
        {"source": ["a = 1"], "metadata": {}, "id": "one", "cell_type": "code", "outputs": [], "execution_count": None},
    ]}  # fmt: skip
    data = nbformat.write(top, Style(sorted_keys=False))
    found, text = notebook.read(tmp_path / "n.ipynb", data)
    assert found.document.faithful and found.document.style.sorted_keys is False
    assert found.encode(text) == data
    written = json.loads(found.encode(text.replace("a = 1", "a = 2")))
    assert list(written) == ["nbformat", "nbformat_minor", "metadata", "cells"]
    assert list(written["cells"][0]) == [
        "source",
        "metadata",
        "id",
        "cell_type",
        "outputs",
        "execution_count",
    ]


def test_a_file_that_cannot_be_written_back_as_it_is_is_still_read(tmp_path: Path) -> None:
    # Spaces that no writer puts there, and a solidus that is escaped.
    data = b'{"cells": [ {"cell_type": "markdown", "metadata": {}, "source": "a\\/b"} ],\n\n "metadata": {}, "nbformat": 4, "nbformat_minor": 4}'
    found, text = notebook.read(tmp_path / "odd.ipynb", data)
    assert found.document.faithful is False
    assert cells.parse(text)[0].source == "a/b"
    assert json.loads(found.encode(text)) == json.loads(data)


# -- what is and is not a notebook -----------------------------------------------------------


@pytest.mark.parametrize(
    ("data", "why"),
    [
        (b"", "not JSON"),
        (b"{not json", "not JSON"),
        (b"[1, 2]", "not a JSON object"),
        (b"\xff\xfe{}", "not UTF-8"),
        (json.dumps({"nbformat": 3, "worksheets": []}).encode(), "only format 4"),
        (json.dumps({"nbformat": 4, "metadata": {}}).encode(), "no list of cells"),
        (json.dumps(minimal([{"cell_type": "heading", "source": "x"}])).encode(), "cell 1"),
        (json.dumps(minimal([code(3)])).encode(), "source of cell 1"),
        (json.dumps(minimal([code("x", outputs={})])).encode(), "outputs of cell 1"),
    ],
)
def test_what_is_not_a_notebook_of_format_4_is_refused_with_a_reason(data: bytes, why: str) -> None:
    with pytest.raises(NotANotebook, match=why):
        nbformat.read(data)


def test_a_source_with_a_line_like_a_marker_is_refused(tmp_path: Path) -> None:
    data = json.dumps(minimal([code("a = 1\n# %% [code] x.1\nb = 2", id="q")])).encode()
    with pytest.raises(NotANotebook, match="start of a cell"):
        notebook.read(tmp_path / "n.ipynb", data)
    # A comment that only looks a little like one is an ordinary line.
    found, text = notebook.read(
        tmp_path / "n.ipynb", json.dumps(minimal([code("# %% not one", id="q")])).encode()
    )
    assert [c.source for c in cells.parse(text)] == ["# %% not one"]


# -- what is written for cells that changed ---------------------------------------------------


def test_a_source_keeps_the_form_that_it_had(tmp_path: Path) -> None:
    top = minimal([code(["a\n", "b"], id="one"), code("c\nd", id="two")])
    found, text = notebook.read(tmp_path / "n.ipynb", nbformat.write(top, Style()))
    written = json.loads(found.encode(text.replace("a\nb", "a\nB\n").replace("c\nd", "c\nD")))
    assert written["cells"][0]["source"] == ["a\n", "B\n"]
    assert written["cells"][1]["source"] == "c\nD"


def test_a_new_cell_is_written_whole_and_has_an_id_only_where_the_format_has_them(
    tmp_path: Path,
) -> None:
    for minor, has_id in ((5, True), (4, False)):
        top = minimal([code("a", **({"id": "one"} if has_id else {}))], nbformat_minor=minor)
        found, text = notebook.read(tmp_path / "n.ipynb", nbformat.write(top, Style()))
        text += "\n" + cells.marker("markdown") + "\nwords\n" + cells.marker("code") + "\nb = 2"
        first, second = found.encode(text), found.encode(text)
        assert first == second  # an id that is made is the same at every save
        written = json.loads(first)["cells"]
        assert written[0] == json.loads(nbformat.write(top, Style()))["cells"][0]
        assert written[1]["cell_type"] == "markdown" and written[1]["source"] == ["words"]
        assert "outputs" not in written[1] and "execution_count" not in written[1]
        assert written[2]["outputs"] == [] and written[2]["execution_count"] is None
        assert all(("id" in cell) is has_id for cell in written)
        assert list(written[2]) == sorted(written[2])
        nbformat.check(json.loads(first))


def test_a_cell_whose_kind_changed_gains_or_loses_what_only_code_has(tmp_path: Path) -> None:
    output = {"name": "stdout", "output_type": "stream", "text": "1\n"}
    top = minimal([
        code("print(1)", id="one", outputs=[output], execution_count=1, metadata={"tags": ["t"]}),
        {"attachments": {"a.png": {}}, "cell_type": "markdown", "id": "two", "metadata": {}, "source": "words"},
    ])  # fmt: skip
    found, text = notebook.read(tmp_path / "n.ipynb", nbformat.write(top, Style()))
    swapped = (
        text.replace("[code]", "[x]").replace("[markdown]", "[code]").replace("[x]", "[markdown]")
    )
    written = json.loads(found.encode(swapped))["cells"]
    assert written[0] == {
        "cell_type": "markdown",
        "id": "one",
        "metadata": {"tags": ["t"]},
        "source": "print(1)",
    }
    assert written[1] == {
        "cell_type": "code", "execution_count": None, "id": "two", "metadata": {}, "outputs": [], "source": "words",
    }  # fmt: skip
    assert list(written[1]) == sorted(written[1])
    # The records are as they were: the text that was read is still written as the file.
    assert found.encode(text) == nbformat.write(top, Style())


def test_a_handle_that_is_used_twice_is_its_first_cells(tmp_path: Path) -> None:
    output = {"name": "stdout", "output_type": "stream", "text": "1\n"}
    top = minimal([code("print(1)", id="one", outputs=[output], execution_count=1)])
    found, text = notebook.read(tmp_path / "n.ipynb", nbformat.write(top, Style()))
    written = json.loads(found.encode(text + "\n" + text))["cells"]
    assert written[0]["outputs"] == [output] and written[0]["id"] == "one"
    assert (
        written[1]["outputs"] == []
        and written[1]["id"] != "one"
        and written[1]["source"] == ["print(1)"]
    )


# -- a file that is read again -------------------------------------------------------------------


def test_a_file_read_again_gives_the_handles_that_its_cells_have(tmp_path: Path) -> None:
    for ids in (True, False):

        def cell(source: str, name: str, ids: bool = ids) -> dict[str, Any]:
            return code(source, **({"id": name} if ids else {}))

        top = minimal(
            [cell("a", "one"), cell("b", "two"), cell("c", "three")], nbformat_minor=5 if ids else 4
        )
        found, text = notebook.read(tmp_path / "n.ipynb", nbformat.write(top, Style()))
        handles = [c.handle for c in cells.parse(text)]
        # The file is written again with a cell put in at the top and one taken out.
        again = minimal(
            [cell("new", "four"), cell("a", "one"), cell("c", "three")],
            nbformat_minor=5 if ids else 4,
        )
        got = [c.handle for c in cells.parse(found.decode(nbformat.write(again, Style())))]
        assert got[1:] == [handles[0], handles[2]]
        assert got[0] not in handles
        assert found.decode(nbformat.write(top, Style())) == text  # reading changed nothing


def test_the_handles_of_a_file_are_the_same_every_time_it_is_opened(tmp_path: Path) -> None:
    data = (DATA / "jupyter.ipynb").read_bytes()
    first = notebook.read(tmp_path / "a.ipynb", data)[1]
    assert notebook.read(tmp_path / "a.ipynb", data)[1] == first
    other = notebook.read(tmp_path / "b.ipynb", data)[1]
    assert {c.handle for c in cells.parse(first)}.isdisjoint(c.handle for c in cells.parse(other))


def test_what_is_read_to_be_taken_into_the_buffer_keeps_its_records(tmp_path: Path) -> None:
    output = {"name": "stdout", "output_type": "stream", "text": "old\n"}
    top = minimal([code("a", id="one")])
    found, text = notebook.read(tmp_path / "n.ipynb", nbformat.write(top, Style()))
    # A backup of the file has a cell that the notebook does not have now.
    backup = nbformat.write(
        minimal([code("a", id="one"), code("b", id="two", outputs=[output])]), Style()
    )
    assert len(found.records) == 1
    assert (
        found.decode(backup) != text and len(found.records) == 1
    )  # only compared: nothing is kept
    taken = found.decode(backup, learn=True)
    assert len(found.records) == 2
    # The text of that cell, taken into the buffer, is saved with the outputs that it had.
    assert json.loads(found.encode(taken))["cells"][1]["outputs"] == [output]
    assert found.encode(text) == nbformat.write(
        top, Style()
    )  # and the notebook's own file is as it was

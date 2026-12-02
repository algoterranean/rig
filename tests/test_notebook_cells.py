"""The text of a notebook buffer (ALG-44, doc/NOTEBOOKS.md section 3): which
cells a text has, and the text for cells."""

from __future__ import annotations

import pytest

from rig.notebook import cells
from rig.notebook.cells import Cell


def test_the_text_of_cells_and_back() -> None:
    parts = [
        ("markdown", "k.1", "# Title\n\nWords."),
        ("code", "k.2", "x = 1"),
        ("raw", "k.3", ""),
        ("code", "k.4", "a\n"),
    ]
    text = cells.text_of(parts)
    assert text.split("\n") == [
        "# %% [markdown] k.1", "# Title", "", "Words.",
        "# %% [code] k.2", "x = 1",
        "# %% [raw] k.3", "",
        "# %% [code] k.4", "a", "",
    ]  # fmt: skip
    found = cells.parse(text)
    assert [(c.kind, c.handle, c.source) for c in found] == parts
    assert [(c.marker, c.first, c.last) for c in found] == [
        (1, 2, 4),
        (5, 6, 6),
        (7, 8, 8),
        (9, 10, 11),
    ]


def test_an_empty_text_has_no_cells_and_a_text_without_markers_is_one_cell() -> None:
    assert cells.parse("") == []
    assert cells.parse("x = 1\ny = 2") == [Cell("code", "", 0, 1, 2, "x = 1\ny = 2")]


def test_text_above_the_first_marker_is_a_cell_of_its_own() -> None:
    found = cells.parse("stray\n# %% [code] k.1\nx")
    assert [(c.kind, c.handle, c.marker, c.source) for c in found] == [
        ("code", "", 0, "stray"),
        ("code", "k.1", 2, "x"),
    ]
    assert found[0].start == 1 and found[0].end == 1


def test_a_marker_with_nothing_after_it_is_a_cell_with_no_lines() -> None:
    found = cells.parse("# %% [code] k.1\n# %% [markdown] k.2")
    assert [(c.source, c.first, c.last, c.start, c.end) for c in found] == [
        ("", 2, 1, 1, 1),
        ("", 3, 2, 2, 2),
    ]


@pytest.mark.parametrize(
    ("line", "is_one"),
    [
        ("# %% [code] k7.3", True),
        ("# %% [markdown]", True),
        ("# %% [raw] a-b_c.12  ", True),
        ("# %%", False),  # jupytext's own marker: a cell here always names its kind
        ("# %% [python] k.1", False),
        ("# %% [code] two words", False),
        (" # %% [code] k.1", False),
        ("x = 1  # %% [code] k.1", False),
        ("#%% [code] k.1", False),
    ],
)
def test_what_is_a_marker(line: str, is_one: bool) -> None:
    assert cells.is_marker(line) is is_one
    assert cells.has_marker("above\n" + line + "\nbelow") is is_one


def test_the_cell_that_a_line_belongs_to() -> None:
    found = cells.parse("# %% [code] k.1\na\nb\n# %% [code] k.2\n# %% [code] k.3\nc")
    assert [cells.cell_at(found, line) for line in range(1, 7)] == [0, 0, 0, 1, 2, 2]
    assert cells.cell_at(found, 7) is None and cells.cell_at([], 1) is None

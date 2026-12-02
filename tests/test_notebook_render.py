"""The outputs of a notebook's cell as what is drawn below it (ALG-44,
doc/NOTEBOOKS.md section 5), and text with ANSI colour codes as runs."""

from __future__ import annotations

import base64
import json
from pathlib import Path
from typing import Any

from rig.notebook import ansi, render

DATA = Path(__file__).parent / "data" / "notebooks"
PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAgAAAAECAYAAACzzX7wAAAAEklEQVR4nGNgYGD4TwCPKAUAfGE/wZrkl5UAAAAASUVORK5CYII="
)


def made(outputs: list[Any], rows: int = 0) -> tuple[list[dict[str, Any]], list[tuple[bytes, str]]]:
    images: list[tuple[bytes, str]] = []

    def register(data: bytes, mime: str) -> int:
        images.append((data, mime))
        return 100 + len(images)

    return render.blocks(outputs, rows=rows, images=register), images


def texts(blocks: list[dict[str, Any]]) -> list[str]:
    return [
        "".join(text for text, _ in row)
        for block in blocks
        if block["t"] == "text"
        for row in block["rows"]
    ]


# -- ANSI ---------------------------------------------------------------------------------------


def test_colour_codes_become_faces_and_are_not_text() -> None:
    found = ansi.rows(
        "plain \x1b[31mred\x1b[1m bold\x1b[0m off\n\x1b[38;5;200;48;2;1;2;3mx\x1b[39;49my"
    )
    assert found.rows == [
        [("plain ", ""), ("red", "term:1::0"), (" bold", "term:1::1"), (" off", "")],
        [("x", "term:200:#010203:0"), ("y", "")],
    ]


def test_a_newline_at_the_end_starts_no_row_and_an_empty_line_is_a_row() -> None:
    assert ansi.rows("a\n\nb\n").rows == [[("a", "")], [], [("b", "")]]
    assert ansi.rows("").rows == [] and ansi.rows("\n").rows == [[]]


def test_other_escapes_and_control_characters_never_reach_a_row() -> None:
    hostile = "a\x1b]0;title\x07b\x1b[2Jc\x1b[?25ld\x00\x07\x7f\x9be\x1bcf"
    assert ansi.rows(hostile).rows == [[("abcdef", "")]]
    assert ansi.strip(hostile + "\r\n\x1b[31mred") == "abcdef\nred"


def test_a_carriage_return_starts_the_row_again_as_a_progress_bar_needs() -> None:
    assert ansi.rows("10%\r50%\r100%\nnext\r\nlast").rows == [
        [("100%", "")],
        [("next", "")],
        [("last", "")],
    ]
    assert ansi.rows("ab\bc\tx").rows == [[("ac      x", "")]]


def test_rows_past_the_limit_are_counted_and_a_long_row_is_cut() -> None:
    found = ansi.rows("1\n2\n3\n4\n5", limit=2, width=0)
    assert found.rows == [[("1", "")], [("2", "")]] and found.dropped == 3
    assert ansi.rows("abcdefgh", width=3).rows == [[("abc…", "")]]


# -- outputs --------------------------------------------------------------------------------------


def test_a_stream_is_rows_of_text_and_stderr_has_its_own_face() -> None:
    blocks, _ = made([
        {"output_type": "stream", "name": "stdout", "text": ["one\n", "two\n"]},
        {"output_type": "stream", "name": "stderr", "text": "bad\n"},
    ])  # fmt: skip
    assert [(b["face"], texts([b])) for b in blocks] == [
        (render.OUTPUT, ["one", "two"]),
        (render.STDERR, ["bad"]),
    ]


def test_an_error_is_its_traceback_with_its_colours() -> None:
    blocks, _ = made([{
        "output_type": "error", "ename": "ZeroDivisionError", "evalue": "division by zero",
        "traceback": ["\x1b[31mZeroDivisionError\x1b[39m: division by zero", "  at f"],
    }])  # fmt: skip
    assert blocks[0]["face"] == render.ERROR
    assert blocks[0]["rows"][0] == [("ZeroDivisionError", "term:1::0"), (": division by zero", "")]
    # An error that has no traceback says what it is.
    bare, _ = made([{"output_type": "error", "ename": "E", "evalue": "v", "traceback": []}])
    assert texts(bare) == ["E: v"]


def test_an_image_is_taken_before_text_and_html_is_never_drawn() -> None:
    data = {
        "text/html": "<img src=x onerror=alert(1)>",
        "image/png": base64.b64encode(PNG).decode(),
        "text/plain": "<Figure>",
    }
    blocks, images = made([{"output_type": "display_data", "data": data, "metadata": {}}])
    assert blocks == [{"t": "image", "image": 101, "alt": "image/png 8×4"}]
    assert images == [(PNG, "image/png")]
    # With no image, the plain text is shown, and with only HTML a note names the form.
    plain, _ = made(
        [{"output_type": "execute_result", "data": {"text/html": "<b>x</b>", "text/plain": "x"}}]
    )
    assert texts(plain) == ["x"]
    only, _ = made(
        [
            {
                "output_type": "display_data",
                "data": {"text/html": "<b>x</b>", "application/javascript": "x()"},
            }
        ]
    )
    assert texts(only) == ["[application/javascript, text/html: not shown]"]
    assert only[0]["rows"][0][0][1] == render.NOTE


def test_the_size_that_a_kernel_gave_is_the_size_that_an_image_is_drawn_at() -> None:
    output = {
        "output_type": "display_data",
        "data": {"image/png": base64.b64encode(PNG).decode()},
        "metadata": {"image/png": {"width": 4, "height": 2}},
    }
    blocks, _ = made([output])
    assert blocks == [{"t": "image", "image": 101, "width": 4, "height": 2, "alt": "image/png 4×2"}]


def test_an_svg_is_an_image_of_its_text_and_a_broken_image_falls_back() -> None:
    svg = ['<svg xmlns="http://www.w3.org/2000/svg">', "<rect/></svg>"]
    blocks, images = made(
        [{"output_type": "display_data", "data": {"image/svg+xml": svg, "text/plain": "<SVG>"}}]
    )
    assert blocks == [{"t": "image", "image": 101, "alt": "image/svg+xml"}]
    assert images == [("".join(svg).encode(), "image/svg+xml")]
    empty, images = made(
        [{"output_type": "display_data", "data": {"image/png": "", "text/plain": "fallback"}}]
    )
    assert texts(empty) == ["fallback"] and images == []


def test_json_and_other_text_forms_are_shown_as_text() -> None:
    blocks, _ = made([{"output_type": "display_data", "data": {"application/json": {"a": [1, 2]}}}])
    assert texts(blocks) == ["{", '  "a": [', "    1,", "    2", "  ]", "}"]
    blocks, _ = made([{"output_type": "display_data", "data": {"text/markdown": "# Title"}}])
    assert texts(blocks) == ["# Title"]


def test_rows_past_the_limit_are_left_out_with_a_note() -> None:
    output = {
        "output_type": "stream",
        "name": "stdout",
        "text": "".join(f"{n}\n" for n in range(1, 101)),
    }
    blocks, _ = made([output], rows=3)
    assert texts(blocks) == ["1", "2", "3", "… 97 more rows: notebook.show_output"]
    assert len(made([output], rows=0)[0][0]["rows"]) == 100


def test_what_is_not_an_output_is_left_out() -> None:
    assert made(
        [
            None,
            "x",
            {"output_type": "widget"},
            {"output_type": "stream", "text": ""},
            {"output_type": "display_data", "data": {}},
        ]
    ) == ([], [])


def test_outputs_as_plain_text_have_everything_but_colour() -> None:
    outputs = [
        {
            "output_type": "stream",
            "name": "stdout",
            "text": "".join(f"{n}\n" for n in range(1, 101)),
        },
        {"output_type": "error", "ename": "E", "evalue": "v", "traceback": ["\x1b[31mE\x1b[0m: v"]},
        {"output_type": "execute_result", "data": {"text/html": "<b>x</b>", "text/plain": "x"}},
        {"output_type": "display_data", "data": {"image/png": "AAAA"}},
    ]
    text = render.plain(outputs)
    assert text.split("\n")[:2] == ["1", "2"] and text.split("\n")[99:] == [
        "100",
        "E: v",
        "x",
        "[image/png]",
    ]


def test_the_outputs_that_jupyter_wrote() -> None:
    top = json.loads((DATA / "jupyter.ipynb").read_bytes())
    by_cell = [made(cell.get("outputs", [])) for cell in top["cells"]]
    kinds = [[block["t"] for block in blocks] for blocks, _ in by_cell]
    assert kinds == [
        [],
        ["text", "text"],
        ["text", "text"],
        ["text"],
        ["image"],
        ["image"],
        ["text"],
        [],
        [],
        [],
    ]
    assert texts(by_cell[1][0]) == ["the answer is 42", "42"]
    assert by_cell[3][0][0]["face"] == render.ERROR
    assert any(face.startswith("term:") for row in by_cell[3][0][0]["rows"] for _, face in row)
    assert by_cell[4][0][0]["alt"].startswith("image/png ") and by_cell[4][1][0][0].startswith(
        b"\x89PNG"
    )
    assert by_cell[5][1][0][1] == "image/svg+xml"
    # The table has an HTML form, and what is shown is its plain text.
    assert texts(by_cell[6][0])[0].split() == ["a", "b"]

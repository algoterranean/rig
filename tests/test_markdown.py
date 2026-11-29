"""Markdown parsed into a document to draw (doc/PREVIEW.md): the blocks, what
is written in them, and where each piece is in the source."""

from __future__ import annotations

from typing import Any

from rig.markdown import parse


def one(text: str) -> dict[str, Any]:
    blocks = parse(text)
    assert len(blocks) == 1, blocks
    return blocks[0]


def inlines(text: str) -> list[Any]:
    block = one(text)
    assert block["t"] == "p"
    return block["c"]


def kinds(text: str) -> list[str]:
    return [block["t"] for block in parse(text)]


# -- blocks -----------------------------------------------------------------


def test_nothing_is_no_blocks() -> None:
    assert parse("") == []
    assert parse("\n\n  \n") == []


def test_a_paragraph_has_the_line_it_starts_on() -> None:
    blocks = parse("\none\ntwo\n\nthree")
    assert [(b["t"], b["line"]) for b in blocks] == [("p", 2), ("p", 5)]
    assert blocks[0]["c"] == [["t", "one", 2, 0], ["t", "\n", 2, 3], ["t", "two", 3, 0]]


def test_headings_of_both_kinds() -> None:
    blocks = parse("# One\n\n### Three ###\n\nTwo\n---\nOne again\n===")
    assert [(b["level"], b["line"]) for b in blocks] == [(1, 1), (3, 3), (2, 5), (1, 7)]
    assert blocks[1]["c"] == [["t", "Three", 3, 4]]
    assert kinds("#not a heading") == ["p"]
    assert one("#")["c"] == []


def test_a_heading_has_a_name_that_a_link_can_reach() -> None:
    blocks = parse("# Hello, *World*!\n\n## API (v2)\n\n## API (v2)")
    assert [b["id"] for b in blocks] == ["hello-world", "api-v2", "api-v2-1"]
    # A name that was made by adding a number is taken, for a heading written so.
    blocks = parse("# A\n\n# A\n\n# A-1\n\n# A")
    assert [b["id"] for b in blocks] == ["a", "a-1", "a-1-1", "a-2"]


def test_rules() -> None:
    assert kinds("***\n\n- - -\n\n___") == ["rule", "rule", "rule"]
    assert kinds("--") == ["p"]


def test_a_fence_keeps_its_text_and_says_where_each_line_is() -> None:
    block = one("```python title\nx = 1\n\n  y = *2*\n```")
    assert block == {
        "t": "code", "line": 1, "first": 2, "lang": "python",
        "text": "x = 1\n\n  y = *2*", "cols": [0, 0, 0],
    }  # fmt: skip
    assert one("~~~\n```\n~~~")["text"] == "```"
    assert one("````\n```\n````")["text"] == "```"
    # A fence that is never closed goes on to the end.
    assert one("```\na\nb")["text"] == "a\nb"
    # One that is indented loses that much from each line.
    block = one("  ```\n  a\n    b\n  ```")
    assert (block["text"], block["cols"]) == ("a\n  b", [2, 2])


def test_text_indented_by_four_is_code() -> None:
    block = one("    a\n\n      b\n")
    assert (block["t"], block["text"], block["first"], block["cols"]) == (
        "code",
        "a\n\n  b",
        1,
        [4, 0, 4],
    )
    # But not in the middle of a paragraph.
    assert kinds("a\n    b") == ["p"]


def test_a_quotation_holds_blocks_and_goes_on_without_its_mark() -> None:
    block = one("> # H\n> one\ntwo\n>\n> - item")
    assert block["t"] == "quote"
    assert [(b["t"], b["line"]) for b in block["c"]] == [("heading", 1), ("p", 2), ("list", 5)]
    assert block["c"][1]["c"] == [["t", "one", 2, 2], ["t", "\n", 2, 5], ["t", "two", 3, 0]]
    assert kinds("> a\n\nb") == ["quote", "p"]


def test_a_list_of_bullets() -> None:
    block = one("- a\n- b\n  c\n- d")
    assert (block["ordered"], block["tight"], len(block["c"])) == (False, True, 3)
    assert block["c"][1]["c"][0]["c"] == [["t", "b", 2, 2], ["t", "\n", 2, 3], ["t", "c", 3, 2]]
    # Another bullet is another list.
    assert kinds("- a\n* b") == ["list", "list"]


def test_a_numbered_list_says_where_it_starts() -> None:
    block = one("3. a\n4. b")
    assert (block["ordered"], block["start"], len(block["c"])) == (True, 3, 2)
    assert "start" not in one("1. a\n2. b")
    assert block["c"][0]["c"][0]["c"] == [["t", "a", 1, 3]]


def test_lists_inside_lists() -> None:
    block = one("- a\n  - b\n    - c\n- d")
    assert len(block["c"]) == 2
    inner = block["c"][0]["c"][1]
    assert (inner["t"], inner["line"]) == ("list", 2)
    assert inner["c"][0]["c"][1]["c"][0]["c"][0]["c"] == [["t", "c", 3, 6]]


def test_a_list_is_loose_when_blank_lines_part_its_items() -> None:
    assert one("- a\n- b")["tight"]
    assert not one("- a\n\n- b")["tight"]
    assert not one("- a\n\n  b\n- c")["tight"]
    # A blank line inside a list in an item is that list's.
    block = one("- a\n  - b\n\n  - c\n- d")
    assert block["tight"]
    assert not block["c"][0]["c"][1]["tight"]
    # And one after the last item is nobody's.
    assert parse("- a\n- b\n\npara")[0]["tight"]


def test_an_item_holds_code_and_paragraphs() -> None:
    block = one("1. a\n\n   ```\n   code\n   ```\n\n   b")
    item = block["c"][0]
    assert [b["t"] for b in item["c"]] == ["p", "code", "p"]
    assert (item["c"][1]["text"], item["c"][1]["cols"]) == ("code", [3])


def test_tasks() -> None:
    items = one("- [ ] todo\n- [x] done\n- plain")["c"]
    assert [item.get("task") for item in items] == [False, True, None]
    assert items[0]["c"][0]["c"] == [["t", "todo", 1, 6]]


def test_a_table() -> None:
    block = one("| a | b | c |\n|:--|:-:|--:|\n| 1 | **2** |\n| x \\| y | z | w | more |")
    assert block["t"] == "table"
    assert block["align"] == ["left", "center", "right"]
    assert block["head"] == [[["t", "a", 1, 2]], [["t", "b", 1, 6]], [["t", "c", 1, 10]]]
    assert [row["line"] for row in block["rows"]] == [3, 4]
    assert block["rows"][0]["c"] == [[["t", "1", 3, 2]], [["strong", [["t", "2", 3, 8]]]], []]
    # A bar with a backslash before it is not the end of a cell, and a cell too many is dropped.
    assert block["rows"][1]["c"][0] == [["t", "x ", 4, 2], ["t", "| y", 4, 5]]
    assert len(block["rows"][1]["c"]) == 3


def test_a_table_without_bars_at_its_edges_and_after_a_paragraph() -> None:
    blocks = parse("intro\na | b\n--|--\n1 | 2\n\nafter")
    assert [b["t"] for b in blocks] == ["p", "table", "p"]
    assert blocks[1]["rows"][0]["c"] == [[["t", "1", 4, 0]], [["t", "2", 4, 4]]]
    # The row under the heading must have as many cells as the heading.
    assert kinds("a | b\n---") == ["heading"]


def test_html_is_shown_as_the_text_it_is() -> None:
    block = one("<div onclick='x()'>\n<script>alert(1)</script>\n</div>")
    assert block["t"] == "html"
    assert block["text"] == "<div onclick='x()'>\n<script>alert(1)</script>\n</div>"
    assert inlines("a <b>bold</b> <img src=x onerror=y>") == [
        ["t", "a <b>bold</b> <img src=x onerror=y>", 1, 0]
    ]


def test_a_comment_is_left_out() -> None:
    assert kinds("<!-- a\nb -->\n\ntext") == ["p"]
    assert inlines("a <!-- b --> c") == [["t", "a ", 1, 0], ["t", " c", 1, 12]]
    # One with something after it is not only a comment.
    assert kinds("<!-- a --> <p>") == ["html"]


def test_settings_at_the_top_are_shown_as_they_are() -> None:
    blocks = parse("---\ntitle: T\ntags: [a]\n---\n\n# H")
    assert blocks[0] == {
        "t": "front",
        "line": 1,
        "first": 2,
        "text": "title: T\ntags: [a]",
        "cols": [0, 0],
    }
    assert blocks[1]["t"] == "heading"
    # Only at the very top.
    assert kinds("a\n\n---\nb: c\n---")[0] == "p"
    assert "front" not in kinds("\n---\nb: c\n---")


# -- what is written in a block ------------------------------------------------


def test_emphasis() -> None:
    assert inlines("*a* **b** ***c*** _d_ __e__") == [
        ["em", [["t", "a", 1, 1]]], ["t", " ", 1, 3],
        ["strong", [["t", "b", 1, 6]]], ["t", " ", 1, 9],
        ["em", [["strong", [["t", "c", 1, 13]]]]], ["t", " ", 1, 17],
        ["em", [["t", "d", 1, 19]]], ["t", " ", 1, 21],
        ["strong", [["t", "e", 1, 24]]],
    ]  # fmt: skip
    assert inlines("**a *b* c**") == [
        ["strong", [["t", "a ", 1, 2], ["em", [["t", "b", 1, 5]]], ["t", " c", 1, 7]]]
    ]


def test_marks_that_mark_nothing_are_text() -> None:
    assert inlines("a * b * c") == [["t", "a * b * c", 1, 0]]
    assert inlines("snake_case_name") == [["t", "snake_case_name", 1, 0]]
    assert inlines("2*3*4") == [["t", "2", 1, 0], ["em", [["t", "3", 1, 2]]], ["t", "4", 1, 4]]
    assert inlines("**open") == [["t", "**open", 1, 0]]
    assert inlines("\\*not\\*") == [["t", "*not", 1, 1], ["t", "*", 1, 6]]


def test_struck_out() -> None:
    assert inlines("~~a~~ ~b~ ~~~c~~~") == [
        ["del", [["t", "a", 1, 2]]], ["t", " ", 1, 5],
        ["del", [["t", "b", 1, 7]]], ["t", " ~~~c~~~", 1, 9],
    ]  # fmt: skip


def test_code_in_a_line() -> None:
    assert inlines("a `b*c*` d") == [
        ["t", "a ", 1, 0], ["code", [["t", "b*c*", 1, 3]]], ["t", " d", 1, 8],
    ]  # fmt: skip
    assert inlines("`` a`b ``") == [["code", [["t", "a`b", 1, 3]]]]
    assert inlines("`open") == [["t", "`open", 1, 0]]


def test_code_that_goes_over_the_end_of_a_line_has_a_place_on_each() -> None:
    # A click on `two` is a place on the second line, not on the first.
    assert inlines("a `one\n  two` b") == [
        ["t", "a ", 1, 0],
        ["code", [["t", "one", 1, 3], ["t", " ", 1, 6], ["t", "two", 2, 2]]],
        ["t", " b", 2, 6],
    ]
    assert one("`a\nb`\n---")["id"] == "a-b"


def test_links() -> None:
    assert inlines('[text](http://x.y/a_(b) "A title")') == [
        ["a", "http://x.y/a_(b)", "A title", [["t", "text", 1, 1]]]
    ]
    assert inlines("[*a*](<b c>)") == [["a", "b c", "", [["em", [["t", "a", 1, 2]]]]]]
    assert inlines("<https://x.y> <me@x.y>") == [
        ["a", "https://x.y", "", [["t", "https://x.y", 1, 1]]],
        ["t", " ", 1, 13],
        ["a", "mailto:me@x.y", "", [["t", "me@x.y", 1, 15]]],
    ]
    assert inlines("[not a link] (x)") == [["t", "[not a link] (x)", 1, 0]]


def test_links_by_name() -> None:
    blocks = parse("[a][one] [Two][] [two] [three]\n\n[one]: /1 'First'\n[TWO]: </2>")
    assert len(blocks) == 1
    assert blocks[0]["c"] == [
        ["a", "/1", "First", [["t", "a", 1, 1]]], ["t", " ", 1, 8],
        ["a", "/2", "", [["t", "Two", 1, 10]]], ["t", " ", 1, 16],
        ["a", "/2", "", [["t", "two", 1, 18]]], ["t", " [three]", 1, 22],
    ]  # fmt: skip


def test_an_address_written_out_is_a_link() -> None:
    assert inlines("see https://x.y/a?b=1. And (www.x.y/z).") == [
        ["t", "see ", 1, 0],
        ["a", "https://x.y/a?b=1", "", [["t", "https://x.y/a?b=1", 1, 4]]],
        ["t", ". And (", 1, 21],
        ["a", "http://www.x.y/z", "", [["t", "www.x.y/z", 1, 28]]],
        ["t", ").", 1, 37],
    ]
    assert inlines("xhttp://a.b") == [["t", "xhttp://a.b", 1, 0]]


def test_images() -> None:
    assert inlines('![a *b*](pic.png "T") ![r]\n\n[r]: other.svg') == [
        ["img", "pic.png", "a b", "T", 1, 0],
        ["t", " ", 1, 21],
        ["img", "other.svg", "r", "", 1, 22],
    ]
    # An image may be what a link shows.
    assert inlines("[![a](p.png)](http://x.y)") == [
        ["a", "http://x.y", "", [["img", "p.png", "a", "", 1, 1]]]
    ]


def test_breaks_and_entities() -> None:
    assert inlines("a  \nb\\\nc<br>d") == [
        ["t", "a", 1, 0], ["br"], ["t", "b", 2, 0], ["br"], ["t", "c", 3, 0], ["br"], ["t", "d", 3, 5],
    ]  # fmt: skip
    assert inlines("&amp; &#65; &copy; &nosuch; &") == [
        ["t", "&", 1, 0], ["t", " ", 1, 5], ["t", "A", 1, 6], ["t", " ", 1, 11],
        ["t", "©", 1, 12], ["t", " &nosuch; &", 1, 18],
    ]  # fmt: skip


def test_places_are_those_of_the_source_inside_containers() -> None:
    # The offset is in the whole line, whatever the text is inside.
    block = one("> - one\n>   two *x*")
    paragraph = block["c"][0]["c"][0]["c"][0]
    assert paragraph["c"] == [
        ["t", "one", 1, 4], ["t", "\n", 1, 7], ["t", "two ", 2, 4], ["em", [["t", "x", 2, 9]]],
    ]  # fmt: skip
    # Offsets count characters, of which one outside the first plane is one.
    assert inlines("\U0001f600 *a*") == [["t", "\U0001f600 ", 1, 0], ["em", [["t", "a", 1, 3]]]]


def test_a_long_document_is_parsed_quickly_enough() -> None:
    import time

    text = "# H\n\nSome *text* with `code` and [a link](x).\n\n- a\n- b\n\n```\ncode\n```\n\n" * 400
    start = time.perf_counter()
    blocks = parse(text)
    assert len(blocks) == 1600
    assert time.perf_counter() - start < 2.0

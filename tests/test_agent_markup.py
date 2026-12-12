"""The Markdown of an agent's message, drawn in its conversation (doc/ACP.md 10.7)."""

from __future__ import annotations

from typing import Any

from rig.agent import markup
from rig.agent.markup import BULLET, QUOTE_BAR, RULE, Chunks, marks, open_at_end


def shown(text: str, found: list[tuple[int, int, dict[str, Any]]]) -> str:
    """TEXT as a reader sees it: what is hidden left out, and the text that is
    drawn before a span put in its place."""
    hidden = [False] * len(text)
    before: dict[int, list[str]] = {}
    for start, end, props in found:
        if props.get("invisible"):
            for at in range(start, end):
                hidden[at] = True
        if props.get("before_text"):
            before.setdefault(start, []).append(props["before_text"])
    out: list[str] = []
    for at, ch in enumerate(text):
        out += before.get(at, [])
        if not hidden[at]:
            out.append(ch)
    out += before.get(len(text), [])
    return "".join(out)


def faced(text: str, found: list[tuple[int, int, dict[str, Any]]]) -> list[tuple[str, str]]:
    """The pieces of TEXT that have a face, and the face, where nothing hides them."""
    return [
        (text[a:b], props["face"])
        for a, b, props in found
        if "face" in props and not props.get("invisible") and a < b
    ]


def draw(text: str, *, streaming: bool = False) -> str:
    return shown(text, marks(text, streaming=streaming))


def test_the_markup_of_text_is_hidden_and_what_it_marks_has_a_face() -> None:
    text = "Here's **bold**, *italic*, ~~gone~~ and `code`."
    found = marks(text)
    assert shown(text, found) == "Here's bold, italic, gone and code."
    assert faced(text, found) == [
        ("bold", "bold"),
        ("italic", "italic"),
        ("gone", "agent-strike"),
        ("code", "agent-code"),
    ]


def test_a_link_shows_its_text_and_says_where_it_leads() -> None:
    text = 'See [the docs](https://example.com/a "Title"), <https://b.org> and https://c.net.'
    found = marks(text)
    assert shown(text, found) == "See the docs, https://b.org and https://c.net."
    assert ("the docs", "link") in faced(text, found)
    assert ("https://b.org", "link") in faced(text, found)
    helps = {text[a:b]: props["help"] for a, b, props in found if "help" in props}
    assert helps["the docs"] == "https://example.com/a"


def test_lists_have_bullets_and_keep_their_numbers_and_indent() -> None:
    text = "- **One:** first\n  more of it\n- two\n  1. nested\n  2. again\n- [ ] to do\n- [x] done"
    assert draw(text) == (
        f"{BULLET} One: first\n  more of it\n{BULLET} two\n  1. nested\n  2. again\n☐ to do\n☑ done"
    )
    assert ("1.", "agent-mark") in faced(text, marks(text))


def test_headings_quotes_and_rules() -> None:
    assert draw("## A heading ##\ntext") == "A heading\ntext"
    assert ("A heading", "agent-heading") in faced("## A heading", marks("## A heading"))
    assert draw("Title\n=====\n\nafter") == "Title\n\n\nafter"
    assert draw("> quoted **b**\n> more") == f"{QUOTE_BAR} quoted b\n{QUOTE_BAR} more"
    assert draw("above\n\n---\n\nbelow") == f"above\n\n{RULE}\n\nbelow"


def test_a_code_block_keeps_its_text_and_hides_its_fences() -> None:
    text = "Run:\n\n```python\nx = **1**\n```\n\nDone."
    found = marks(text)
    assert shown(text, found) == "Run:\n\npython\nx = **1**\n\n\nDone."
    # Each of its lines has the ground of a code block, the fences too.
    grounded = [text[a : text.index("\n", a)] for a, _, props in found if "line" in props]
    assert grounded == ["```python", "x = **1**", "```"]
    assert ("python", "agent-mark") in faced(text, found)


def test_what_is_not_known_is_left_as_it_was_written() -> None:
    # A table and HTML are as written, in a font of fixed widths, so that a
    # table's columns line up: each of their lines has the face.
    literal = {"line": {"face": "agent-literal"}}
    table = "| a | b |\n|---|---|\n| **1** | 2 |"
    assert marks(table) == [(0, 0, literal), (10, 10, literal), (20, 20, literal)]
    html = "Hi\n\n<div>\nthere\n</div>\n\nBye"
    found = marks(html)
    assert [html[a : html.index("\n", a)] for a, _, props in found if props == literal] == [
        "<div>",
        "there",
        "</div>",
    ]
    # Escapes and entities are drawn as what they stand for.
    assert draw("a \\*star\\* &amp; &copy; b") == "a *star* & © b"
    # Space at the end of a line hides nothing, and needs no span.
    assert marks("one  \ntwo") == []
    assert draw("![a cat](cat.png)") == "[a cat]"


def test_open_markup_at_the_end_of_a_message_that_is_arriving() -> None:
    # The markup that opens is hidden at once, and the text is in its face.
    assert draw("Here's **bol", streaming=True) == "Here's bol"
    assert ("bol", "bold") in faced("Here's **bol", marks("Here's **bol", streaming=True))
    assert draw("see [the docs](https://exa", streaming=True) == "see the docs"
    assert draw("run `ls -", streaming=True) == "run ls -"
    assert draw("x ~~old", streaming=True) == "x old"
    # Once the message has ended, what is open is text.
    assert draw("Here's **bol") == "Here's **bol"
    assert open_at_end("Here's **bol") and not open_at_end("Here's **bold**")
    # Only the last chunk is closed, and nothing in a code block.
    assert draw("a **b\n\nc", streaming=True) == "a **b\n\nc"
    assert draw("```\nx **y", streaming=True) == "\nx **y"
    assert not open_at_end("```\nx **y")


def test_a_message_is_cut_into_chunks_at_blank_lines() -> None:
    text = "one\n\ntwo\n  three\n\n  indented goes on\n\n```\na\n\nb\n```\n\nlast"
    starts = [text[a:b] for a, b in Chunks().cut(text)]
    assert starts == [
        "one\n\n",
        "two\n  three\n\n  indented goes on\n\n",
        "```\na\n\nb\n```\n\n",
        "last",
    ]


def test_chunks_look_only_at_what_arrived_since() -> None:
    chunks = Chunks()
    whole = "first **one**\n\nsecond `two`\n\nthird"
    for end in range(1, len(whole) + 1):
        # A message that grows a character at a time is cut as it is when it is whole.
        assert chunks.cut(whole[:end]) == Chunks().cut(whole[:end])
    assert marks(whole, chunks=chunks) == marks(whole)
    # A text that does not go on from the last is cut afresh.
    assert chunks.cut("other\n\ntext") == [(0, 7), (7, 11)]


def test_a_chunk_that_is_too_long_is_left_as_it_was_written() -> None:
    long = "**x** " * (markup.CHUNK_LIMIT // 6 + 1)
    assert marks(long) == []
    assert draw(f"**y**\n\n{long}").startswith("y\n\n**x**")

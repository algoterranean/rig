"""The content blocks that a prompt becomes (doc/ACP.md 12.1): its words, a
link for each file that it names, and the text that was selected.  No engine
and no agent is needed."""

from __future__ import annotations

from pathlib import Path

import pytest

from rig.agent.context import Prompt, Selection, marked, selection_block, token


@pytest.fixture
def root(tmp_path: Path) -> Path:
    (tmp_path / "rig").mkdir()
    (tmp_path / "rig" / "git.py").write_text("one\ntwo\nthree\n")
    (tmp_path / "notes.txt").write_text("hello\n")
    return tmp_path


def link(root: Path, name: str) -> dict[str, str]:
    return {"type": "resource_link", "uri": (root / name).as_uri(), "name": name}


def test_a_prompt_of_words_is_one_block_of_text(root: Path) -> None:
    assert Prompt("Why does it fail?").blocks(root) == [
        {"type": "text", "text": "Why does it fail?"}
    ]


def test_a_token_becomes_a_link_to_the_file(root: Path) -> None:
    blocks = Prompt("Read @rig/git.py and say what it does").blocks(root)
    assert blocks == [
        {"type": "text", "text": "Read "},
        link(root, "rig/git.py"),
        {"type": "text", "text": " and say what it does"},
    ]
    assert blocks[1]["uri"].startswith("file:///")


def test_what_ends_a_sentence_is_not_part_of_the_name(root: Path) -> None:
    assert Prompt("Look at @notes.txt.").blocks(root) == [
        {"type": "text", "text": "Look at "},
        link(root, "notes.txt"),
        {"type": "text", "text": "."},
    ]


def test_a_token_that_names_no_file_stays_words(root: Path) -> None:
    text = "Ask @someone, or write to a@b.example, about @missing.py"
    assert Prompt(text).blocks(root) == [{"type": "text", "text": text}]


def test_a_prompt_that_is_only_a_token(root: Path) -> None:
    assert Prompt("@notes.txt ").blocks(root) == [link(root, "notes.txt")]


def test_a_file_outside_the_project_is_named_by_its_path(root: Path, tmp_path: Path) -> None:
    other = tmp_path.parent / f"{tmp_path.name}-other.txt"
    other.write_text("x")
    try:
        assert token(other, root) == f"@{other}"
        assert Prompt(f"See {token(other, root)}").blocks(root)[1] == {
            "type": "resource_link",
            "uri": other.as_uri(),
            "name": str(other),
        }
    finally:
        other.unlink()


def selection(root: Path, text: str = "two\nthree\n") -> Selection:
    return Selection("rig/git.py", (root / "rig" / "git.py").as_uri(), 2, 3, text)


def test_a_selection_is_a_resource_for_an_agent_that_takes_one(root: Path) -> None:
    found = selection(root)
    assert found.token == "@rig/git.py:2-3"
    prompt = Prompt(f"Explain {found.token} please", {found.token: found})
    assert prompt.blocks(root, embedded=True) == [
        {"type": "text", "text": "Explain "},
        {
            "type": "resource",
            "resource": {"uri": f"{(root / 'rig/git.py').as_uri()}#L2-L3", "text": "two\nthree\n"},
        },
        {"type": "text", "text": " please"},
    ]


def test_a_selection_is_fenced_text_for_any_other_agent(root: Path) -> None:
    found = selection(root)
    prompt = Prompt(f"Explain {found.token}", {found.token: found})
    assert prompt.blocks(root) == [
        {"type": "text", "text": "Explain "},
        {"type": "text", "text": "\nrig/git.py, lines 2 to 3:\n```\ntwo\nthree\n```\n"},
    ]


def test_the_fence_is_longer_than_any_in_the_text(root: Path) -> None:
    found = Selection("a.md", "file:///a.md", 4, 4, "```sh\nls\n```")
    assert found.token == "@a.md:4"
    block = selection_block(found, embedded=False)
    assert block["text"] == "\na.md, line 4:\n````\n```sh\nls\n```\n````\n"


def test_a_token_of_a_selection_that_was_not_kept_is_a_link_or_words(root: Path) -> None:
    # The token was typed, and nothing was attached under it.
    assert Prompt("Explain @rig/git.py:2-3").blocks(root) == [
        {"type": "text", "text": "Explain @rig/git.py:2-3"}
    ]


def test_what_the_option_attaches_comes_after_the_words(root: Path) -> None:
    file = root / "rig" / "git.py"
    prompt = Prompt("Fix it", files=(file,), extra=(selection(root),))
    assert prompt.blocks(root, embedded=True) == [
        {"type": "text", "text": "Fix it"},
        link(root, "rig/git.py"),
        {
            "type": "resource",
            "resource": {"uri": f"{file.as_uri()}#L2-L3", "text": "two\nthree\n"},
        },
    ]
    assert prompt.shown(root) == "Fix it\n\nAttached: rig/git.py, lines 2 to 3 of rig/git.py"
    assert Prompt("Fix it").shown(root) == "Fix it"


def test_a_file_that_is_named_is_not_linked_twice(root: Path) -> None:
    prompt = Prompt("Fix @rig/git.py", files=(root / "rig" / "git.py",))
    assert prompt.blocks(root) == [{"type": "text", "text": "Fix "}, link(root, "rig/git.py")]


def test_a_name_with_white_space_is_between_quotes(root: Path) -> None:
    file = root / "my notes.txt"
    file.write_text("x\n")
    assert token(file, root) == '@"my notes.txt"'
    assert Prompt('Read @"my notes.txt", then stop').blocks(root) == [
        {"type": "text", "text": "Read "},
        link(root, "my notes.txt"),
        {"type": "text", "text": ", then stop"},
    ]
    # A selection in such a file is found by its token too.
    found = Selection("my notes.txt", file.as_uri(), 1, 1, "x")
    assert found.token == '@"my notes.txt:1"'
    blocks = Prompt(f"Explain {found.token}.", {found.token: found}).blocks(root, embedded=True)
    assert [block["type"] for block in blocks] == ["text", "resource", "text"]
    # Quotes that name nothing are words.
    text = 'She said @"hello there" twice'
    assert Prompt(text).blocks(root) == [{"type": "text", "text": text}]


def test_what_ends_a_sentence_after_a_selection_is_not_part_of_its_token(root: Path) -> None:
    found = selection(root)
    prompt = Prompt(f"Explain {found.token}, please. And {found.token}.", {found.token: found})
    blocks = prompt.blocks(root, embedded=True)
    assert [block["type"] for block in blocks] == ["text", "resource", "text", "resource", "text"]
    assert [block["text"] for block in blocks if block["type"] == "text"] == [
        "Explain ",
        ", please. And ",
        ".",
    ]


# -- pictures and pasted files (doc/ACP.md 31) --------------------------------------------

PNG = b"\x89PNG\r\n\x1a\n" + b"\0" * 16


def test_a_picture_is_sent_with_its_bytes_to_an_agent_that_takes_pictures(root: Path) -> None:
    import base64

    (root / "plot.png").write_bytes(PNG)
    picture = {
        "type": "image",
        "data": base64.b64encode(PNG).decode("ascii"),
        "mimeType": "image/png",
        "uri": (root / "plot.png").as_uri(),
    }
    assert Prompt("See @plot.png").blocks(root, images=True) == [
        {"type": "text", "text": "See "},
        picture,
    ]
    # An agent that does not take pictures is sent a link, which it reads itself.
    assert Prompt("See @plot.png").blocks(root) == [
        {"type": "text", "text": "See "},
        link(root, "plot.png"),
    ]


def test_a_picture_that_is_too_big_and_a_pdf_are_links(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from rig.agent import context

    (root / "plot.png").write_bytes(PNG)
    (root / "paper.pdf").write_bytes(b"%PDF-1.7\n")
    monkeypatch.setattr(context, "PICTURE_LIMIT", len(PNG) - 1)
    assert Prompt("@plot.png @paper.pdf").blocks(root, images=True) == [
        link(root, "plot.png"),
        link(root, "paper.pdf"),
    ]


def test_what_was_attached_comes_first_and_is_shown_under_the_words(
    root: Path, tmp_path_factory: pytest.TempPathFactory
) -> None:
    import base64

    pasted = tmp_path_factory.mktemp("pasted") / "pasted-1.png"
    pasted.write_bytes(PNG)
    notes = root / "notes.txt"
    prompt = Prompt(
        "What is in @notes.txt?",
        attached=(pasted, notes),
        names={pasted: "pasted-1.png"},
    )
    picture = {
        "type": "image",
        "data": base64.b64encode(PNG).decode("ascii"),
        "mimeType": "image/png",
        "uri": pasted.as_uri(),
    }
    # A file that is attached and named in the words too is sent once.
    assert prompt.blocks(root, images=True) == [
        picture,
        link(root, "notes.txt"),
        {"type": "text", "text": "What is in @notes.txt?"},
    ]
    assert prompt.shown(root) == "What is in @notes.txt?\n\nAttached: pasted-1.png, notes.txt"
    # A prompt may be only what was attached.
    only = Prompt("", attached=(pasted,), names={pasted: "pasted-1.png"})
    assert only.blocks(root) == [
        {"type": "resource_link", "uri": pasted.as_uri(), "name": "pasted-1.png"}
    ]
    assert only.shown(root) == "Attached: pasted-1.png"
    # The pictures that the conversation draws are not named (doc/ACP.md AT16).
    assert prompt.pictures() == (pasted,)
    assert prompt.shown(root, pictured={pasted}) == "What is in @notes.txt?\n\nAttached: notes.txt"
    assert only.shown(root, pictured={pasted}) == ""


def test_the_files_that_words_name_are_listed_once_with_their_tokens(root: Path) -> None:
    from rig.agent.context import attached_files

    (root / "my notes.txt").write_text("x")
    text = (
        'See @rig/git.py, @"my notes.txt"; @rig/git.py:1 is a selection, '
        "@missing.py is no file, and @rig/git.py again."
    )
    assert attached_files(text, root) == [
        ("@rig/git.py", root / "rig" / "git.py"),
        ('@"my notes.txt"', root / "my notes.txt"),
    ]
    assert attached_files("no tokens", root) == []


# -- what is drawn as a command or a reference (doc/ACP.md 10.4) --------------------------


def drawn(text: str, root: Path, **given: object) -> list[str]:
    """The parts of TEXT that `marked` draws in a face of their own."""
    selections: dict[str, Selection] = given.get("selections", {})  # type: ignore[assignment]
    commands: set[str] = given.get("commands", set())  # type: ignore[assignment]
    return [text[start:end] for start, end in marked(text, root, selections, commands)]


def test_a_command_that_the_agent_offers_is_drawn_at_the_start(root: Path) -> None:
    assert drawn("/linear alg-224", root, commands={"linear"}) == ["/linear"]


def test_a_command_that_the_agent_does_not_offer_is_words(root: Path) -> None:
    assert drawn("/nothing here", root, commands={"linear"}) == []


def test_a_command_is_drawn_only_at_the_start(root: Path) -> None:
    assert drawn("run /linear", root, commands={"linear"}) == []
    assert drawn(" /linear", root, commands={"linear"}) == []


def test_a_token_that_names_a_file_is_drawn_without_the_sentence_end(root: Path) -> None:
    assert drawn("Read @rig/git.py.", root) == ["@rig/git.py"]


def test_a_quoted_token_is_drawn_with_its_quotes(root: Path) -> None:
    (root / "my notes.txt").write_text("x\n")
    assert drawn('See @"my notes.txt", then', root) == ['@"my notes.txt"']


def test_a_token_of_a_kept_selection_is_drawn(root: Path) -> None:
    kept = Selection("rig/git.py", (root / "rig/git.py").as_uri(), 10, 20, "text")
    text = f"Why {kept.token}?"
    assert drawn(text, root, selections={kept.token: kept}) == ["@rig/git.py:10-20"]


def test_a_token_that_names_nothing_is_not_drawn(root: Path) -> None:
    assert drawn("Mail me @home or @rig/none.py", root) == []


def test_what_is_drawn_is_what_is_sent_as_a_link(root: Path) -> None:
    text = "/linear compare @rig/git.py with @notes.txt, @nothing"
    parts = drawn(text, root, commands={"linear"})
    assert parts == ["/linear", "@rig/git.py", "@notes.txt"]
    linked = [block["name"] for block in Prompt(text).blocks(root) if block["type"] != "text"]
    assert ["@" + name for name in linked] == parts[1:]

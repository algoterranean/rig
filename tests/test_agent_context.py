"""The content blocks that a prompt becomes (doc/ACP.md 12.1): its words, a
link for each file that it names, and the text that was selected.  No engine
and no agent is needed."""

from __future__ import annotations

from pathlib import Path

import pytest

from rig.agent.context import Prompt, Selection, selection_block, token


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

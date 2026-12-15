"""Names of files in an agent's message, which are links to the files
(doc/ACP.md 10.7, M5)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from rig import paths
from rig.agent.filelinks import FILE, OPEN, check, resolve, target, wanted


def test_what_looks_like_a_files_name() -> None:
    assert target("doc/ACP.md") == ("doc/ACP.md", 0, 0)
    assert target("CLAUDE.md") == ("CLAUDE.md", 0, 0)
    assert target("rig/window.py:160") == ("rig/window.py", 160, 0)
    assert target("rig/window.py:160:5") == ("rig/window.py", 160, 5)
    assert target("rig/window.py#L160") == ("rig/window.py", 160, 0)
    assert target("rig/window.py#L160C5") == ("rig/window.py", 160, 5)
    assert target("rig/window.py#L160-L170") == ("rig/window.py", 160, 0)
    assert target("~/notes.txt") == ("~/notes.txt", 0, 0)
    assert target("/etc/hosts") == ("/etc/hosts", 0, 0)
    assert target("./a.md") == ("./a.md", 0, 0)
    assert target("doc/My File.md") == ("doc/My File.md", 0, 0)
    # A word, code, a directory and an address are not.
    for text in ("True", "f(x)", "a = b", "a  b.md", "rig/", "..", "", "https://a.b/c.md"):
        assert target(text) is None, text
    assert target("file:///etc/passwd") is None
    assert target("a" * 2000 + ".md") is None


def test_a_name_is_looked_for_under_the_root(tmp_path: Path) -> None:
    (tmp_path / "doc").mkdir()
    (tmp_path / "doc" / "a.md").write_text("a")
    elsewhere = tmp_path / "b.md"
    elsewhere.write_text("b")
    found = check(tmp_path, ["doc/a.md", "doc", "nothing.md", str(elsewhere)])
    assert found == {
        "doc/a.md": str(tmp_path / "doc" / "a.md"),
        "doc": None,  # a directory is not a link
        "nothing.md": None,
        str(elsewhere): str(elsewhere),
    }


def test_a_name_whose_file_exists_is_made_a_link() -> None:
    marks: list[tuple[int, int, dict[str, Any]]] = [
        (0, 3, {"face": "agent-code"}),
        (0, 14, {FILE: "doc/a.md:12:3"}),
        (20, 30, {FILE: "gone.md"}),
        (40, 50, {"help": "doc/b.md", "face": "clickable", FILE: "doc/b.md"}),
        (60, 70, {"help": "c.md", "face": "clickable", FILE: "c.md"}),
    ]
    # One look for each file, whatever its line.
    assert wanted(marks, {}) == ["doc/a.md", "gone.md", "doc/b.md", "c.md"]
    known = {"doc/a.md": "/p/doc/a.md", "gone.md": None, "doc/b.md": "/p/doc/b.md"}
    assert wanted(marks, known) == ["c.md"]
    out = resolve(marks, known, "link", "link-face", "clickable")
    shown = paths.abbreviate(Path("/p/doc/a.md"))
    assert out == [
        (0, 3, {"face": "agent-code"}),
        # A name in code is drawn as a link is.
        (0, 14, {"face": "link-face"}),
        (0, 14, {"help": f"{shown}:12", "face": "clickable", "link": (OPEN, "/p/doc/a.md", 12, 3)}),
        # A name that names no file is left as it was: here, nothing.
        # A Markdown link to a file opens it.
        (
            40,
            50,
            {
                "help": paths.abbreviate(Path("/p/doc/b.md")),
                "face": "clickable",
                "link": (OPEN, "/p/doc/b.md", 0, 0),
            },
        ),
        # One that has not been looked for yet is the link that it was.
        (60, 70, {"help": "c.md", "face": "clickable"}),
    ]

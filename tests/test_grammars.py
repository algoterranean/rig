"""Grammars the editor builds for itself (doc/GRAMMARS.md): fetching is not
tried here, and no grammar of anyone else's is compiled.  The archive is one
the test makes, holding a few lines of C of its own."""

from __future__ import annotations

import hashlib
import io
import json
import sys
import tarfile
from pathlib import Path

import pytest

from rig.syntax import grammars
from rig.syntax.grammars import GrammarError, Pin

STUB = """
#include "tree_sitter/parser.h"
static int language = STUB_VALUE;
const void *tree_sitter_stub(void) { return &language; }
"""
HEADER = "#define STUB_VALUE 42\n"

needs_compiler = pytest.mark.skipif(
    grammars.compiler() is None or sys.platform == "win32", reason="needs a C compiler"
)


def archive(files: dict[str, bytes | None], links: dict[str, str] | None = None) -> bytes:
    """A .tar.gz of FILES (a None body is a directory) and symbolic LINKS."""
    raw = io.BytesIO()
    with tarfile.open(fileobj=raw, mode="w:gz") as tar:
        for name, body in files.items():
            info = tarfile.TarInfo(name)
            if body is None:
                info.type = tarfile.DIRTYPE
                tar.addfile(info)
            else:
                info.size = len(body)
                tar.addfile(info, io.BytesIO(body))
        for name, target in (links or {}).items():
            info = tarfile.TarInfo(name)
            info.type = tarfile.SYMTYPE
            info.linkname = target
            tar.addfile(info)
    return raw.getvalue()


def stub(
    extra: dict[str, bytes | None] | None = None, links: dict[str, str] | None = None
) -> tuple[Pin, bytes]:
    data = archive(
        {
            "stub-1.0/src/parser.c": STUB.encode(),
            "stub-1.0/src/tree_sitter/parser.h": HEADER.encode(),
            **(extra or {}),
        },
        links,
    )
    pin = Pin(
        name="stub", url="https://example.invalid/stub-1.0.tar.gz",
        sha256=hashlib.sha256(data).hexdigest(), version="1.0", source="stub-1.0/src",
        symbol="tree_sitter_stub",
    )  # fmt: skip
    return pin, data


def test_the_manifest_pins_each_grammar_to_an_archive_and_its_checksum() -> None:
    pinned = grammars.pins()
    assert {
        "json",
        "toml",
        "yaml",
        "css",
        "html",
        "python",
        "rust",
        "typescript",
        "tsx",
        "markdown",
    } <= set(pinned)
    for name, pin in pinned.items():
        assert pin.url.startswith("https://github.com/"), name
        assert pin.version in pin.url and pin.url.endswith(".tar.gz"), name  # a tagged release
        # The tag's own archive, or one its project published with the release.
        assert "/archive/refs/tags/" in pin.url or "/releases/download/" in pin.url, name
        assert len(pin.sha256) == 64 and set(pin.sha256) <= set("0123456789abcdef"), name
        assert pin.source.split("/")[-1] == "src" and ".." not in pin.source, name
        assert pin.symbol == f"tree_sitter_{name}", name
    # Two grammars of one repository are of one archive.
    assert pinned["typescript"].sha256 == pinned["tsx"].sha256


def test_an_archive_that_is_not_the_one_pinned_is_refused(tmp_path: Path) -> None:
    pin, data = stub()
    with pytest.raises(GrammarError, match="not what was pinned"):
        grammars.install_pin(pin, root=tmp_path, data=data + b"x")
    assert list(tmp_path.iterdir()) == []  # nothing was unpacked, nothing built


def test_only_sources_inside_the_archives_own_directory_are_unpacked(tmp_path: Path) -> None:
    pin, data = stub(
        {
            "stub-1.0/build.sh": b"#!/bin/sh\nrm -rf ~\n",  # not a source
            "stub-1.0/src/prebuilt.so": b"\x7fELF",  # nor this
            "../outside.c": b"int outside;",  # a name that climbs out
            "/tmp/absolute.c": b"int absolute;",
            "elsewhere/src/parser.c": b"int elsewhere;",  # another top-level directory
        },
        links={"stub-1.0/src/link.c": "/etc/passwd"},
    )
    where = tmp_path / "unpacked"
    source = grammars.unpack(pin, data, where)
    assert source == where / "stub-1.0" / "src"
    found = sorted(str(p.relative_to(where)) for p in where.rglob("*") if p.is_file())
    assert found == ["stub-1.0/src/parser.c", "stub-1.0/src/tree_sitter/parser.h"]
    assert not (tmp_path / "outside.c").exists()
    bare = Pin("stub", pin.url, pin.sha256, "1.0", "stub-1.0/missing", "tree_sitter_stub")
    with pytest.raises(GrammarError, match="no parser.c"):
        grammars.unpack(bare, data, tmp_path / "again")


@needs_compiler
def test_a_grammar_is_built_recorded_and_loaded(tmp_path: Path) -> None:
    pin, data = stub()
    assert grammars.built(pin, tmp_path) is None and grammars.pointer(pin, tmp_path) is None
    library = grammars.install_pin(pin, root=tmp_path, data=data)
    assert library == grammars.library_path(pin, tmp_path) and library.is_file()
    assert library.parent == tmp_path / "stub" / "1.0"  # a version to itself
    record = json.loads((library.parent / "installed.json").read_text())
    assert record["archive_sha256"] == pin.sha256
    assert record["library_sha256"] == hashlib.sha256(library.read_bytes()).hexdigest()
    assert grammars.built(pin, tmp_path) == library
    # The library gives the address of its language, which was compiled with the archive's header.
    import ctypes

    address = grammars.pointer(pin, tmp_path)
    assert address and ctypes.c_int.from_address(address).value == 42
    assert not list(library.parent.glob("*.partial"))


@needs_compiler
def test_a_library_that_is_not_what_was_built_is_not_loaded(tmp_path: Path) -> None:
    pin, data = stub()
    library = grammars.install_pin(pin, root=tmp_path, data=data)
    # Pinned to another archive since: it was not built from that.
    newer = Pin(pin.name, pin.url, "0" * 64, pin.version, pin.source, pin.symbol)
    assert grammars.built(newer, tmp_path) is None
    # Changed on disk since it was built.
    library.write_bytes(library.read_bytes() + b"\0")
    assert grammars.built(pin, tmp_path) is None and grammars.pointer(pin, tmp_path) is None
    assert grammars.remove("stub", root=tmp_path) is True
    assert grammars.remove("stub", root=tmp_path) is False and not (tmp_path / "stub").exists()


def test_what_cannot_be_built_says_why(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    pin, data = stub()
    monkeypatch.setenv("CC", "no-such-compiler-anywhere")
    with pytest.raises(GrammarError, match="C compiler is needed"):
        grammars.install_pin(pin, root=tmp_path, data=data)
    monkeypatch.delenv("CC")
    with pytest.raises(GrammarError, match="no grammar called nothing"):
        grammars.install("nothing", root=tmp_path)
    plain = Pin(
        "stub", "http://example.invalid/x.tar.gz", pin.sha256, "1.0", pin.source, pin.symbol
    )
    with pytest.raises(GrammarError, match="not at an https address"):
        grammars.fetch(plain)
    with pytest.raises(GrammarError, match="cannot be read"):
        grammars.unpack(pin, b"not an archive", tmp_path / "bad")


@needs_compiler
def test_what_does_not_compile_says_so_and_leaves_nothing(tmp_path: Path) -> None:
    data = archive({"stub-1.0/src/parser.c": b"this is not C\n"})
    pin = Pin(
        "stub",
        "https://example.invalid/x",
        hashlib.sha256(data).hexdigest(),
        "1.0",
        "stub-1.0/src",
        "tree_sitter_stub",
    )
    with pytest.raises(GrammarError, match="did not compile"):
        grammars.install_pin(pin, root=tmp_path, data=data)
    assert not list(tmp_path.rglob("*.dylib")) and not list(tmp_path.rglob("*.so"))
    assert not list(tmp_path.rglob("*.partial"))


def test_only_a_grammars_name_is_removed_never_a_path(tmp_path: Path) -> None:
    root = tmp_path / "grammars"
    (root / "stub" / "1.0").mkdir(parents=True)
    outside = tmp_path / "project"
    outside.mkdir()
    (outside / "file").write_text("kept")
    (root / "link").symlink_to(outside, target_is_directory=True)
    for name in (str(outside), "../project", "stub/1.0", ".", "..", "", "Stub", "link/"):
        with pytest.raises(GrammarError, match="not the name of a grammar"):
            grammars.remove(name, root=root)
    assert grammars.remove("link", root=root) is False  # a link there is not a grammar
    assert (outside / "file").read_text() == "kept" and (root / "stub" / "1.0").is_dir()
    assert grammars.remove("stub", root=root) is True and not (root / "stub").exists()
    assert grammars.main(["remove", str(outside)]) == 1 and (outside / "file").exists()


@needs_compiler
def test_install_all_builds_every_grammar_that_is_pinned(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    asked: list[str] = []

    def record(name: str) -> Path:
        asked.append(name)
        return Path("/built") / name

    monkeypatch.setattr(grammars, "install", record)
    assert grammars.main(["install", "--all"]) == 0
    assert asked == sorted(grammars.pins()) and len(asked) >= 34
    assert "cpp: built at" in capsys.readouterr().out
    # By itself `--all` is not a grammar's name, and with a name it is not all of them.
    asked.clear()
    assert grammars.main(["install", "json", "--all"]) == 0 and asked == ["json", "--all"]


def test_two_builds_of_one_grammar_at_once_do_not_share_a_file(tmp_path: Path) -> None:
    import threading

    pin, data = stub()
    failed: list[BaseException] = []

    def build() -> None:
        try:
            grammars.install_pin(pin, root=tmp_path, data=data)
        except BaseException as exc:
            failed.append(exc)

    threads = [threading.Thread(target=build) for _ in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert failed == []
    library = grammars.built(pin, tmp_path)  # the record there is of the library there
    assert library is not None
    assert sorted(p.name for p in library.parent.iterdir() if p.name != ".lock") == sorted(
        [library.name, "installed.json"]
    )

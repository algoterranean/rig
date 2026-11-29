"""Step 12, X2: the manifest, the lock file and the extensions environment."""

from __future__ import annotations

import asyncio
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest
from extkit import config, dirs, extension, library, needs_uv

from rig.ext import lock as lock_module
from rig.ext import manifest as manifest_module
from rig.ext.environment import Environment, ExtensionError
from rig.ext.lock import Lock, Locked
from rig.ext.manifest import ManifestError, Wanted

# -- extensions.toml ------------------------------------------------------------------


def test_the_manifest_is_read(tmp_path: Path) -> None:
    path = tmp_path / "extensions.toml"
    path.write_text(
        "[extensions]\n"
        'rig-git = ">=0.3"\n'
        'Rig_Any = "*"\n'
        'rig-rust = { git = "https://example.org/rig-rust.git", rev = "v0.2.1" }\n'
        'my-tools = { path = "~/src/my-tools", editable = true }\n'
        "\n[resolver]\n"
        'index = "https://example.org/simple"\nfind-links = "~/wheels"\noffline = true\n'
    )
    manifest = manifest_module.read(path)
    assert manifest.wanted == {
        "rig-git": Wanted("rig-git", ">=0.3"),
        "rig-any": Wanted("Rig_Any"),
        "rig-rust": Wanted("rig-rust", git="https://example.org/rig-rust.git", rev="v0.2.1"),
        "my-tools": Wanted("my-tools", path="~/src/my-tools", editable=True),
    }
    assert manifest.resolver.index == "https://example.org/simple"
    assert manifest.resolver.find_links == ["~/wheels"] and manifest.resolver.offline is True
    assert manifest_module.read(tmp_path / "absent.toml").wanted == {}


@pytest.mark.parametrize(
    ("text", "complaint"),
    [
        ("[extensions\n", "extensions.toml"),
        ('[extensions]\n"not a name!" = "*"\n', "is not a distribution name"),
        ("[extensions]\na = 3\n", "expected a version or a table"),
        ('[extensions]\na = { git = "x", path = "y" }\n', "not both"),
        ("[extensions]\na = { editable = true }\n", "give one of"),
        ('[extensions]\na = { git = "x", branch = "y" }\n', "unknown keys"),
        ('[extensions]\na-b = "*"\na_b = "*"\n', "are the same distribution"),
        ("[resolver]\nmirror = 1\n", "unknown keys in [resolver]"),
    ],
)
def test_a_manifest_that_cannot_be_acted_on_is_refused(
    tmp_path: Path, text: str, complaint: str
) -> None:
    path = tmp_path / "extensions.toml"
    path.write_text(text)
    with pytest.raises(ManifestError, match=complaint.replace("[", r"\[").replace("]", r"\]")):
        manifest_module.read(path)


def test_what_the_user_types_to_add_an_extension(tmp_path: Path) -> None:
    parse = manifest_module.parse_request
    assert parse("rig-git") == Wanted("rig-git")
    assert parse(" rig-git >=0.3,<1 ") == Wanted("rig-git", ">=0.3,<1")
    assert parse("rig-git==0.3.1") == Wanted("rig-git", "==0.3.1")
    assert parse("rig-rust @ git+https://example.org/r.git@v0.2.1") == Wanted(
        "rig-rust", git="https://example.org/r.git", rev="v0.2.1"
    )
    assert parse("x @ git+https://example.org/r.git") == Wanted(
        "x", git="https://example.org/r.git"
    )
    assert parse("x @ git+ssh://git@example.org/r.git") == Wanted(
        "x", git="ssh://git@example.org/r.git"
    )
    assert parse("my-tools @ ~/src/my-tools") == Wanted("my-tools", path="~/src/my-tools")
    # A relative path is relative to where the command was run, when that is known.
    assert parse("tools @ ./tools", base=tmp_path) == Wanted("tools", path=str(tmp_path / "tools"))
    assert parse("tools @ ./tools") == Wanted("tools", path="./tools")
    assert parse("tools @ /abs/tools", base=tmp_path) == Wanted("tools", path="/abs/tools")
    project = tmp_path / "proj"
    project.mkdir()
    (project / "pyproject.toml").write_text('[project]\nname = "from-its-project"\n')
    assert parse(str(project)) == Wanted("from-its-project", path=str(project))
    with pytest.raises(ManifestError, match="no pyproject.toml naming a project"):
        parse(str(tmp_path))
    with pytest.raises(ManifestError, match="no extension named"):
        parse("  ")


def test_editing_the_manifest_keeps_what_the_user_wrote(tmp_path: Path) -> None:
    path = tmp_path / "extensions.toml"
    path.write_text(
        "# My extensions.\n"
        "[extensions]\n"
        'rig-git = ">=0.3"   # the one I use most\n'
        "\n"
        "[resolver]\n"
        "offline = true  # on the train\n"
    )
    manifest_module.edit(path, add=Wanted("rig-rust", git="https://example.org/r.git"))
    manifest_module.edit(path, add=Wanted("Rig_Git", ">=0.4"))  # the same one: replaced
    assert path.read_text() == (
        "# My extensions.\n"
        "[extensions]\n"
        'rig-rust = { git = "https://example.org/r.git" }\n'
        'Rig_Git = ">=0.4"\n'
        "\n"
        "[resolver]\n"
        "offline = true  # on the train\n"
    )
    manifest_module.edit(path, remove="rig_rust")
    assert "rust" not in path.read_text() and "# My extensions." in path.read_text()
    fresh = tmp_path / "new" / "extensions.toml"
    manifest_module.edit(fresh, add=Wanted("a"))
    assert fresh.read_text() == '[extensions]\na = "*"\n'
    manifest_module.edit(fresh, remove="absent")
    assert fresh.read_text() == '[extensions]\na = "*"\n'


def test_an_entry_is_edited_however_it_was_written(tmp_path: Path) -> None:
    path = tmp_path / "extensions.toml"
    path.write_text(
        "[extensions]\n"
        'plain = "*"   # keep\n'
        'dotted.path = "~/d"\n'
        "dotted.editable = true\n"
        "\n"
        "[extensions.tabled]\n"
        'path = "~/t"\n'
        "editable = true\n"
        "\n"
        "[resolver]\n"
        "offline = true\n"
    )
    assert sorted(manifest_module.read(path).wanted) == ["dotted", "plain", "tabled"]
    manifest_module.edit(path, remove="tabled")
    assert sorted(manifest_module.read(path).wanted) == ["dotted", "plain"]
    manifest_module.edit(path, add=Wanted("dotted", ">=2"))  # replaced, not defined twice
    assert manifest_module.read(path).wanted["dotted"] == Wanted("dotted", ">=2")
    assert path.read_text() == (
        '[extensions]\nplain = "*"   # keep\ndotted = ">=2"\n\n[resolver]\noffline = true\n'
    )
    # A table of its own is replaced by a line in the main table.
    path.write_text('[extensions.tabled]\npath = "~/t"\n')
    manifest_module.edit(path, add=Wanted("tabled", "==1"))
    assert manifest_module.read(path).wanted == {"tabled": Wanted("tabled", "==1")}


def test_an_edit_that_would_spoil_the_file_leaves_it_alone(tmp_path: Path) -> None:
    path = tmp_path / "extensions.toml"
    # Written in a way the editing does not understand: an inline table for the whole section.
    original = 'extensions = { odd = "*" }\n'
    path.write_text(original)
    assert sorted(manifest_module.read(path).wanted) == ["odd"]
    with pytest.raises(ManifestError, match="extensions.toml"):
        manifest_module.edit(path, add=Wanted("more"))
    with pytest.raises(ManifestError, match="could not be removed by editing"):
        manifest_module.edit(path, remove="odd")
    assert path.read_text() == original
    assert list(tmp_path.iterdir()) == [path]  # and no trial file is left


# -- extensions.lock ---------------------------------------------------------------------

UV_LOCK = """\
version = 1
requires-python = "==3.15.*"

[[package]]
name = "rig"
version = "0.0.1"
source = { path = "../provided/rig-0.0.1-py3-none-any.whl" }

[[package]]
name = "rig-extensions-environment"
version = "0"
source = { virtual = "." }

[[package]]
name = "pure"
version = "1.2"
source = { registry = "https://pypi.org/simple" }
sdist = { url = "https://files.example/pure-1.2.tar.gz", hash = "sha256:aa" }
wheels = [
    { url = "https://files.example/pure-1.2-py3-none-any.whl", hash = "sha256:bb" },
]

[[package]]
name = "compiled-for-both"
version = "3.0"
source = { registry = "https://pypi.org/simple" }
wheels = [
    { url = "https://files.example/compiled_for_both-3.0-cp315-cp315-macosx_11_0_arm64.whl", hash = "sha256:cc" },
    { url = "https://files.example/compiled_for_both-3.0-cp315-cp315t-macosx_11_0_arm64.whl", hash = "sha256:dd" },
]

[[package]]
name = "compiled-with-gil-only"
version = "4.0"
source = { registry = "https://pypi.org/simple" }
wheels = [
    { url = "https://files.example/compiled_with_gil_only-4.0-cp315-cp315-macosx_11_0_arm64.whl", hash = "sha256:ee" },
    { url = "https://files.example/compiled_with_gil_only-4.0-cp38-abi3-macosx_11_0_arm64.whl", hash = "sha256:ff" },
]

[[package]]
name = "source-only"
version = "5.0"
source = { registry = "https://pypi.org/simple" }
sdist = { url = "https://files.example/source-only-5.0.tar.gz", hash = "sha256:11" }

[[package]]
name = "from-git"
version = "0.2.1"
source = { git = "https://example.org/r.git?rev=v0.2.1#0123456789abcdef0123456789abcdef01234567" }

[[package]]
name = "in-place"
version = "0.1"
source = { editable = "../../src/in-place" }

[[package]]
name = "a-directory"
version = "0.1"
source = { directory = "../../src/a-directory" }
"""


def test_the_lock_is_made_from_what_the_resolver_decided(tmp_path: Path) -> None:
    project = tmp_path / "ext-env" / "resolve"
    project.mkdir(parents=True)
    lock = lock_module.from_uv(UV_LOCK, project, {"rig"})
    d = lock.distributions
    assert sorted(d) == [
        "a-directory", "compiled-for-both", "compiled-with-gil-only", "from-git", "in-place",
        "pure", "rig", "source-only",
    ]  # fmt: skip
    assert d["rig"] == Locked("rig", "0.0.1", "engine")
    assert d["pure"] == Locked(
        "pure", "1.2", "registry", "https://pypi.org/simple", "", ("sha256:aa", "sha256:bb"), True
    )
    assert d["from-git"] == Locked(
        "from-git",
        "0.2.1",
        "git",
        "https://example.org/r.git",
        "0123456789abcdef0123456789abcdef01234567",
    )
    assert d["in-place"].source == "editable"
    assert d["in-place"].location == str((tmp_path / "src" / "in-place").resolve())
    assert d["a-directory"].source == "directory" and d["a-directory"].wheel is None
    if lock_module.free_threaded():
        # What matters on a free-threaded interpreter is a wheel it can use as it is.
        assert d["compiled-for-both"].wheel is True
        assert d["compiled-with-gil-only"].wheel is False
        assert d["source-only"].wheel is False


def test_which_wheels_a_free_threaded_interpreter_can_use() -> None:
    usable = lock_module.wheel_usable_without_gil
    assert usable("pure-1.2-py3-none-any.whl")
    assert usable("x-1.0-cp315-cp315t-macosx_11_0_arm64.whl")
    assert usable("x-1.0-1-cp315-cp315t-manylinux_2_28_x86_64.whl")  # with a build number
    assert usable("x-1.0-cp315-abi3.abi3t-macosx_11_0_arm64.whl")
    assert not usable("x-1.0-cp315-cp315-macosx_11_0_arm64.whl")
    assert not usable("x-1.0-cp38-abi3-macosx_11_0_arm64.whl")
    assert not usable("not-a-wheel.whl")


def test_the_lock_file_round_trips_and_says_what_to_install(tmp_path: Path) -> None:
    project = tmp_path / "ext-env" / "resolve"
    project.mkdir(parents=True)
    lock = lock_module.from_uv(UV_LOCK, project, {"rig"})
    path = tmp_path / "extensions.lock"
    lock.wanted = "0123456789abcdef"
    lock.write(path)
    assert lock_module.read(path) == lock
    assert lock_module.read(tmp_path / "absent.lock") is None
    stub = tmp_path / "rig-0.0.1-py3-none-any.whl"
    text, where = lock_module.requirements(lock, {"rig": stub}, {"rig": "0.0.1"})
    assert text.split("\n") == [
        f"a-directory @ {(tmp_path / 'src' / 'a-directory').resolve().as_uri()}",
        "compiled-for-both==3.0 --hash=sha256:cc --hash=sha256:dd",
        "compiled-with-gil-only==4.0 --hash=sha256:ee --hash=sha256:ff",
        "from-git @ git+https://example.org/r.git@0123456789abcdef0123456789abcdef01234567",
        f"-e {(tmp_path / 'src' / 'in-place').resolve()}",
        "pure==1.2 --hash=sha256:aa --hash=sha256:bb",
        f"rig @ {stub.as_uri()}",
        "source-only==5.0 --hash=sha256:11",
        "",
    ]
    assert where == ["--index-url", "https://pypi.org/simple"]
    # A lock made for another engine cannot be installed for this one: what is
    # in it was chosen to go with that engine.
    with pytest.raises(lock_module.LockError, match="has rig 0.0.1, and this one has 0.2"):
        lock_module.requirements(lock, {"rig": stub}, {"rig": "0.2"})
    with pytest.raises(lock_module.LockError, match="rig ext upgrade"):
        lock_module.requirements(lock, {}, {})
    path.write_text("format = 99\n")
    with pytest.raises(lock_module.LockError, match="format 99"):
        lock_module.read(path)


def test_a_plan_says_what_would_change() -> None:
    old = Lock(
        {
            "rig": Locked("rig", "0.0.1", "engine"),
            "stays": Locked("stays", "1.0"),
            "moves": Locked("moves", "1.0"),
            "goes": Locked("goes", "1.0"),
        }
    )
    new = Lock(
        {
            "rig": Locked("rig", "0.0.2", "engine"),
            "stays": Locked("stays", "1.0"),
            "moves": Locked("moves", "2.0"),
            "comes": Locked("comes", "0.5", wheel=False),
            "from-git": Locked(
                "from-git", "1", "git", "https://example.org/r.git", "0123456789abcdef"
            ),
        }
    )
    plan = lock_module.plan(old, new)
    assert [d.name for d in plan.added] == ["comes", "from-git"]
    assert [(a.version, b.version) for a, b in plan.changed] == [("1.0", "2.0")]
    assert [d.name for d in plan.removed] == ["goes"]
    assert [d.name for d in plan.without_wheel] == ["comes"]
    text = plan.describe()
    assert "  + comes 0.5\n" in text
    assert "  + from-git 1 from https://example.org/r.git at 0123456789ab\n" in text
    assert "  ~ moves 1.0  ->  moves 2.0\n" in text and "  - goes 1.0\n" in text
    assert "these are built from source, and may turn the GIL on:\n  ! comes 0.5\n" in text
    assert "rig" not in text  # the engine's own package is not something being installed
    assert lock_module.plan(new, new).empty
    assert lock_module.plan(new, new).describe() == "Nothing to change.\n"
    assert [d.name for d in lock_module.plan(None, old).added] == ["goes", "moves", "stays"]


# -- the environment, with uv --------------------------------------------------------------


def make(tmp_path: Path) -> tuple[Environment, Path]:
    wheels = tmp_path / "wheels"
    library(wheels, "shared", "1.0")
    library(wheels, "shared", "2.0")
    extension(wheels, "a", requires=("rig>=0.0.1,<1", "shared>=1,<3"))
    extension(wheels, "b", requires=("shared>=2",))
    extension(wheels, "c", requires=("shared<2",))
    extension(wheels, "future", requires=("rig>=99",))
    config(tmp_path / "config", wheels)
    env = Environment(config=tmp_path / "config", data=tmp_path / "data", cache=tmp_path / "cache")
    return env, wheels


async def add(env: Environment, request: str) -> lock_module.Plan:
    wanted = manifest_module.parse_request(request)
    plan = await env.plan(env.with_change(add=wanted))
    await env.apply(plan, add=wanted)
    return plan


def installed(env: Environment) -> list[str]:
    site = env.site_packages()
    assert site is not None
    return sorted(p.name for p in site.iterdir() if p.name.endswith(".dist-info"))


@needs_uv
def test_two_extensions_with_a_shared_dependency_install_and_a_third_that_conflicts_is_refused(
    tmp_path: Path,
) -> None:
    env, _ = make(tmp_path)

    async def scenario() -> None:
        first = await add(env, "rig-a")
        assert [d.what for d in first.added] == ["rig-a 0.1", "shared 2.0"]
        second = await add(env, "rig-b")
        assert [d.what for d in second.added] == ["rig-b 0.1"]  # the shared one is there
        assert installed(env) == [
            "rig-0.0.1.dist-info", "rig_a-0.1.dist-info", "rig_b-0.1.dist-info",
            "shared-2.0.dist-info",
        ]  # fmt: skip
        before = (env.manifest_path.read_text(), env.lock_path.read_text())
        with pytest.raises(ExtensionError) as refused:
            await env.plan(env.with_change(add=manifest_module.parse_request("rig-c")))
        message = str(refused.value)
        assert message.startswith("These extensions cannot be installed together. Because ")
        # Both requirements are named, with who makes each.  (How uv puts it
        # varies a little between its versions.)
        assert re.search(r"rig-b(==0\.1)? depends? on shared>=2", message), message
        assert re.search(r"rig-c(==0\.1)? depends? on shared<2", message), message
        assert "extensions.toml asks for rig-b and rig-c" in message
        # And nothing was changed by asking.
        assert (env.manifest_path.read_text(), env.lock_path.read_text()) == before
        assert "rig_c" not in " ".join(installed(env))

    asyncio.run(scenario())
    # What was installed is the engine's interpreter's, and is not the engine.
    site = env.site_packages()
    assert site is not None and (site / "rig_a" / "__init__.py").is_file()
    assert not (site / "rig").exists()  # only a record that the engine provides it


@needs_uv
def test_an_extension_that_needs_another_engine_is_refused(tmp_path: Path) -> None:
    env, _ = make(tmp_path)
    with pytest.raises(ExtensionError, match=r"rig-future(==0\.1)? depends? on rig>=99"):
        asyncio.run(env.plan(env.with_change(add=manifest_module.parse_request("rig-future"))))
    with pytest.raises(ExtensionError, match="is part of the engine"):
        asyncio.run(env.plan(env.with_change(add=manifest_module.parse_request("rig"))))
    with pytest.raises(ExtensionError, match="rig-nowhere was not found"):
        asyncio.run(env.plan(env.with_change(add=manifest_module.parse_request("rig-nowhere"))))


@needs_uv
def test_removing_upgrading_and_building_again_from_the_two_files(tmp_path: Path) -> None:
    env, wheels = make(tmp_path)

    async def scenario() -> None:
        await add(env, "rig-a")
        await add(env, "rig-b")
        # A newer version appears.  Nothing moves until an upgrade is asked for.
        extension(wheels, "a", "0.2", requires=("shared>=1,<3",))
        library(wheels, "shared", "2.1")
        assert (await env.plan()).empty
        only = await env.plan(upgrade=["rig-a"])
        assert [(o.what, n.what) for o, n in only.changed] == [("rig-a 0.1", "rig-a 0.2")]
        everything = await env.plan(upgrade=True)
        assert [n.what for _, n in everything.changed] == ["rig-a 0.2", "shared 2.1"]
        await env.apply(everything)
        assert "rig_a-0.2.dist-info" in installed(env) and "shared-2.1.dist-info" in installed(env)
        # Removing b lets go of nothing a still needs.
        gone = await env.plan(env.with_change(remove="rig-b"))
        assert [d.name for d in gone.removed] == ["rig-b"]
        await env.apply(gone, remove="rig-b")
        assert installed(env) == [
            "rig-0.0.1.dist-info", "rig_a-0.2.dist-info", "shared-2.1.dist-info",
        ]  # fmt: skip
        with pytest.raises(ExtensionError, match="is not in extensions.toml"):
            env.with_change(remove="rig-b")

    asyncio.run(scenario())
    # Another machine: the two files and nothing else.
    elsewhere = Environment(
        config=tmp_path / "config", data=tmp_path / "data2", cache=tmp_path / "cache2"
    )
    assert elsewhere.site_packages() is None
    asyncio.run(elsewhere.sync())
    assert installed(elsewhere) == installed(env)


@needs_uv
def test_a_file_that_is_not_the_one_locked_is_not_installed(tmp_path: Path) -> None:
    env, wheels = make(tmp_path)
    asyncio.run(add(env, "rig-a"))
    # The same name and version, other contents: as when an index is tampered with.
    library(wheels, "shared", "2.0", requires=("something-else",))
    elsewhere = Environment(
        config=tmp_path / "config", data=tmp_path / "data2", cache=tmp_path / "cache2"
    )
    with pytest.raises(ExtensionError, match="(?i)hash"):
        asyncio.run(elsewhere.sync())


@needs_uv
def test_a_lock_resolved_for_another_engine_is_not_installed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    env, _ = make(tmp_path)
    asyncio.run(add(env, "rig-a"))  # which needs rig<1
    monkeypatch.setattr("rig.__version__", "1.5.0")
    with pytest.raises(lock_module.LockError, match="has rig 0.0.1, and this one has 1.5.0"):
        asyncio.run(env.sync())
    # Resolving again for this engine finds the conflict that the lock hid.
    with pytest.raises(ExtensionError, match=r"rig-a(==0\.1)? depends? on rig>=0\.0\.1,<1"):
        asyncio.run(env.plan(upgrade=True))


@needs_uv
def test_only_one_operation_at_a_time_has_the_environment(tmp_path: Path) -> None:
    env, _ = make(tmp_path)
    other = Environment(
        config=tmp_path / "config", data=tmp_path / "data", cache=tmp_path / "cache"
    )
    with env.exclusive():
        # Another task in this process, or another process: refused, not left
        # to install what it decided without this one's change.
        with pytest.raises(ExtensionError, match="being installed or removed already"):
            with other.exclusive():
                pass
        refused = ext(tmp_path, "add", "rig-a", "--yes")
        assert refused.returncode == 1 and "already" in refused.stderr
        assert not env.lock_path.exists()
        assert ext(tmp_path, "list").returncode == 0  # looking is always allowed
    with other.exclusive():
        pass
    assert ext(tmp_path, "add", "rig-a", "--yes").returncode == 0


@needs_uv
def test_the_lock_knows_when_the_manifest_has_moved_on(tmp_path: Path) -> None:
    env, _ = make(tmp_path)
    assert env.stale() is True  # no lock at all
    asyncio.run(add(env, "rig-a"))
    assert env.stale() is False
    env.manifest_path.write_text(env.manifest_path.read_text() + 'rig-b = "*"\n')
    assert env.stale() is True
    asyncio.run(env.apply(asyncio.run(env.plan())))
    assert env.stale() is False and "rig_b-0.1.dist-info" in installed(env)
    # A comment is not a change in what is asked for.
    env.manifest_path.write_text("# a note\n" + env.manifest_path.read_text())
    assert env.stale() is False


def test_without_uv_the_reason_is_said(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    env = Environment(config=tmp_path / "c", data=tmp_path / "d", cache=tmp_path / "k")
    monkeypatch.setenv("RIG_UV", str(tmp_path / "no-such-uv"))
    with pytest.raises(ExtensionError, match="uv is needed to install extensions"):
        asyncio.run(env.plan())


# -- rig ext ---------------------------------------------------------------------------------


def ext(root: Path, *arguments: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "rig", "ext", *arguments],
        capture_output=True, text=True, timeout=120, env={**os.environ, **dirs(root)},
    )  # fmt: skip


@needs_uv
def test_the_command_line(tmp_path: Path) -> None:
    wheels = tmp_path / "wheels"
    library(wheels, "shared", "1.0")
    library(wheels, "shared", "2.0")
    extension(wheels, "a", requires=("shared>=1,<3",),
              declarations='[autoload]\ncommands = ["a.hello"]\n')  # fmt: skip
    extension(wheels, "b", requires=("shared>=2",))
    extension(wheels, "c", requires=("shared<2",))
    config(tmp_path / "config", wheels)

    assert ext(tmp_path, "list").stdout == "No extensions are installed.\n"
    # Not asked, and not on a terminal: nothing is installed.
    unasked = ext(tmp_path, "add", "rig-a")
    assert unasked.returncode == 1 and "  + rig-a 0.1\n" in unasked.stdout
    assert "--yes" in unasked.stderr and not (tmp_path / "config" / "extensions.lock").exists()

    done = ext(tmp_path, "add", "rig-a", "--yes")
    assert done.returncode == 0, done.stderr
    assert done.stdout == "To be added:\n  + rig-a 0.1\n  + shared 2.0\nAdded rig-a.\n"
    assert ext(tmp_path, "add", "rig-b", "-y").returncode == 0
    listing = ext(tmp_path, "list").stdout.split("\n")
    assert listing[0].split() == [
        "a",
        "0.1",
        "loaded",
        "on",
        "first",
        "use",
        "The",
        "a",
        "extension",
    ]
    assert listing[1].split() == ["b", "0.1", "loaded", "at", "startup", "The", "b", "extension"]

    refused = ext(tmp_path, "add", "rig-c", "--yes")
    assert refused.returncode == 1 and refused.stdout == ""
    assert "\nrig ext: These extensions cannot be installed together. Because " in refused.stderr
    assert re.search(r"depends? on shared>=2", refused.stderr)
    assert re.search(r"depends? on shared<2", refused.stderr)

    assert ext(tmp_path, "upgrade", "--yes").stdout == "Nothing to change.\nNothing newer.\n"
    assert ext(tmp_path, "sync").stdout == "The environment matches the lock file.\n"
    # The file is edited by hand, as its heading invites: sync resolves what it asks for now.
    manifest = tmp_path / "config" / "extensions.toml"
    manifest.write_text(manifest.read_text().replace('rig-b = "*"\n', ""))
    unasked = ext(tmp_path, "sync")
    assert unasked.returncode == 1 and "  - rig-b 0.1\n" in unasked.stdout
    edited = ext(tmp_path, "sync", "--yes")
    assert edited.stdout == (
        "To be removed:\n  - rig-b 0.1\nThe environment matches extensions.toml.\n"
    )
    assert ext(tmp_path, "sync").stdout == "The environment matches the lock file.\n"
    assert ext(tmp_path, "add", "rig-b", "-y").returncode == 0
    removed = ext(tmp_path, "remove", "rig-b", "--yes")
    assert removed.stdout == "To be removed:\n  - rig-b 0.1\nRemoved rig-b.\n"
    assert ext(tmp_path, "remove", "rig-b", "--yes").stderr == (
        "rig ext: rig-b is not in extensions.toml\n"
    )
    assert [line.split()[0] for line in ext(tmp_path, "list").stdout.split("\n")[:1]] == ["a"]

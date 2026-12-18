"""Finding an agent's programs and making its environment (doc/ACP.md 7.2),
and the profiles (7.1)."""

from __future__ import annotations

import os
import stat
import sys
from pathlib import Path

import pytest

from rig.agent import find, profiles
from rig.agent.profiles import BUILTIN, Profile, ProfileError

needs_sh = pytest.mark.skipif(sys.platform == "win32", reason="the programs are shell scripts")

NPM_BIN = find.npm_bin
BUNDLED_BIN = find.bundled_bin


@pytest.fixture(autouse=True)
def no_npm(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """No test asks the `npm` of the machine that it runs on, or finds the
    adapters of an app that it runs in, which would make what is found
    depend on that machine."""

    def no_npm_bin(environment: object) -> None:
        return None

    monkeypatch.setattr(find, "npm_bin", no_npm_bin)
    monkeypatch.setattr(find, "bundled_bin", lambda: str(tmp_path / "no-app"))


def script(directory: Path, name: str, body: str) -> Path:
    """A program NAME in DIRECTORY that runs BODY with `sh`."""
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / name
    path.write_text(f"#!/bin/sh\n{body}\n", encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR)
    return path


# -- cleaning an environment --------------------------------------------------------------


def test_the_variables_that_hold_a_key_are_removed() -> None:
    before = {"PATH": "/bin", "ANTHROPIC_API_KEY": "sk-1", "OPENAI_API_KEY": "sk-2", "HOME": "/h"}
    after, removed = find.cleaned(before, BUILTIN["claude"])
    assert after == {"PATH": "/bin", "OPENAI_API_KEY": "sk-2", "HOME": "/h"}
    assert removed == ["ANTHROPIC_API_KEY"]  # only one that was there is named
    assert "ANTHROPIC_API_KEY" in before  # what it was given is not changed
    assert find.cleaned({"PATH": "/bin"}, BUILTIN["claude"]) == ({"PATH": "/bin"}, [])


def test_a_variable_that_the_profile_keeps_stays() -> None:
    before = {"ANTHROPIC_API_KEY": "sk-1", "ANTHROPIC_AUTH_TOKEN": "t"}
    keeps, _ = profiles.table({"claude": {"keep": ["ANTHROPIC_API_KEY"]}})
    after, removed = find.cleaned(before, keeps["claude"])
    assert after == {"ANTHROPIC_API_KEY": "sk-1"} and removed == ["ANTHROPIC_AUTH_TOKEN"]


def test_every_builtin_profile_removes_its_vendors_keys() -> None:
    assert BUILTIN["claude"].remove == ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN")
    assert BUILTIN["codex"].remove == ("OPENAI_API_KEY", "CODEX_API_KEY")
    assert BUILTIN["antigravity"].remove == (
        "GEMINI_API_KEY",
        "GOOGLE_API_KEY",
        "GOOGLE_AI_API_KEY",
    )


# -- reading a version --------------------------------------------------------------------


@needs_sh
def test_the_version_is_the_first_number_of_three_parts(tmp_path: Path) -> None:
    plain = script(tmp_path, "plain", 'echo "2.1.340 (Claude Code)"')
    assert find.version(str(plain)) == "2.1.340"
    wordy = script(tmp_path, "wordy", 'echo "tool v10.20.30-beta.1 built with node 22.1.0"')
    assert find.version(str(wordy)) == "10.20.30"
    # Some programs write it to the error output, and some exit with a status.
    stderr = script(tmp_path, "stderr", 'echo "codex-cli 0.98.0" >&2; exit 1')
    assert find.version(str(stderr)) == "0.98.0"
    assert find.version(str(script(tmp_path, "none", 'echo "no number here 1.2"'))) is None
    assert find.version(str(tmp_path / "not-there")) is None


@needs_sh
def test_a_program_that_does_not_finish_has_no_version(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(find, "LIMIT", 0.3)
    slow = script(tmp_path, "slow", "sleep 30 & sleep 30")
    assert find._output([str(slow), "--version"], limit=0.3) is None  # pyright: ignore[reportPrivateUsage]


@needs_sh
def test_the_version_is_read_with_the_environment_that_is_given(tmp_path: Path) -> None:
    shown = script(tmp_path, "shown", 'echo "$SHOWN"')
    assert find.version(str(shown), {"SHOWN": "4.5.6", "PATH": os.defpath}) == "4.5.6"
    assert find.version(str(shown), {"PATH": os.defpath}) is None


def test_comparing_versions() -> None:
    assert find.at_least("2.1.328", "2.1.328")
    assert find.at_least("2.1.1000", "2.1.328") and find.at_least("2.10.0", "2.9.99")
    assert not find.at_least("2.1.99", "2.1.328") and not find.at_least("1.99.999", "2.1.328")


# -- the PATH of the login shell ----------------------------------------------------------


@needs_sh
def test_the_path_of_the_login_shell(tmp_path: Path) -> None:
    # A shell that greets, as one with a long profile does, and then runs
    # what `-lc` gave it with a PATH of its own.
    shell = script(
        tmp_path,
        "shell",
        'echo "Welcome back"\n[ "$1" = "-lc" ] || exit 9\nPATH="/from/the/shell:/usr/bin:/bin"\nexport PATH\nexec /bin/sh -c "$2"',
    )
    assert find.login_path(str(shell)) == ("/from/the/shell:/usr/bin:/bin", "")


@needs_sh
def test_a_shell_that_fails_gives_no_path(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    broken = script(tmp_path, "broken", "echo 'bad profile' >&2; exit 1")
    path, problem = find.login_path(str(broken))
    assert path is None and str(broken) in problem and "PATH of the engine" in problem
    path, problem = find.login_path(str(tmp_path / "not-there"))
    assert path is None and problem
    monkeypatch.delenv("SHELL", raising=False)
    assert find.login_path() == (None, "SHELL is not set, so the PATH of the engine is used")


def test_the_environment_asks_the_shell_once(monkeypatch: pytest.MonkeyPatch) -> None:
    answers = [("/first", ""), (None, "the shell failed")]
    asked: list[int] = []

    def login_path() -> tuple[str | None, str]:
        asked.append(1)
        return answers[len(asked) - 1]

    monkeypatch.setattr(find, "login_path", login_path)
    monkeypatch.setenv("PATH", "/engine")
    monkeypatch.setenv("RIG_TEST_VARIABLE", "kept")
    find.refresh()
    try:
        first = find.environment()
        assert first["PATH"] == "/first" and first["RIG_TEST_VARIABLE"] == "kept"
        assert find.environment({"PATH": "/given", "A": "1"}) == {"PATH": "/first", "A": "1"}
        assert len(asked) == 1 and find.problem() == ""
        find.refresh()
        # A shell that fails leaves the engine's PATH, and says so.
        assert find.environment()["PATH"] == "/engine"
        assert find.problem() == "the shell failed" and len(asked) == 2
    finally:
        find.refresh()


# -- finding the programs of a profile ----------------------------------------------------


@needs_sh
def test_a_program_is_looked_for_on_the_path_that_is_given(tmp_path: Path) -> None:
    there = script(tmp_path / "bin", "an-agent", "true")
    assert find.program("an-agent", {"PATH": str(tmp_path / "bin")}) == str(there)
    assert find.program("an-agent", {"PATH": str(tmp_path / "other")}) is None
    assert find.program(str(there), {"PATH": ""}) == str(there)


@needs_sh
def test_a_program_that_npm_installed_is_found_off_the_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(find, "npm_bin", NPM_BIN)
    prefix, asked = tmp_path / "prefix", tmp_path / "asked"
    # An npm that warns, as one with an old setting does, and then answers.
    script(
        tmp_path / "bin",
        "npm",
        f'[ "$1 $2" = "prefix -g" ] || exit 9\necho x >> "{asked}"\n'
        f'echo "npm warn Unknown user config" >&2\necho "{prefix}"',
    )
    adapter = script(prefix / "bin", "trial-acp", "true")
    env = {"PATH": f"{tmp_path / 'bin'}{os.pathsep}{os.defpath}"}
    assert find.npm_bin(env) == str(prefix / "bin")
    assert find.program("trial-acp", env) == str(adapter)
    assert find.program("rig-no-such-program", env) is None
    assert asked.read_text() == "x\n"  # npm was asked once
    found = find.launch(adapter_profile(needs="", env={}), env)
    assert found.missing == "" and found.argv == (str(adapter), "--stdio")
    # A copy on the PATH comes first.
    on_path = script(tmp_path / "bin", "trial-acp", "true")
    assert find.program("trial-acp", env) == str(on_path)
    on_path.unlink()
    find.refresh()
    assert find.program("trial-acp", env) == str(adapter) and asked.read_text() == "x\nx\n"
    find.refresh()


@needs_sh
def test_an_adapter_that_the_app_brings_is_found_last(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    app = tmp_path / "app"
    monkeypatch.setattr(find, "bundled_bin", lambda: str(app))
    brought = script(app, "trial-acp", "true")
    env = {"PATH": str(tmp_path / "bin")}
    assert find.program("trial-acp", env) == str(brought)
    found = find.launch(adapter_profile(needs="", env={}), env)
    assert found.missing == "" and found.argv == (str(brought), "--stdio")
    # A copy that npm installed comes before it, and one on the PATH first.
    from_npm = script(tmp_path / "npm", "trial-acp", "true")

    def npm_bin(environment: object) -> str:
        return str(from_npm.parent)

    monkeypatch.setattr(find, "npm_bin", npm_bin)
    assert find.program("trial-acp", env) == str(from_npm)
    on_path = script(tmp_path / "bin", "trial-acp", "true")
    assert find.program("trial-acp", env) == str(on_path)
    # A path names one program, and the app's copy does not stand in for it.
    assert find.program(str(tmp_path / "elsewhere" / "trial-acp"), env) is None


@needs_sh
def test_the_vendors_program_that_the_app_brings_is_the_one_the_adapter_runs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    app = tmp_path / "app"
    monkeypatch.setattr(find, "bundled_bin", lambda: str(app))
    script(app, "trial-acp", "true")
    brought = script(app, "trial", "echo 2.1.400")
    env = {"PATH": str(tmp_path / "bin")}
    found = find.launch(adapter_profile(), env)
    assert found.missing == "" and found.needs == str(brought)
    assert found.version == "2.1.400"
    assert found.environment["TRIAL_EXECUTABLE"] == str(brought)
    assert find.own(adapter_profile(), env).argv == (str(brought),)
    # The user's own copy of it comes first.
    own = script(tmp_path / "bin", "trial", "echo 2.1.400")
    assert find.launch(adapter_profile(), env).environment["TRIAL_EXECUTABLE"] == str(own)


def test_the_apps_adapters_are_in_the_engines_environment() -> None:
    # Where packaging/macos/build-app.sh puts them.
    assert BUNDLED_BIN() == os.path.join(sys.prefix, "share", "rig", "agents", "bin")


@needs_sh
def test_each_environment_has_its_own_directory_of_npm(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(find, "npm_bin", NPM_BIN)
    asked = tmp_path / "asked"
    # An npm whose prefix a variable sets, as `NPM_CONFIG_PREFIX` does and as
    # a settings file with `prefix=${VAR}/npm` does.
    script(tmp_path / "bin", "npm", f'echo x >> "{asked}"\necho "$TRIAL_PREFIX"')
    path = f"{tmp_path / 'bin'}{os.pathsep}{os.defpath}"
    one = {"PATH": path, "TRIAL_PREFIX": str(tmp_path / "one")}
    two = {"PATH": path, "TRIAL_PREFIX": str(tmp_path / "two")}
    first = script(tmp_path / "one" / "bin", "trial-acp", "true")
    second = script(tmp_path / "two" / "bin", "other-acp", "true")
    assert find.program("trial-acp", one) == str(first)
    # The second environment is not given the directory of the first.
    assert find.program("other-acp", two) == str(second)
    assert find.program("trial-acp", two) is None and find.program("other-acp", one) is None
    assert find.npm_bin(dict(one)) == str(tmp_path / "one" / "bin")
    assert asked.read_text() == "x\nx\n"  # once for each environment
    find.refresh()


@needs_sh
def test_an_npm_that_does_not_answer_finds_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(find, "npm_bin", NPM_BIN)
    assert find.npm_bin({"PATH": str(tmp_path / "empty")}) is None  # there is no npm
    for name, body in (("fails", "exit 1"), ("odd", 'echo "not a path"')):
        script(tmp_path / name, "npm", body)
        env = {"PATH": f"{tmp_path / name}{os.pathsep}{os.defpath}"}
        assert find.npm_bin(env) is None and find.program("trial-acp", env) is None
    find.refresh()


def adapter_profile(**changes: object) -> Profile:
    made, problems = profiles.table(
        {
            "trial": {
                "title": "Trial",
                "command": ["trial-acp", "--stdio"],
                "needs": "trial",
                "needs_version": "2.1.328",
                "install": "npm install -g trial-acp",
                "env": {"TRIAL_EXECUTABLE": "{needs}", "TRIAL_PROTOCOL": "v1"},
                "remove": ["TRIAL_API_KEY"],
                **changes,
            }
        }
    )
    assert problems == []
    return made["trial"]


@needs_sh
def test_how_a_profile_is_started(tmp_path: Path) -> None:
    bin = tmp_path / "bin"
    adapter = script(bin, "trial-acp", "true")
    vendor = script(bin, "trial", 'echo "2.1.400 (Trial)"')
    base = {"PATH": f"{bin}{os.pathsep}{os.defpath}", "TRIAL_API_KEY": "sk-1", "HOME": "/h"}
    found = find.launch(adapter_profile(), base)
    assert found.argv == (str(adapter), "--stdio")
    assert found.missing == "" and found.removed == ("TRIAL_API_KEY",)
    assert (found.needs, found.version) == (str(vendor), "2.1.400")
    # The whole environment: the key is gone, and the adapter is pointed at
    # the copy of the vendor's program that the user installed.
    assert found.environment == {
        "PATH": base["PATH"],
        "HOME": "/h",
        "TRIAL_EXECUTABLE": str(vendor),
        "TRIAL_PROTOCOL": "v1",
    }


@needs_sh
def test_how_the_vendors_own_program_is_started_in_a_terminal(tmp_path: Path) -> None:
    bin = tmp_path / "bin"
    vendor = script(bin, "trial", "true")
    base = {"PATH": f"{bin}{os.pathsep}{os.defpath}", "TRIAL_API_KEY": "sk-1", "HOME": "/h"}
    # The adapter is not there, and is not needed: this way does not use it.
    found = find.own(adapter_profile(), base)
    assert found.argv == (str(vendor),) and found.needs == str(vendor)
    assert found.missing == "" and found.removed == ("TRIAL_API_KEY",)
    # The program has what its agent has: no key, and the profile's variables
    # but for the one that points an adapter at the program.
    assert found.environment == {"PATH": base["PATH"], "HOME": "/h", "TRIAL_PROTOCOL": "v1"}
    kept = find.own(adapter_profile(keep=["TRIAL_API_KEY"]), base)
    assert kept.removed == () and kept.kept == ("TRIAL_API_KEY",)
    assert kept.environment["TRIAL_API_KEY"] == "sk-1"
    # What is missing is said, with how it is installed.
    gone = find.own(adapter_profile(needs="absent", needs_install="brew install absent"), base)
    assert gone.missing == "absent is not installed, or is not on the PATH"
    assert gone.install == "brew install absent" and gone.needs is None
    bare = find.own(adapter_profile(needs=""), base)
    assert bare.missing == "Trial has no program of its own to run in a terminal"


@needs_sh
def test_a_path_that_the_profile_sets_is_the_one_that_is_searched(tmp_path: Path) -> None:
    old = script(tmp_path / "old", "trial-acp", "true")
    new = script(tmp_path / "new", "trial-acp", "true")
    vendor = script(tmp_path / "new", "trial", 'echo "2.1.400"')
    base = {"PATH": f"{tmp_path / 'old'}{os.pathsep}{os.defpath}"}
    # With the engine's PATH the old copy is found, and the vendor's program is not.
    assert find.launch(adapter_profile(), base).argv[0] == str(old)
    assert "trial is not installed" in find.launch(adapter_profile(), base).missing
    path = f"{tmp_path / 'new'}{os.pathsep}{os.defpath}"
    env = {"PATH": path, "TRIAL_EXECUTABLE": "{needs}"}
    found = find.launch(adapter_profile(env=env), base)
    assert found.missing == "" and found.argv[0] == str(new)
    assert found.environment == {"PATH": path, "TRIAL_EXECUTABLE": str(vendor)}


@needs_sh
def test_what_is_missing_is_said(tmp_path: Path) -> None:
    bin = tmp_path / "bin"
    base = {"PATH": f"{bin}{os.pathsep}{os.defpath}"}
    found = find.launch(adapter_profile(), base)
    assert found.missing == "trial-acp is not installed, or is not on the PATH"
    assert found.argv == ("trial-acp", "--stdio")
    script(bin, "trial-acp", "true")
    found = find.launch(adapter_profile(), base)
    assert found.missing == "trial is not installed, or is not on the PATH"
    assert "TRIAL_EXECUTABLE" not in found.environment  # there is no path to give it
    script(bin, "trial", 'echo "2.1.99"')
    found = find.launch(adapter_profile(), base)
    assert found.missing == "trial 2.1.99 is too old: Trial needs 2.1.328 or newer"
    # With no version asked for, none is read.
    found = find.launch(adapter_profile(needs_version=""), base)
    assert found.missing == "" and found.version is None
    # A version that cannot be read stops nothing.
    script(bin, "trial", 'echo "development build"')
    assert find.launch(adapter_profile(), base).missing == ""


@needs_sh
def test_how_what_is_missing_is_installed(tmp_path: Path) -> None:
    bin = tmp_path / "bin"
    base = {"PATH": f"{bin}{os.pathsep}{os.defpath}"}
    profile = adapter_profile(install="npm i trial-acp", needs_install="curl trial.example | sh")
    # The command is for the program that is missing, and not for the other.
    assert find.launch(profile, base).install == "npm i trial-acp"
    script(bin, "trial-acp", "true")
    assert find.launch(profile, base).install == "curl trial.example | sh"
    script(bin, "trial", 'echo "2.1.99"')
    found = find.launch(profile, base)
    assert "is too old" in found.missing and found.install == "curl trial.example | sh"
    script(bin, "trial", 'echo "2.1.400"')
    assert find.launch(profile, base).install == ""
    # A profile that does not say how the vendor's program is installed shows nothing for it.
    (bin / "trial").unlink()
    assert find.launch(adapter_profile(install="npm i trial-acp"), base).install == ""
    # One program that is both, as `agy` is, is installed as the profile says.
    one = Profile("one", "One", ("one", "acp"), needs="one", install="curl one.example | sh")
    found = find.launch(one, base)
    assert found.missing == "one is not installed, or is not on the PATH"
    assert found.install == "curl one.example | sh"


@needs_sh
def test_a_variable_that_selects_a_cloud_provider(tmp_path: Path) -> None:
    bin = tmp_path / "bin"
    script(bin, "trial-acp", "true")
    script(bin, "trial", 'echo "2.1.400"')
    base = {"PATH": f"{bin}{os.pathsep}{os.defpath}", "TRIAL_API_KEY": "sk-1"}
    profile = adapter_profile(
        providers={"TRIAL_USE_BEDROCK": "Bedrock", "TRIAL_USE_VERTEX": "Vertex"}
    )
    assert find.launch(profile, base).provider == ""
    found = find.launch(profile, {**base, "TRIAL_USE_VERTEX": "1"})
    # The variable is left alone, because an organisation sets it on purpose.
    assert found.provider == "Vertex" and found.environment["TRIAL_USE_VERTEX"] == "1"
    for off in ("", "0", "false", "No"):
        assert find.launch(profile, {**base, "TRIAL_USE_BEDROCK": off}).provider == ""
    # A key that the profile keeps is passed on, and the launch says which.
    assert (found.removed, found.kept) == (("TRIAL_API_KEY",), ())
    kept = find.launch(adapter_profile(keep=("TRIAL_API_KEY",)), base)
    assert (kept.removed, kept.kept) == ((), ("TRIAL_API_KEY",))
    assert kept.environment["TRIAL_API_KEY"] == "sk-1"


# -- profiles -----------------------------------------------------------------------------


def test_the_builtin_profiles() -> None:
    assert list(BUILTIN) == ["claude", "codex", "antigravity"]
    claude = BUILTIN["claude"]
    assert (claude.title, claude.command) == ("Claude", ("claude-agent-acp",))
    assert (claude.needs, claude.needs_version) == ("claude", "2.1.328")
    assert claude.env == {"CLAUDE_CODE_EXECUTABLE": "{needs}", "CLAUDE_AGENT_ACP_PROTOCOL": "v1"}
    assert claude.sign_in == ("claude", "auth", "login")
    assert (claude.unguarded, claude.busy) == (("bypassPermissions",), "steer")
    # Only Claude's adapter is known to clear the context with a command.
    assert (claude.clears, BUILTIN["codex"].clears, BUILTIN["antigravity"].clears) == (
        ("clear",),
        (),
        (),
    )
    codex = BUILTIN["codex"]
    assert (codex.command, codex.env) == (("codex-acp",), {"CODEX_PATH": "{needs}"})
    assert (codex.unguarded, codex.busy) == (("agent-full-access",), "steer")
    agy = BUILTIN["antigravity"]
    assert (agy.command, agy.needs, agy.busy) == (("agy", "acp"), "agy", "send")
    assert agy.sign_in == ("agy", "acp", "--login") and agy.unguarded == ()
    assert agy.install == "curl -fsSL https://antigravity.google/cli/install.sh | bash"
    # Whose hooks each one's own program has, in the terminal panel.
    assert [profile.hooks for profile in BUILTIN.values()] == list(profiles.HOOKS)
    # What stage 4 added: how each signs out, which of its ways are billed
    # per token, and the variables that select a cloud provider.
    assert (claude.sign_out, codex.sign_out, agy.sign_out) == (
        ("claude", "auth", "logout"),
        ("codex", "logout"),
        (),  # `agy` has no command that signs out
    )
    assert (claude.per_token, codex.per_token, agy.per_token) == (
        ("console-login",),
        ("api-key",),
        ("gemini-api-key",),
    )
    assert claude.providers == {
        "CLAUDE_CODE_USE_BEDROCK": "Bedrock",
        "CLAUDE_CODE_USE_VERTEX": "Vertex AI",
        "CLAUDE_CODE_USE_FOUNDRY": "Foundry",
    }
    assert codex.providers == {} and "GOOGLE_GENAI_USE_VERTEXAI" in agy.providers
    # The vendor's own program is installed otherwise than its adapter is.
    assert claude.needs_install and codex.needs_install and not agy.needs_install
    # No built-in profile passes an argument that turns off an agent's questions.
    for profile in BUILTIN.values():
        words = " ".join((*profile.command, *profile.sign_in)).lower()
        assert "skip-permissions" not in words and "bypass" not in words and "yolo" not in words
    # Anthropic does not allow this name in another product's feature.
    assert all("Claude Code" not in profile.title for profile in BUILTIN.values())
    with pytest.raises(AttributeError):
        claude.title = "Other"  # pyright: ignore[reportAttributeAccessIssue]


def test_a_profile_from_the_option() -> None:
    made = profiles.from_option(
        "gemini",
        {"title": "Gemini CLI", "command": ["gemini", "--acp"], "remove": ["GEMINI_API_KEY"]},
    )
    assert made == Profile(
        name="gemini", title="Gemini CLI", command=("gemini", "--acp"), remove=("GEMINI_API_KEY",)
    )
    assert (made.busy, made.needs, made.env) == ("queue", "", {})
    assert profiles.from_option("mine", {"command": ["mine"]}).title == "mine"


def test_the_option_changes_a_builtin_profile_and_leaves_the_rest() -> None:
    found, problems = profiles.table(
        {
            "claude": {"keep": ["ANTHROPIC_API_KEY"], "busy": "send"},
            "gemini": {"command": ["gemini"], "clears": ["clear", "reset"]},
        }
    )
    assert problems == [] and list(found) == ["claude", "codex", "antigravity", "gemini"]
    claude = found["claude"]
    assert claude.keep == ("ANTHROPIC_API_KEY",) and claude.busy == "send"
    assert claude.command == BUILTIN["claude"].command and claude.env == BUILTIN["claude"].env
    assert found["codex"] is BUILTIN["codex"]
    assert found["gemini"].clears == ("clear", "reset")
    assert BUILTIN["claude"].keep == ()  # the built-in one is not changed


@pytest.mark.parametrize(
    ("entry", "said"),
    [
        ("claude-agent-acp", "agents.x must be a table"),
        ({"title": "X"}, "agents.x must have a command, because it is not a built-in agent"),
        ({"command": "x --acp"}, "agents.x.command must be a list of strings"),
        ({"command": []}, "agents.x.command must name a program"),
        ({"command": ["x"], "remove": [1]}, "agents.x.remove must be a list of strings"),
        ({"command": ["x"], "title": 3}, "agents.x.title must be a string"),
        ({"command": ["x"], "env": {"A": 1}}, "agents.x.env must be a table of strings"),
        ({"command": ["x"], "providers": ["A"]}, "agents.x.providers must be a table of strings"),
        ({"command": ["x"], "sign_out": "x out"}, "agents.x.sign_out must be a list of strings"),
        ({"command": ["x"], "busy": "drop"}, "agents.x.busy must be one of queue, send, steer"),
        (
            {"command": ["x"], "hooks": "cursor"},
            "agents.x.hooks must be one of claude, codex, antigravity, or empty",
        ),
        ({"command": ["x"], "comand": ["y"]}, "agents.x has no field comand"),
    ],
)
def test_an_entry_that_is_not_right_says_why(entry: object, said: str) -> None:
    with pytest.raises(ProfileError, match=said):
        profiles.from_option("x", entry)


def test_a_bad_entry_changes_nothing_and_the_others_are_still_made() -> None:
    found, problems = profiles.table(
        {"claude": {"busy": "never"}, "good": {"command": ["good"]}, "bad": {}}
    )
    assert found["claude"] is BUILTIN["claude"] and "good" in found and "bad" not in found
    assert len(problems) == 2 and problems[0].startswith("agents.claude.busy")
    assert profiles.table(None) == (BUILTIN, [])
    assert profiles.table(["claude"])[1] == ["agents must be a table from a name to a table"]

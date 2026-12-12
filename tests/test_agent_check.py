"""The tool `python -m rig.tools.acpcheck`, run against the scripted agent
(`tests/acpkit.py`).  It starts a real process with `rig.transport.Transport`,
with the framing of ACP and an environment of its own, so these tests also
cover the two arguments that the transport gained (doc/ACP.md 17)."""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import acpkit
import pytest

from rig.agent import find
from rig.agent.jsonrpc import RemoteError
from rig.agent.profiles import Profile
from rig.tools import acpcheck


@pytest.fixture(autouse=True)
def no_npm(monkeypatch: pytest.MonkeyPatch) -> None:
    """No test asks the `npm` of the machine that it runs on."""
    monkeypatch.setattr(find, "npm_bin", lambda environment: None)


def scripted(script: str, *arguments: str, **fields: Any) -> Profile:
    return Profile(
        name="scripted", title="Scripted", command=acpkit.command(script, *arguments), **fields
    )


def run(
    profile: Profile, cwd: Path, base: dict[str, str] | None = None, **options: Any
) -> acpcheck.Report:
    launch = find.launch(profile, dict(os.environ) if base is None else base)
    assert launch.missing == ""
    options.setdefault("wait", 0.2)
    return asyncio.run(acpcheck.check(profile, launch, cwd, **options))


def text(report: acpcheck.Report, **options: Any) -> str:
    return "\n".join(acpcheck.render(report, **options))


def test_what_an_agent_says_that_it_is(tmp_path: Path) -> None:
    report = run(scripted("plain"), tmp_path)
    assert report.error == "" and report.returncode == 0
    found = report.initialized
    assert found is not None and found.agent is not None
    assert (found.agent.name, found.agent.version) == ("acpkit", "1.2.3")
    assert found.capabilities.load_session and found.capabilities.close_session
    assert [method.kind for method in found.auth_methods] == ["agent", "terminal"]
    assert report.opened is None and not report.session  # no session was asked for
    said = text(report)
    assert "agent     acpkit 1.2.3  (Scripted agent)" in said
    assert "sessions  load yes, resume yes, list yes, close yes" in said
    assert "sign in   browser (agent): Sign in with a browser" in said
    assert "sign in   login (terminal): Sign in here." in said and "sets ['ACPKIT_LOGIN']" in said
    assert "session/new" not in said and "FAILED" not in said


def test_a_session_gives_the_modes_the_options_and_the_commands(tmp_path: Path) -> None:
    record = tmp_path / "record.jsonl"
    report = run(scripted("plain", "--record", str(record)), tmp_path, session=True)
    assert report.error == "" and not report.wanted_login
    assert report.opened is not None and report.opened.session_id == "session-1"
    assert report.opened.modes is not None and report.opened.modes.current == "default"
    assert [option.id for option in report.opened.options] == ["model", "effort", "fast"]
    assert report.commands is not None
    assert [command.name for command in report.commands] == ["review", "compact"]
    assert report.updates == {"available_commands_update": 1, "made_up_update (not known)": 1}
    assert report.notified == {"auth/status_update": 1}  # an extension, which is dropped
    said = text(report)
    assert "other notifications: auth/status_update x1" in said
    assert "the agent wanted no login" in said
    assert "modes     default, plan, yolo  (now default)" in said
    assert "option    model (select, model) = 'large': large, small" in said
    assert "option    fast (boolean) = False" in said
    assert "command   /review  Review the changes  [what to review]" in said
    # What the agent was sent: no prompt, and the session is closed because it can be.
    sent = [json.loads(line) for line in record.read_text(encoding="utf-8").splitlines()]
    assert [message["method"] for message in sent] == ["initialize", "session/new", "session/close"]
    assert sent[0]["params"]["clientInfo"]["name"] == "rig"
    assert "fs" not in sent[0]["params"]["clientCapabilities"]
    assert sent[1]["params"] == {"cwd": str(tmp_path), "mcpServers": []}


def test_the_trial_of_the_buffer_tools_says_whether_the_agent_started_the_server(
    tmp_path: Path,
) -> None:
    record = tmp_path / "record.jsonl"
    profile = scripted("tools", "--record", str(record))
    report = run(profile, tmp_path, session=True, offer_tools=True)
    assert report.error == "" and report.tools
    assert report.tool_requests == ["initialize", "tools/list"]
    assert "the agent started Rig's MCP server, which sent: initialize, tools/list" in text(report)
    sent = [json.loads(line) for line in record.read_text(encoding="utf-8").splitlines()]
    (server,) = sent[1]["params"]["mcpServers"]
    assert server["name"] == "rig" and server["args"][0] == "-I"
    # The socket is gone when the run is over.
    assert not Path(server["env"][0]["value"]).exists()
    # An agent that starts no server, and a run that names none.
    report = run(scripted("plain"), tmp_path, session=True, offer_tools=True)
    assert "the agent did not start Rig's MCP server" in text(report)
    report = run(scripted("tools"), tmp_path, session=True)
    assert not report.tools and "MCP server" not in text(report)


def test_the_agent_is_given_the_environment_of_the_launch_and_no_other(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TRIAL_API_KEY", "sk-not-to-be-passed")
    monkeypatch.setenv("TRIAL_OTHER", "passed")
    profile = scripted("plain", remove=("TRIAL_API_KEY",), env={"TRIAL_PROTOCOL": "v1"})
    report = run(profile, tmp_path)
    assert report.launch.removed == ("TRIAL_API_KEY",)
    names = report.received[0]["result"]["_meta"]["environment"]
    assert "TRIAL_API_KEY" not in names  # though the engine has it
    assert "TRIAL_PROTOCOL" in names and "TRIAL_OTHER" in names and "PATH" in names
    assert "not passed to the agent: TRIAL_API_KEY" in "\n".join(
        acpcheck.describe(profile, report.launch)
    )


def test_an_agent_that_wants_a_login(tmp_path: Path) -> None:
    report = run(scripted("login"), tmp_path, session=True)
    assert report.wanted_login and report.opened is None and report.error == ""
    assert "the agent wanted a login: Authentication required" in text(report)


def test_an_agent_that_sends_only_what_it_must(tmp_path: Path) -> None:
    report = run(scripted("bare"), tmp_path, session=True)
    assert report.error == "" and report.opened == acpcheck.acp.Opened("session-1")
    said = text(report)
    assert "agent     it did not say" in said and "ways to sign in: none given" in said
    assert "modes     none" in said and "options   none" in said
    assert "commands  none were sent" in said


def test_an_agent_that_speaks_another_version(tmp_path: Path) -> None:
    report = run(scripted("newer"), tmp_path, session=True)
    assert "speaks version 2 of the protocol" in report.error and report.opened is None


def test_a_line_that_is_not_json_ends_the_connection(tmp_path: Path) -> None:
    report = run(scripted("garbage"), tmp_path, session=True)
    assert "it sent what is not a message" in report.error
    assert "this line is not JSON" in report.error
    assert report.initialized is not None  # the message before the bad line was still taken
    assert report.returncode != 0  # it was killed


def test_an_agent_that_stops(tmp_path: Path) -> None:
    report = run(scripted("crash"), tmp_path)
    assert report.error == "The agent stopped before it answered initialize"
    assert report.returncode == 3 and "acpkit: it broke" in report.log
    said = text(report)
    assert "FAILED" in said and "exit status 3" in said and "acpkit: it broke" in said


def test_an_agent_that_never_answers(tmp_path: Path) -> None:
    report = run(scripted("silent"), tmp_path, limit=0.5)
    assert report.error == "The agent did not answer initialize in 0.5 seconds"
    assert report.returncode is not None


def test_a_program_that_cannot_be_run(tmp_path: Path) -> None:
    profile = Profile(name="gone", title="Gone", command=(str(tmp_path / "not-there"),))
    launch = find.Launch(profile.command, dict(os.environ), ())
    report = asyncio.run(acpcheck.check(profile, launch, tmp_path))
    assert "could not run" in report.error and report.returncode == 127


def test_nothing_is_accepted_for_the_user(tmp_path: Path) -> None:
    record = tmp_path / "record.jsonl"
    (tmp_path / "notes.txt").write_text("first line\nsecond line\n", encoding="utf-8")
    report = run(scripted("asks", "--record", str(record)), tmp_path, session=True)
    assert report.error == ""
    assert [method for method, _ in report.asked] == ["session/request_permission", "made/up"]
    assert report.files == []  # it was not offered, so it was not asked for
    sent = [json.loads(line) for line in record.read_text(encoding="utf-8").splitlines()]
    answers = [message for message in sent if "method" not in message]
    assert answers[0]["result"] == {"outcome": {"outcome": "cancelled"}}
    assert answers[1]["error"]["code"] == -32601
    assert "the agent asked session/request_permission: {" in text(report)


def test_the_trial_that_offers_files(tmp_path: Path) -> None:
    record = tmp_path / "record.jsonl"
    work = tmp_path / "work"
    work.mkdir()
    (work / "notes.txt").write_text("first line\nsecond line\n", encoding="utf-8")
    (tmp_path / "outside.txt").write_text("not the session's\n", encoding="utf-8")
    report = run(scripted("asks", "--record", str(record)), work, session=True, offer_files=True)
    assert report.error == ""
    assert report.files == [str(work / "notes.txt"), os.path.join(str(work), "../outside.txt")]
    sent = [json.loads(line) for line in record.read_text(encoding="utf-8").splitlines()]
    assert sent[0]["params"]["clientCapabilities"]["fs"] == {"readTextFile": True}
    answers = [message for message in sent if "method" not in message]
    assert answers[1]["result"] == {"content": "first line\n"}  # one line was asked for
    assert answers[2]["error"]["code"] == -32002  # a file that is not the session's
    assert "files asked for with fs/read_text_file" in text(report)


def read(cwd: Path, **params: object) -> str:
    return acpcheck._read_file(cwd, params)["content"]  # pyright: ignore[reportPrivateUsage]


def test_the_trial_reads_part_of_a_regular_file_and_nothing_else(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    file = tmp_path / "notes.txt"
    file.write_text("one\ntwo\nthree\nfour\n", encoding="utf-8")
    assert read(tmp_path, path=str(file)) == "one\ntwo\nthree\nfour\n"
    assert read(tmp_path, path=str(file), line=2, limit=2) == "two\nthree\n"
    assert read(tmp_path, path=str(file), line=4) == "four\n"
    assert read(tmp_path, path=str(file), line=9) == "" == read(tmp_path, path=str(file), limit=0)
    # No more than the bound is given, of a file of many lines or of one long line.
    monkeypatch.setattr(acpcheck, "MAX_FILE", 6)
    assert read(tmp_path, path=str(file)) == "one\ntw"
    file.write_text("x" * 100, encoding="utf-8")
    assert read(tmp_path, path=str(file)) == "x" * 6
    for bad in ({}, {"path": "notes.txt"}, {"path": str(tmp_path)}, {"path": str(tmp_path / "no")}):
        with pytest.raises(RemoteError):
            read(tmp_path, **bad)


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="there are no named pipes here")
def test_the_trial_does_not_wait_for_a_named_pipe(tmp_path: Path) -> None:
    pipe = tmp_path / "pipe"
    os.mkfifo(pipe)
    # Opening it would wait for a writer that never comes.
    with pytest.raises(RemoteError, match="not a regular file"):
        read(tmp_path, path=str(pipe))


def test_a_long_description_is_cut_to_one_line() -> None:
    short = acpcheck._short  # pyright: ignore[reportPrivateUsage]
    assert short("Review the changes") == "Review the changes"
    assert short("First line\nsecond line") == "First line"
    cut = short("word " * 80)
    assert len(cut) == acpcheck.MAX_DESCRIPTION and cut.endswith("…")


def test_the_transport_can_be_imported_before_the_language_servers() -> None:
    # `rig.lsp` imports its client, which imports `rig.transport`.  So the
    # transport must not need `rig.lsp` in order to be imported, whichever
    # of the two is asked for first.
    code = (
        "import sys, rig\n"
        "for name in [n for n in sys.modules if n.startswith(('rig.lsp', 'rig.dap', 'rig.transport'))]:\n"
        "    del sys.modules[name]\n"
        "import rig.transport, rig.lsp.client\n"
        "assert rig.lsp.client.Transport is rig.transport.Transport\n"
    )
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stderr[-2000:]


# -- the command line ---------------------------------------------------------------------


@pytest.fixture
def no_shell(monkeypatch: pytest.MonkeyPatch) -> None:
    """The PATH is the one that the tests have, not the login shell's."""
    monkeypatch.setattr(find, "login_path", lambda: (None, ""))
    find.refresh()


def test_the_tool_from_the_command_line(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], no_shell: None
) -> None:
    agents = {"scripted": {"title": "Scripted", "command": list(acpkit.command("plain"))}}
    status = acpcheck.main(
        ["scripted", "--session", "--cwd", str(tmp_path), "--wait", "0.2", "--raw"], agents
    )
    out = capsys.readouterr().out
    assert status == 0
    assert out.startswith("scripted (Scripted)\n")
    # The program is Python here, so the version that is read is Python's.
    assert f"program   {sys.executable}" in out
    assert "({}.{}.{})".format(*sys.version_info[:3]) in out
    assert "agent     acpkit 1.2.3" in out and "session   session-1" in out
    assert (
        "every message that the agent sent:" in out and '"sessionUpdate": "made_up_update"' in out
    )


def test_the_tool_says_what_is_wrong(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], no_shell: None
) -> None:
    agents = {
        "absent": {"command": ["rig-no-such-agent"], "install": "npm install -g no-such-agent"},
        "crash": {"command": list(acpkit.command("crash"))},
        "bad": {"comand": ["x"]},
    }
    assert acpcheck.main(["nobody"], agents) == 2
    out = capsys.readouterr().out
    assert "note: agents.bad has no field comand" in out
    assert "No agent is named nobody: there are claude, codex, antigravity, absent, crash" in out
    assert acpcheck.main(["absent"], agents) == 2
    out = capsys.readouterr().out
    assert "rig-no-such-agent is not installed" in out
    assert "to install it: npm install -g no-such-agent" in out
    assert acpcheck.main(["crash", "--cwd", str(tmp_path)], agents) == 1
    assert "FAILED: The agent stopped before it answered initialize" in capsys.readouterr().out
    assert acpcheck.main(["crash", "--cwd", str(tmp_path / "not-there")], agents) == 2


def test_the_agents_of_the_users_settings(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    file = tmp_path / "settings.toml"
    monkeypatch.setattr(acpcheck.paths, "settings_file", lambda: file)
    assert acpcheck.user_agents() == (None, "")  # there is no file
    file.write_text(
        '[options]\nwrap = false\n[options.agents.gemini]\ncommand = ["gemini", "--acp"]\n'
    )
    assert acpcheck.user_agents() == ({"gemini": {"command": ["gemini", "--acp"]}}, "")
    file.write_text("[options\n")
    found, problem = acpcheck.user_agents()
    assert found is None and str(file) in problem

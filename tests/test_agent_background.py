"""The background tasks of agents (doc/ACP.md 32): the reading of `ps`, the
tasks, the figures and the panel's rows, with no process."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from rig.agent import acp
from rig.agent import background as bg
from rig.agent.transcript import Entry

# What Claude Code runs a command in, as `ps` shows it (ACP 32.2).
CLAUDE = (
    "/bin/zsh -c source /Users/me/.claude/shell-snapshots/snapshot-zsh-1-x.sh 2>/dev/null"
    " || true && \\builtin setopt NO_EXTENDED_GLOB 2>/dev/null || true && eval 'npm test"
    " -- --watch=false' < /dev/null && pwd -P >| /var/folders/x/claude-1-cwd"
)


def line(
    pid: int,
    ppid: int,
    args: str,
    *,
    cpu: str = "0.0",
    rss: int = 1024,
    ran: str = "00:10",
    used: str = "0:00.50",
) -> str:
    return f"{pid:>5} {ppid:>5} {cpu:>5} {rss:>7} {ran:>11} {used:>11} {args}"


def table(*lines: str) -> dict[int, bg.Process]:
    return bg.processes("\n".join(lines))


def session(
    pid: int, label: str = "claude", entries: list[Entry] | None = None, workspace: Any = None
) -> Any:
    found = list(entries or [])
    return SimpleNamespace(
        pid=pid,
        alive=True,
        label=label,
        workspace=workspace or SimpleNamespace(name="rig"),
        transcript=SimpleNamespace(tools=lambda: found),
    )


def tool(title: str, ident: str = "t1", text: str = "") -> Entry:
    entry = Entry("tool", ident=ident, title=title, tool_kind="execute")
    if text:
        entry.content = (acp.Text(text),)
    return entry


def sampler() -> bg.Sampler:
    found = bg.Sampler(unlisted=False)
    found.runs = {}  # no file is read
    return found


# -- reading `ps` ----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "seconds"),
    [
        ("00:05", 5),
        ("01:02:03", 3723),
        ("2-01:00:00", 2 * 86400 + 3600),
        ("0:00.50", 0.5),  # macOS's `time`
        ("12:34.56", 754.56),
        ("00:00:01", 1),  # Linux's `time`
    ],
)
def test_clock_reads_the_times_of_both_systems(text: str, seconds: float) -> None:
    assert bg.clock(text) == pytest.approx(seconds)


def test_clock_refuses_what_is_not_a_time() -> None:
    assert bg.clock("x-00:01") is None
    assert bg.clock("1:2:3:4") is None
    assert bg.clock("ab") is None


def test_processes_reads_each_line_and_joins_a_split_argument() -> None:
    found = table(
        line(10, 1, "node claude-agent-acp", cpu="1.5", rss=2048),
        line(11, 10, "/bin/bash -c cat <<'EOF'"),
        "hello",
        "EOF",
    )
    assert found[10] == bg.Process(10, 1, 1.5, 2048, 10.0, 0.5, "node claude-agent-acp")
    assert found[11].args == "/bin/bash -c cat <<'EOF'\nhello\nEOF"


def test_processes_reads_a_decimal_comma() -> None:
    assert table(line(10, 1, "x", cpu="2,5"))[10].cpu == 2.5


# -- the tasks -------------------------------------------------------------------------


def test_shell_command_takes_claude_codes_script_away() -> None:
    assert bg.shell_command(CLAUDE) == "npm test -- --watch=false"


def test_shell_command_reads_a_quote_inside_the_command() -> None:
    args = "/bin/zsh -c source x.sh && eval 'echo '\"'\"'hi'\"'\"'' < /dev/null && pwd -P"
    assert bg.shell_command(args) == "echo 'hi'"


def test_shell_command_reads_codexs_login_shell() -> None:
    assert bg.shell_command("/bin/bash -lc npm run build") == "npm run build"
    assert bg.shell_command("bash -l -c make") == "make"


def test_shell_command_is_none_for_what_is_not_a_command() -> None:
    assert bg.shell_command("node server.js") is None
    assert bg.shell_command("-zsh") is None  # a login shell
    assert bg.shell_command("/bin/sh script.sh") is None
    assert bg.shell_command("bash --rcfile x") is None


def test_tasks_under_are_the_topmost_shells() -> None:
    procs = table(
        line(10, 1, "node claude-agent-acp"),
        line(11, 10, "claude --output-format stream-json"),
        line(12, 11, CLAUDE),
        line(13, 12, "node npm test"),
        line(14, 13, "/bin/sh -c jest"),  # a part of 12
        line(15, 11, "node some-mcp-server"),
        line(16, 1, "/bin/sh -c not ours"),
    )
    assert bg.tasks_under(procs, bg.children(procs), 10) == [12]
    assert bg.subtree(bg.children(procs), 12) == [12, 13, 14]


# -- the figures -----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "share"),
    [
        ("....................  [ 45%]", 0.45),
        ("tests/a.py ...\ntests/b.py ..  [100%]\n", 1.0),
        ("Compiling [12/40] foo.c", 0.3),
        ("\x1b[32m 50%\x1b[0m done", 0.5),
        ("50% then 75%", 0.75),
        ("no figures here", None),
        ("2026-12-14 report/3 12:00", None),
        ("", None),
    ],
)
def test_progress_of_reads_a_percentage_or_a_count(text: str, share: float | None) -> None:
    assert bg.progress_of(text) == (pytest.approx(share) if share is not None else None)


def test_progress_of_takes_the_latest_line_that_has_one() -> None:
    assert bg.progress_of("[ 10%]\n[ 20%]\nsummary line") == pytest.approx(0.2)


def test_outlook_from_progress_says_the_time_left_once_settled() -> None:
    assert bg.outlook(3, 0.5, None) == (0.5, "50%")
    assert bg.outlook(60, 0.5, None) == (0.5, "50% · 1m 0s left")


def test_outlook_from_earlier_runs_is_a_guess_that_says_so() -> None:
    assert bg.outlook(30, None, 120) == (0.25, "about 1m 30s left")
    assert bg.outlook(150, None, 120) == (0.99, "longer than the usual 2m 0s")
    assert bg.outlook(30, None, None) == (None, "")


def test_memory_is_in_megabytes_and_gigabytes() -> None:
    assert bg.memory(0) == "0 MB"
    assert bg.memory(100) == "1 MB"
    assert bg.memory(312 * 1024) == "312 MB"
    assert bg.memory(int(1.25 * 1024 * 1024)) == "1.2 GB"


def test_gpu_of_reads_ioreg_and_nvidia_smi() -> None:
    assert bg.gpu_of('| "PerformanceStatistics" = {"Device Utilization %"=23,"x"=1}') == 23
    assert bg.gpu_of("17\n42\n") == 42
    assert bg.gpu_of("") is None


# -- tool calls ------------------------------------------------------------------------


def test_tie_finds_the_latest_tool_call_of_the_command() -> None:
    first, second = tool("`npm test`", "a"), tool("`npm test`", "b")
    other = Entry("tool", ident="c", title="`npm test`", tool_kind="read")
    assert bg.tie([first, second, other], "npm test") is second
    assert bg.tie([first], "make") is None


def test_tie_takes_a_title_that_begins_the_command() -> None:
    entry = tool("`npm test -- --watch`")
    assert bg.tie([entry], "npm test -- --watch=false") is entry
    assert bg.tie([tool("`ls`")], "ls -la") is None  # too short to be sure


def test_output_file_is_what_claude_codes_answer_names() -> None:
    entry = tool(
        "`npm test`",
        text="Command running in background with ID: b1. Output is being written to: /tmp/t/b1.output",
    )
    assert bg.output_file(entry) == Path("/tmp/t/b1.output")
    assert bg.output_file(tool("`ls`")) is None


# -- the sampler -----------------------------------------------------------------------


def test_take_finds_a_task_ties_it_and_sums_its_processes(tmp_path: Path) -> None:
    output = tmp_path / "b1.output"
    output.write_text("....  [ 40%]\n")
    entry = tool("`npm test -- --watch=false`", text=f"Output is being written to: {output}")
    agent = session(10, entries=[entry])
    s = sampler()
    procs = table(
        line(10, 1, "node claude-agent-acp"),
        line(12, 10, CLAUDE, cpu="0.0", rss=1024, used="0:01.00"),
        line(13, 12, "node npm test", cpu="50.0", rss=2048, used="0:02.00"),
    )
    assert s.take(procs, [agent], now=100.0) == []
    task = s.tasks[12]
    assert (task.command, task.entry, task.members) == (
        "npm test -- --watch=false",
        entry,
        [12, 13],
    )
    assert (task.cpu, task.rss, task.progress) == (50.0, 3072, pytest.approx(0.4))
    # Two seconds later the CPU is what was used in them.
    procs = table(
        line(10, 1, "node claude-agent-acp"),
        line(12, 10, CLAUDE, used="0:01.00", ran="00:12"),
        line(13, 12, "node npm test", used="0:04.00", ran="00:12"),
    )
    s.take(procs, [agent], now=102.0)
    assert task.cpu == pytest.approx(100.0)
    assert task.ran == 12


def test_a_task_is_followed_after_its_session_and_its_end_is_kept() -> None:
    agent = session(10)
    s = sampler()
    s.take(
        table(line(10, 1, "node acp"), line(12, 10, "/bin/bash -lc make", ran="00:30")),
        [agent],
        1.0,
    )
    # The agent is gone and the shell is under the first process now (BT8).
    agent.alive = False
    s.take(table(line(12, 1, "/bin/bash -lc make", ran="00:40")), [agent], 3.0)
    assert list(s.tasks) == [12]
    described = s.describe(None)
    assert described is not None
    assert described["groups"][0]["title"] == bg.ENDED
    assert described["groups"][0]["rows"][0]["session"] is None
    ended = s.take(table(), [agent], 5.0)
    assert [t.command for t in ended] == ["make"]
    assert s.runs == {"make": [40.0]}
    assert s.describe(None) is None  # no session lives and no task is followed


def test_a_process_given_a_tasks_id_is_another_task() -> None:
    agent = session(10)
    s = sampler()
    s.take(table(line(10, 1, "node acp"), line(12, 10, "bash -c one", ran="00:05")), [agent], 1.0)
    ended = s.take(
        table(line(10, 1, "node acp"), line(12, 10, "bash -c two", ran="00:01")), [agent], 3.0
    )
    assert [t.command for t in ended] == ["one"]
    assert s.tasks[12].command == "two"


def test_earlier_runs_keep_five_of_each_command_and_give_the_median() -> None:
    s = sampler()
    for ran in (10, 20, 30, 40, 50, 60):
        s.ran(bg.Task(1, "", "make  all", ran=ran))
    assert s.runs == {"make all": [20.0, 30.0, 40.0, 50.0, 60.0]}
    assert s.usual(bg.Task(2, "", "make all")) == 40.0
    s.ran(bg.Task(3, "", "quick", ran=0.5))  # not listed, so not kept
    assert "quick" not in s.runs


def test_earlier_runs_are_written_and_read_again(tmp_path: Path) -> None:
    path = tmp_path / "runs.json"
    bg.write_runs(path, {"make": [1.0, 2.0]})
    assert bg.read_runs(path) == {"make": [1.0, 2.0]}
    path.write_text("not json")
    assert bg.read_runs(path) == {}
    path.write_text('{"make": [1, "x"], "2": 3}')
    assert bg.read_runs(path) == {"make": [1.0]}


def test_describe_groups_the_tasks_by_session_and_names_another_project() -> None:
    here, there = SimpleNamespace(name="rig"), SimpleNamespace(name="site")
    one = session(10, "claude", [tool("`npm test`")], here)
    two = session(20, "codex", [], there)
    s = sampler()
    s.gpu = 23.0
    s.runs = {"npm test": [120.0]}
    s.take(
        table(
            line(10, 1, "node acp"),
            line(11, 10, "bash -c npm test", ran="00:30", cpu="140.0", rss=312 * 1024),
            line(20, 1, "node codex-acp"),
            line(21, 20, "bash -lc sleep 0.1", ran="00:00"),  # under a second
            line(22, 20, "bash -lc cargo build", ran="01:05"),
        ),
        [one, two],
        1.0,
    )
    described = s.describe(here)
    assert described is not None
    assert (described["heading"], described["count"], described["gpu"]) == (
        "Background tasks",
        "2",
        "GPU 23%",
    )
    assert [g["title"] for g in described["groups"]] == ["claude", "codex · site"]
    row = described["groups"][0]["rows"][0]
    assert row == {
        "id": 11,
        "name": "npm test",
        "title": "npm test",
        "detail": "CPU 140% · 312 MB · 30s · about 1m 30s left",
        "bar": 0.25,
        "stop": "Stop npm test",
        "session": "claude",
        "tool": "t1",
    }
    assert described["groups"][1]["rows"][0]["detail"] == "CPU 0% · 1 MB · 1m 5s"
    assert described["empty"] is None


def test_describe_says_that_there_is_no_task() -> None:
    s = sampler()
    s.take(table(line(10, 1, "node acp")), [session(10)], 1.0)
    described = s.describe(None)
    assert described is not None
    assert (described["empty"], described["count"], described["gpu"], described["groups"]) == (
        bg.EMPTY,
        "",
        None,
        [],
    )
    s.unlisted = True
    assert s.describe(None)["empty"] == bg.UNLISTED  # type: ignore[index]


def test_stop_signals_each_process_from_the_bottom_up(monkeypatch: pytest.MonkeyPatch) -> None:
    sent: list[tuple[int, int]] = []
    monkeypatch.setattr(bg.os, "kill", lambda pid, which: sent.append((pid, which)))
    s = sampler()
    s.take(
        table(line(10, 1, "node acp"), line(12, 10, "bash -c make"), line(13, 12, "cc x.c")),
        [session(10)],
        1.0,
    )
    later: list[Any] = []
    assert s.stop(12, lambda seconds, fn: later.append((seconds, fn))) is s.tasks[12]
    assert sent == [(13, bg.signal.SIGTERM), (12, bg.signal.SIGTERM)]
    assert later[0][0] == bg.GRACE
    later[0][1]()
    assert sent[2:] == [(13, bg.signal.SIGKILL), (12, bg.signal.SIGKILL)]
    assert s.stop(99, lambda seconds, fn: None) is None


def test_take_says_below_each_tool_call_what_its_task_uses() -> None:
    entry = tool("`make`")
    agent = session(10, entries=[entry])
    s = sampler()
    procs = table(line(10, 1, "node acp"), line(12, 10, "bash -c make", ran="00:00"))
    s.take(procs, [agent], 1.0)
    assert entry.running is None and s.touched == []  # under a second: nothing yet
    s.take(table(line(10, 1, "node acp"), line(12, 10, "bash -c make", ran="00:03")), [agent], 3.0)
    assert entry.running == ("make", "CPU 0% · 1 MB · 3s")
    assert s.touched == [(agent, entry)]
    s.take(table(line(10, 1, "node acp"), line(12, 10, "bash -c make", ran="00:03")), [agent], 5.0)
    assert s.touched == []  # nothing changed
    s.take(table(line(10, 1, "node acp")), [agent], 7.0)
    assert entry.running is None and s.touched == [(agent, entry)]

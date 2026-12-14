"""The background tasks of agents (doc/ACP.md 32): what the agents' commands
still run, read from the table of processes.

A task is a shell that an agent started with `-c`, with every process under
it (ACP BT7).  Every two seconds, while a session is alive or a task is
followed, `Sampler.sample` reads the table with `ps` and works out each
task's figures.  Everything but `Sampler.sample` and `Sampler.stop` is a pure
function of its arguments, so that the tests need no process.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import shlex
import signal
import statistics
import sys
import time
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, cast

from rig.agent import acp
from rig.agent.transcript import Entry, elapsed

SHELLS = frozenset({"sh", "bash", "zsh", "dash", "fish"})
EVERY = 2.0  # seconds between samples
AT_LEAST = 1.0  # seconds that a task has run before it is listed (INTERFACE F5)
SETTLE = 5.0  # seconds that a task has run before its progress gives a time left
RUNS = 5  # of each command, kept for its usual length
COMMANDS = 200  # whose runs are kept
TAIL = 4096  # bytes of a task's output that are read for its progress
GRACE = 3.0  # seconds between SIGTERM and SIGKILL
WRITE_EVERY = 10.0  # seconds between writes of the earlier runs
RUNS_FILE = "agent-tasks.json"
PS = ("ps", "-A", "-o", "pid=,ppid=,pcpu=,rss=,etime=,time=,args=")
IOREG = ("ioreg", "-r", "-d", "1", "-w", "0", "-c", "IOAccelerator")
NVIDIA = ("nvidia-smi", "--query-gpu=utilization.gpu", "--format=csv,noheader,nounits")

# The words of the panel (P1: the engine says them).
HEADING = "Background tasks"
EMPTY = "No background tasks"
UNLISTED = "Rig cannot list processes on Windows"
ENDED = "Ended sessions"
GPU_TITLE = "The whole machine's use of the GPU"


# -- the table of processes ------------------------------------------------------------


@dataclass(frozen=True)
class Process:
    """A line of `ps`.  RSS is in KiB; ELAPSED and CPUTIME are in seconds."""

    pid: int
    ppid: int
    cpu: float
    rss: int
    elapsed: float
    cputime: float
    args: str


_LINE = re.compile(r"^\s*(\d+)\s+(\d+)\s+([\d.,]+)\s+(\d+)\s+([\d:.-]+)\s+([\d:.,-]+)\s(.*)$")


def clock(text: str) -> float | None:
    """The seconds of a time that `ps` writes: `[[dd-]hh:]mm:ss[.cc]`, as
    `etime` and `time` write it on macOS and on Linux.  None if it is not one."""
    days = 0
    if "-" in text:
        head, _, text = text.partition("-")
        if not head.isdigit():
            return None
        days = int(head)
    parts = text.replace(",", ".").split(":")
    if not 1 <= len(parts) <= 3:
        return None
    seconds = 0.0
    for part in parts:
        try:
            seconds = seconds * 60 + float(part)
        except ValueError:
            return None
    return days * 86400 + seconds


def processes(text: str) -> dict[int, Process]:
    """The processes in TEXT, the output of `PS`, by their ids.  A line that
    does not begin with the six numbers goes on the line before it: an
    argument can hold a newline."""
    found: dict[int, Process] = {}
    last: Process | None = None
    for line in text.splitlines():
        match = _LINE.match(line)
        if match is None:
            if last is not None:
                last = found[last.pid] = replace(last, args=f"{last.args}\n{line}")
            continue
        ran, used = clock(match[5]), clock(match[6])
        if ran is None or used is None:
            last = None
            continue
        last = Process(
            int(match[1]),
            int(match[2]),
            float(match[3].replace(",", ".")),
            int(match[4]),
            ran,
            used,
            match[7],
        )
        found[last.pid] = last
    return found


def children(table: Mapping[int, Process]) -> dict[int, list[int]]:
    """The processes of TABLE under each, by its id."""
    found: dict[int, list[int]] = {}
    for process in table.values():
        if process.ppid != process.pid:
            found.setdefault(process.ppid, []).append(process.pid)
    return found


def subtree(kids: Mapping[int, Sequence[int]], pid: int) -> list[int]:
    """PID and every process under it, each before those under it."""
    found = [pid]
    for each in found:
        found.extend(kids.get(each, ()))
    return found


# Claude Code runs a command as the word after `eval` in a script of its own.
_EVAL = re.compile(r"(?:^|&&|;|\|\||\n)\s*eval\s+(?=['\"])")


def shell_command(args: str) -> str | None:
    """The command that ARGS run, when they are a shell's with `-c`
    (`zsh -c …`, `bash -lc …`); None otherwise.  Claude Code's own script
    around the command is taken away (ACP 32.2)."""
    head, _, rest = args.partition(" ")
    if os.path.basename(head).lstrip("-") not in SHELLS:
        return None
    while rest.startswith("-"):
        word, _, after = rest.partition(" ")
        if not word.startswith("--") and "c" in word[1:]:
            return _unwrapped(after.strip())
        rest = after.lstrip()
    return None


def _unwrapped(script: str) -> str:
    match = _EVAL.search(script)
    if match is None:
        return script
    words = shlex.shlex(script[match.end() :], posix=True)
    words.whitespace_split = True
    try:
        word = words.get_token()
    except ValueError:  # a quote that is not closed
        return script
    return word if word else script


def tasks_under(
    table: Mapping[int, Process], kids: Mapping[int, Sequence[int]], root: int
) -> list[int]:
    """The topmost shells with `-c` under ROOT (ACP BT7), not ROOT itself."""
    found: list[int] = []
    waiting = list(kids.get(root, ()))
    while waiting:
        pid = waiting.pop()
        process = table.get(pid)
        if process is None:
            continue
        if shell_command(process.args) is not None:
            found.append(pid)
        else:
            waiting.extend(kids.get(pid, ()))
    return sorted(found)


# -- the figures -----------------------------------------------------------------------

_ESCAPE = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
_PERCENT = re.compile(r"(?<![\w.%/-])(\d{1,3}(?:\.\d+)?)\s?%")
_COUNT = re.compile(r"[\[(]\s*(\d+)\s*/\s*(\d+)\s*[\])]")


def progress_of(text: str) -> float | None:
    """How far a task has come, from the last lines of its output TEXT: the
    last percentage, `[ 45%]` or `45%`, or else the last count, `[12/40]`
    or `(12/40)`, in the latest line that has one.  None if no line has."""
    text = _ESCAPE.sub("", text).replace("\r", "\n")
    lines = [line for line in text.splitlines() if line.strip()][-5:]
    for line in reversed(lines):
        found: float | None = None
        for match in _PERCENT.finditer(line):
            value = float(match[1])
            if value <= 100:
                found = value / 100
        if found is None:
            for match in _COUNT.finditer(line):
                done, whole = int(match[1]), int(match[2])
                if 0 < whole and done <= whole:
                    found = done / whole
        if found is not None:
            return found
    return None


def outlook(ran: float, progress: float | None, usual: float | None) -> tuple[float | None, str]:
    """A task's bar and what is said of its end, after it has run RAN
    seconds.  From its PROGRESS when it reports one; otherwise from USUAL,
    the median of its earlier runs, as a guess that the words say is one
    (ACP 32.3).  With neither: no bar and no words."""
    if progress is not None:
        words = f"{round(progress * 100)}%"
        if ran >= SETTLE and 0 < progress < 1:
            words += f" · {elapsed(ran * (1 - progress) / progress)} left"
        return progress, words
    if usual is not None and usual > 0:
        if ran <= usual:
            return min(ran / usual, 0.99), f"about {elapsed(max(usual - ran, 1))} left"
        return 0.99, f"longer than the usual {elapsed(usual)}"
    return None, ""


def memory(kib: int) -> str:
    """KIB of memory as the panel writes it: `312 MB`, `1.2 GB`."""
    if kib >= 1024 * 1024:
        return f"{kib / (1024 * 1024):.1f} GB"
    return f"{max(round(kib / 1024), 1) if kib else 0} MB"


def usual_key(command: str) -> str:
    """What the earlier runs of COMMAND are kept under: its words, with
    each run of spaces made one."""
    return " ".join(command.split())


def usual(runs: Sequence[float]) -> float | None:
    """The median of RUNS, or None for none."""
    return statistics.median(runs) if runs else None


def gpu_of(text: str) -> float | None:
    """The use of the GPU, from 0 to 100, in what `ioreg` or `nvidia-smi`
    wrote: the largest, when there are several."""
    found = [float(m) for m in re.findall(r'"Device Utilization %"\s*=\s*(\d+)', text)]
    if not found:
        found = [float(line) for line in text.split() if re.fullmatch(r"\d+(\.\d+)?", line)]
    return max(found) if found else None


# -- tool calls ------------------------------------------------------------------------

_WRITTEN = re.compile(r"Output is being written to:\s*(\S+)")


def plain_title(title: str) -> str:
    """A tool call's TITLE as a command: without the backticks around it
    that `claude-agent-acp` puts there, and with its spaces made single."""
    title = title.strip()
    if len(title) >= 2 and title[0] == "`" and title[-1] == "`":
        title = title[1:-1].replace("\\`", "`")
    return usual_key(title)


def tie(entries: Iterable[Entry], command: str) -> Entry | None:
    """The tool call of ENTRIES that ran COMMAND: the latest of kind
    `execute` whose title is the command, or begins it, or is begun by it."""
    wanted = usual_key(command)
    if not wanted:
        return None
    found: Entry | None = None
    for entry in entries:
        if entry.kind != "tool" or entry.tool_kind != "execute":
            continue
        title = plain_title(entry.title)
        if not title:
            continue
        begun = wanted.startswith(title) or title.startswith(wanted)
        if title == wanted or (len(title) >= 8 and begun):
            found = entry
    return found


def output_file(entry: Entry) -> Path | None:
    """Where Claude Code writes the output of the command of ENTRY, which
    it runs in the background: what its answer names (ACP 32.2)."""
    for item in entry.content:
        if isinstance(item, acp.Text):
            match = _WRITTEN.search(item.text)
            if match is not None:
                return Path(match[1].rstrip(".,"))
    return None


def tail(path: Path, size: int = TAIL) -> str:
    """The last SIZE bytes of PATH, as text, or "" if it cannot be read."""
    try:
        with path.open("rb") as file:
            file.seek(0, os.SEEK_END)
            file.seek(max(0, file.tell() - size))
            return file.read().decode("utf-8", "replace")
    except OSError:
        return ""


# -- the tasks -------------------------------------------------------------------------


@dataclass(eq=False)
class Task:
    """A background task.  ARGS are its shell's, which tell it from a later
    process that is given the same id.  SESSION is the session that started
    it and ENTRY the tool call that it is tied to, if any."""

    pid: int
    args: str
    command: str
    session: Any = None
    entry: Entry | None = None
    cpu: float = 0.0
    rss: int = 0
    ran: float = 0.0
    progress: float | None = None
    members: list[int] = field(default_factory=list[int])


@dataclass
class Sampler:
    """The tasks of every session, as the last sample found them."""

    tasks: dict[int, Task] = field(default_factory=dict[int, Task])
    # The sessions in their order at the last sample, and whether any lives.
    order: list[Any] = field(default_factory=list[Any])
    live: bool = False
    gpu: float | None = None
    unlisted: bool = sys.platform == "win32"
    # The CPU time of each process of a task at the last sample, and when
    # that was, as `time.monotonic` gives it.
    cputimes: dict[int, float] = field(default_factory=dict[int, float])
    at: float | None = None
    # The earlier runs, by `usual_key`, in seconds; None until read.
    runs: dict[str, list[float]] | None = None
    changed_runs: bool = False
    written: float = 0.0
    running: bool = False
    # The tool calls, with their sessions, whose line below has changed in
    # the last sample (ACP 32.6): they are to be drawn again.
    touched: list[tuple[Any, Entry]] = field(default_factory=list[tuple[Any, Entry]])

    # -- what a sample does --------------------------------------------------------

    def take(self, table: Mapping[int, Process], sessions: Sequence[Any], now: float) -> list[Task]:
        """Bring the tasks up to date from TABLE, with SESSIONS, each with
        `pid`, `alive` and `transcript`.  NOW is `time.monotonic()`.  Gives
        the tasks that have ended."""
        kids = children(table)
        ended: list[Task] = []
        self.order = list(sessions)
        self.live = any(session.alive for session in sessions)
        for session in sessions:
            root = session.pid
            if root is None or not session.alive:
                continue
            for pid in tasks_under(table, kids, root):
                known = self.tasks.get(pid)
                if known is not None and known.args == table[pid].args:
                    continue
                if known is not None:  # it ended, and its id was given again
                    ended.append(known)
                command = shell_command(table[pid].args) or table[pid].args
                self.tasks[pid] = Task(pid, table[pid].args, command, session)
        between = now - self.at if self.at is not None else 0.0
        cputimes: dict[int, float] = {}
        for pid, task in list(self.tasks.items()):
            shell = table.get(pid)
            if shell is None or shell.args != task.args:
                ended.append(self.tasks.pop(pid))
                continue
            task.members = [p for p in subtree(kids, pid) if p in table]
            cpu = 0.0
            for member in task.members:
                process = table[member]
                before = self.cputimes.get(member)
                if before is not None and between > 0:
                    cpu += max(0.0, process.cputime - before) / between * 100
                else:
                    cpu += process.cpu
                cputimes[member] = process.cputime
            task.cpu, task.ran = cpu, shell.elapsed
            task.rss = sum(table[member].rss for member in task.members)
            if task.entry is None and task.session is not None:
                task.entry = tie(task.session.transcript.tools(), task.command)
            task.progress = self._progress(task)
        self.cputimes, self.at = cputimes, now
        for task in ended:
            self.ran(task)
        self._say_below(ended)
        return ended

    def _say_below(self, ended: list[Task]) -> None:
        """Set what is said below the tool call of each task (ACP 32.6), and
        list in `touched` the tool calls whose line has changed."""
        self.touched = []
        for task in ended:
            if task.entry is not None and task.entry.running is not None:
                task.entry.running = None
                self.touched.append((task.session, task.entry))
        for task in self.tasks.values():
            entry = task.entry
            if entry is None:
                continue
            said = (
                (first_line(task.command), self.detail(task)[1]) if task.ran >= AT_LEAST else None
            )
            if said != entry.running:
                entry.running = said
                self.touched.append((task.session, entry))

    def _progress(self, task: Task) -> float | None:
        entry = task.entry
        if entry is None:
            return None
        path = output_file(entry)
        text = tail(path) if path is not None else entry.terminal[-TAIL:]
        return progress_of(text) if text else None

    def shown(self) -> list[Task]:
        """The tasks that are listed: those that have run a second."""
        return [task for task in self.tasks.values() if task.ran >= AT_LEAST]

    # -- the earlier runs ----------------------------------------------------------

    def ran(self, task: Task) -> None:
        """TASK has ended: its length is kept with its command's earlier runs."""
        if task.ran < AT_LEAST:
            return
        runs = self.load()
        key = usual_key(task.command)
        kept = runs.pop(key, [])
        kept.append(round(task.ran, 1))
        runs[key] = kept[-RUNS:]  # the latest command is the last
        while len(runs) > COMMANDS:
            del runs[next(iter(runs))]
        self.changed_runs = True

    def usual(self, task: Task) -> float | None:
        return usual(self.load().get(usual_key(task.command), []))

    def load(self) -> dict[str, list[float]]:
        if self.runs is None:
            self.runs = read_runs(runs_path())
        return self.runs

    def save(self, now: float) -> None:
        """Write the earlier runs, if they changed, at most every WRITE_EVERY."""
        if not self.changed_runs or self.runs is None or now - self.written < WRITE_EVERY:
            return
        self.changed_runs, self.written = False, now
        write_runs(runs_path(), self.runs)

    # -- the words -----------------------------------------------------------------

    def detail(self, task: Task) -> tuple[float | None, str]:
        """TASK's bar, and its line of figures."""
        bar, end = outlook(task.ran, task.progress, self.usual(task))
        words = [f"CPU {round(task.cpu)}%", memory(task.rss), elapsed(task.ran)]
        if end:
            words.append(end)
        return bar, " · ".join(words)

    def describe(self, workspace: Any) -> dict[str, Any] | None:
        """What the panel of background tasks shows (ACP 32.4), for a frame
        whose current project is WORKSPACE.  None while no session is alive
        and no task is followed."""
        shown = self.shown()
        if not self.live and not shown:
            return None
        groups: list[dict[str, Any]] = []
        for session in self.order:
            rows = [self.row(task) for task in shown if task.session is session and session.alive]
            if rows:
                title = session.label
                if session.workspace is not workspace:
                    title = f"{title} · {session.workspace.name}"
                groups.append({"title": title, "rows": rows})
        ended = [
            self.row(task)
            for task in shown
            if task.session not in self.order or not task.session.alive
        ]
        if ended:
            groups.append({"title": ENDED, "rows": ended})
        empty = UNLISTED if self.unlisted else (EMPTY if not shown else None)
        return {
            "heading": HEADING,
            "count": str(len(shown)) if shown else "",
            "gpu": f"GPU {round(self.gpu)}%" if self.gpu is not None and shown else None,
            "gpu_title": GPU_TITLE,
            "groups": groups,
            "empty": empty,
        }

    def row(self, task: Task) -> dict[str, Any]:
        bar, detail = self.detail(task)
        name = first_line(task.command)
        session: Any = task.session
        alive = session is not None and bool(session.alive)
        return {
            "id": task.pid,
            "name": name,
            "title": task.command,
            "detail": detail,
            "bar": bar,
            "stop": f"Stop {name}",
            "session": getattr(session, "label", None) if alive else None,
            "tool": task.entry.ident if alive and task.entry is not None else None,
        }

    def line(self, task: Task) -> str:
        """TASK in one line, for the list of `agent.background_tasks`."""
        return f"{first_line(task.command)} — {self.detail(task)[1]}"

    # -- sampling and stopping -----------------------------------------------------

    async def sample(self, editor: Any, sessions: Sequence[Any]) -> bool:
        """Read the table of processes, and the GPU while there is a task.
        Gives whether what the panel shows has changed."""
        if self.unlisted:
            before = self.live
            self.order, self.live = list(sessions), any(s.alive for s in sessions)
            return before != self.live
        workspace = None
        before = self.describe(workspace)
        try:
            done = await editor.run(PS, timeout=10)
        except Exception:  # no `ps`: it is as on Windows
            self.unlisted = True
            return True
        self.take(processes(done.stdout), sessions, time.monotonic())
        self.gpu = await read_gpu(editor) if self.shown() else None
        self.save(time.monotonic())
        return self.describe(workspace) != before

    def stop(self, pid: int, later: Callable[[float, Callable[[], None]], Any]) -> Task | None:
        """Stop the task whose shell is PID: SIGTERM to each of its
        processes, from the bottom up, and SIGKILL GRACE seconds later to
        those that live then (ACP 32.5).  LATER(seconds, fn) calls FN later.
        Gives the task, or None if PID is not a task's."""
        task = self.tasks.get(pid)
        if task is None or sys.platform == "win32":
            return None
        members = list(reversed(task.members or [pid]))
        signals(members, signal.SIGTERM)
        later(GRACE, lambda: signals(members, signal.SIGKILL))
        return task


def signals(pids: Iterable[int], which: int) -> None:
    """Send WHICH to each of PIDS that still lives."""
    for pid in pids:
        try:
            os.kill(pid, which)
        except ProcessLookupError, PermissionError:
            pass


def first_line(text: str) -> str:
    return text.strip().split("\n", 1)[0]


async def read_gpu(editor: Any) -> float | None:
    """The whole machine's use of the GPU, or None where it cannot be read
    (ACP BT5)."""
    try:
        if sys.platform == "darwin":
            return gpu_of((await editor.run(IOREG, timeout=5)).stdout)
        if sys.platform.startswith("linux"):
            import shutil

            if shutil.which(NVIDIA[0]):
                return gpu_of((await editor.run(NVIDIA, timeout=5)).stdout)
            return await asyncio.to_thread(_drm)
    except Exception:
        return None
    return None


def _drm() -> float | None:
    found: list[float] = []
    for path in Path("/sys/class/drm").glob("card*/device/gpu_busy_percent"):
        try:
            found.append(float(path.read_text().strip()))
        except OSError, ValueError:
            continue
    return max(found) if found else None


# -- the file of earlier runs ----------------------------------------------------------


def runs_path() -> Path:
    from rig import paths

    return paths.cache_dir() / RUNS_FILE


def read_runs(path: Path) -> dict[str, list[float]]:
    """The earlier runs in PATH, or none if it cannot be read."""
    try:
        raw: Any = json.loads(path.read_text(encoding="utf-8"))
    except OSError, ValueError:
        return {}
    if not isinstance(raw, dict):
        return {}
    found: dict[str, list[float]] = {}
    for key, runs in cast("dict[Any, Any]", raw).items():
        if isinstance(key, str) and isinstance(runs, list):
            kept = cast("list[Any]", runs)
            found[key] = [float(r) for r in kept if isinstance(r, (int, float))][-RUNS:]
    return found


def write_runs(path: Path, runs: Mapping[str, list[float]]) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        scratch = path.with_suffix(".tmp")
        scratch.write_text(json.dumps(runs), encoding="utf-8")
        scratch.replace(path)
    except OSError:
        pass

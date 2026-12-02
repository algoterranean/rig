"""Running the cells of a notebook (doc/NOTEBOOKS.md section 8).

`Kernel` is the engine's end of the helper (`rig/notebook/helper.py`): a
child process that starts a Jupyter kernel and passes its messages on as
lines of JSON.  `Runner` is the runs of one notebook: the cells that wait,
the one that runs, and the outputs as they arrive.  No code of a notebook
runs in the engine's process (N17).
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import signal
import sys
import tempfile
from collections import deque
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

from rig import paths
from rig.errors import RigError
from rig.notebook import format as format_module
from rig.notebook import kernelspec
from rig.notebook import outputs as outputs_module
from rig.notebook.kernelspec import Spec
from rig.options import Option

if TYPE_CHECKING:
    from rig.notebook.notebook import Notebook, Record
    from rig.proc import Process
    from rig.window import Frame

# The program that is started for a kernel.  A test puts another here.
HELPER = Path(__file__).with_name("helper.py")
# The helper's exit status when its Python has no `jupyter_client`.
NO_CLIENT = 3
# How long a helper has to end after it was asked to, before it is killed.
SHUTDOWN_SECONDS = 10.0
# What is kept of what the helper and the kernel wrote that is not a message.
LOG_KEPT = 4000
# Where the kernel that was chosen for each notebook is kept, in the data directory.
CHOICES = "notebook-kernels.json"

Option(
    "notebook_output_limit",
    int,
    1_000_000,
    "Characters kept of one stream of output while a notebook's cell runs; the oldest "
    "are dropped.  0 keeps them all.",
    minimum=0,
    group="Notebooks",
)
Option(
    "notebook_python",
    str,
    "",
    "The Python that runs the program between the editor and a notebook's kernel.  It "
    "needs the package jupyter_client.  Empty for the Python of the kernel.",
    group="Notebooks",
)


class NoAnswer(RigError):
    """The kernel did not answer a question.  The message says why."""


class Kernel:
    """One helper and the kernel that it started."""

    def __init__(
        self,
        spec: Spec,
        directory: Path,
        pythons: list[str],
        on_event: Callable[[dict[str, Any]], None],
    ) -> None:
        self.spec = spec
        self.directory = directory
        self.pythons = pythons
        self.on_event = on_event
        self.state = "starting"  # "starting", "idle", "busy" or "dead"
        self.ready = False
        self.info: dict[str, Any] = {}  # the kernel's `language_info`
        self.pid: int | None = None  # the kernel's process, not the helper's
        self.log = ""
        self.process: Process | None = None
        self.closing = False
        self._try = 0
        self._rest = ""
        # The questions about a place in a cell that wait for an answer.
        self._asks: dict[str, asyncio.Future[dict[str, Any]]] = {}
        self._asked = 0

    @property
    def name(self) -> str:
        return self.spec.display_name

    def start(self) -> None:
        from rig import proc
        from rig.editor import ed

        self.state, self.ready, self._rest = "starting", False, ""
        # The status bar says what the kernel does (`Runner.status`), so the
        # task is given a name that the list of running tasks leaves out.
        self.process = proc.spawn(
            ed,
            [self.pythons[self._try], str(HELPER), json.dumps(self.spec.for_helper())],
            on_output=self._heard,
            on_exit=self._exited,
            cwd=self.directory,
            input=True,
            owner=__name__,
            name=f"kernel {self.spec.display_name}",
        )

    @property
    def running(self) -> bool:
        return self.process is not None and self.process.running

    def send(self, op: str, **fields: Any) -> None:
        if self.process is not None and self.process.running:
            self.process.write(json.dumps({"op": op, **fields}) + "\n")

    async def ask(self, op: str, code: str, pos: int, *, timeout: float) -> dict[str, Any]:
        """Ask the kernel about the place POS of CODE: OP is `complete` or
        `inspect`.  Returns the helper's answer.  Raises `NoAnswer` if the
        kernel does not answer in TIMEOUT seconds or stops first.  A kernel
        that runs a cell answers when the cell has ended, so it is not asked."""
        if not self.ready or not self.running:
            raise NoAnswer(f"The kernel {self.name} is not running")
        if self.state == "busy":
            raise self.busy()
        self._asked += 1
        ident = f"q{self._asked}"
        future: asyncio.Future[dict[str, Any]] = asyncio.get_running_loop().create_future()
        self._asks[ident] = future
        self.send(op, id=ident, code=code, pos=pos)
        try:
            async with asyncio.timeout(timeout):
                answer = await future
        except TimeoutError:
            raise NoAnswer(
                f"The kernel {self.name} did not answer in {timeout:g} seconds"
            ) from None
        finally:
            self._asks.pop(ident, None)
        if answer.get("status") != "ok":
            raise NoAnswer(f"The kernel {self.name} had no answer")
        return answer

    def busy(self) -> NoAnswer:
        """What a question is answered with while a cell runs."""
        return NoAnswer(f"The kernel {self.name} is busy: it answers when the cell has run")

    def _unasked(self) -> None:
        """No question will be answered now: the kernel or its helper stopped."""
        for future in self._asks.values():
            if not future.done():
                future.set_result({"status": "aborted"})
        self._asks.clear()

    def shutdown(self) -> None:
        """Ask the helper to end the kernel and itself, and kill it if it
        has not ended in time."""
        from rig.editor import ed

        process = self.process
        if self.closing or process is None or not process.running:
            return
        self.closing = True
        self.send("shutdown")
        process.close_input()
        ed.after(SHUTDOWN_SECONDS, process.kill)

    # -- what the helper says ---------------------------------------------------------------

    def _heard(self, text: str) -> None:
        from rig.editor import ed

        *lines, self._rest = (self._rest + text).split("\n")
        for line in lines:
            event: Any = None
            if line.startswith("{"):
                with contextlib.suppress(ValueError):
                    event = json.loads(line)
            if not isinstance(event, dict) or "ev" not in event:
                self._log(line + "\n")  # Python itself said something
                continue
            found = cast("dict[str, Any]", event)
            kind = found["ev"]
            if kind == "log":
                self._log(str(found.get("text", "")))
                continue
            if kind == "started":
                # Known before the kernel answers: the engine may stop first.
                pid = found.get("pid")
                self.pid = pid if isinstance(pid, int) else None
                continue
            if kind in ("completions", "inspection"):
                future = self._asks.get(str(found.get("id", "")))
                if future is not None and not future.done():
                    future.set_result(found)
                continue
            if kind == "ready":
                self.ready = True
                self.info = format_module.obj(found.get("info")) or {}
                pid = found.get("pid")
                self.pid = pid if isinstance(pid, int) else self.pid
            elif kind == "status":
                state = found.get("state")
                if state in ("starting", "idle", "busy", "dead"):
                    self.state = state
                    self.ready = self.ready and state in ("idle", "busy")
            ed.guard("handling a message of a kernel", self.on_event, found)
        ed.update_frames()

    def _log(self, text: str) -> None:
        self.log = (self.log + text)[-LOG_KEPT:]

    def _exited(self, process: Process) -> None:
        from rig.editor import ed

        if process is not self.process:
            return
        self._unasked()
        if process.returncode != 0:
            # The helper did not end the kernel itself: it was killed, or it
            # broke.  A kernel is in a session of its own, so it would go on.
            _end(self.pid)
        self.pid = None
        if self.closing:
            return
        if (process.returncode == NO_CLIENT or process.error is not None) and self._try + 1 < len(
            self.pythons
        ):
            self._try += 1
            self.start()  # the next Python may have what this one has not
            return
        self.state, self.ready = "dead", False
        if process.error is not None:
            reason = f"{self.pythons[self._try]} could not be run: {process.error}"
        elif process.returncode == NO_CLIENT:
            reason = (
                "no Python that has the package jupyter_client was found: install ipykernel "
                "where the kernel is, or set the option notebook_python"
            )
        else:
            last = self.log.strip().rsplit("\n", 1)[-1].strip()
            reason = f"the program that runs it ended with status {process.returncode}"
            reason += f" ({last})" if last else ""
        ed.guard("handling the end of a kernel", self.on_event, {"ev": "died", "reason": reason})
        ed.update_frames()


def _end(pid: int | None) -> None:
    """Stop the kernel whose process is PID, with what it started."""
    if pid is None or pid <= 1:
        return
    with contextlib.suppress(OSError):
        if sys.platform == "win32":
            os.kill(pid, signal.SIGTERM)
        else:
            os.killpg(pid, signal.SIGKILL)


def pythons(spec: Spec, option: str) -> list[str]:
    """The Pythons that the helper is tried with, in order (N15)."""
    from rig.ext.environment import Environment

    found = [option] if option else []
    if spec.python is not None:
        found.append(spec.python)
    with contextlib.suppress(Exception):
        extensions = Environment().python
        if extensions.exists():
            found.append(str(extensions))
    found.append(sys.executable)
    return list(dict.fromkeys(found))


# -- the kernel that was chosen for a file ------------------------------------------------------


def _choices() -> dict[str, Any]:
    try:
        found: Any = json.loads((paths.data_dir() / CHOICES).read_text(encoding="utf-8"))
    except OSError, ValueError:
        return {}
    return cast("dict[str, Any]", found) if isinstance(found, dict) else {}


def remembered(path: Path) -> Spec | None:
    """The kernel that was chosen for the notebook at PATH, if it is still there."""
    found = format_module.obj(_choices().get(str(path)))
    if found is None or not isinstance(found.get("directory"), str):
        return None
    prefix = found.get("prefix")
    return kernelspec.load(
        Path(found["directory"]), Path(prefix) if isinstance(prefix, str) else None
    )


def remember(path: Path, spec: Spec) -> None:
    found = _choices()
    found[str(path)] = {
        "directory": str(spec.directory),
        "prefix": str(spec.prefix) if spec.prefix is not None else None,
    }
    directory = paths.data_dir()
    with contextlib.suppress(OSError):
        directory.mkdir(parents=True, exist_ok=True)
        handle, name = tempfile.mkstemp(dir=directory, prefix=CHOICES)
        with os.fdopen(handle, "w", encoding="utf-8") as file:
            json.dump(found, file, indent=1, sort_keys=True)
        os.replace(name, directory / CHOICES)


# -- the runs of a notebook ------------------------------------------------------------------------


class _Run:
    def __init__(self, ident: str, record: Record, limit: int) -> None:
        self.id = ident
        self.record = record
        self.collector = outputs_module.Collector(limit)
        self.shown = False  # whether the cell has been given the collector's outputs


class Runner:
    """The runs of one notebook."""

    def __init__(self, notebook: Notebook) -> None:
        self.notebook = notebook
        self.kernel: Kernel | None = None
        self.waiting: deque[Record] = deque()
        self.current: _Run | None = None
        # A request of the kernel for a line of input that has no answer yet.
        self.asking: dict[str, Any] | None = None
        self._runs = 0
        # The displays that a later message may change, by the name each was given.
        self._displays: dict[str, list[tuple[Record, dict[str, Any]]]] = {}

    # -- the kernel -----------------------------------------------------------------------

    def start(self, spec: Spec) -> None:
        """Start the kernel of SPEC for this notebook, in place of any that it has."""
        from rig.editor import ed

        self.close()
        buffer = self.notebook.buffer
        option = str(buffer.options.get("notebook_python", "")) if buffer is not None else ""
        kernel = Kernel(spec, self.notebook.path.parent, pythons(spec, option), self._event)
        self.kernel = kernel
        kernel.start()
        ed.update_frames()

    def close(self) -> None:
        """Stop the kernel, and forget the cells that wait for it."""
        kernel, self.kernel = self.kernel, None
        self._abandon()
        if kernel is not None:
            kernel.on_event = _nothing
            kernel.shutdown()

    def status(self) -> str:
        """What the status bar says of the kernel, or "" with none."""
        kernel = self.kernel
        return f"{kernel.name}: {kernel.state}" if kernel is not None else ""

    def interrupt(self) -> None:
        self._forget_waiting()
        if self.kernel is not None:
            self.kernel.send("interrupt")

    def restart(self) -> None:
        kernel = self.kernel
        assert kernel is not None
        self._abandon()
        if kernel.running:
            kernel.state, kernel.ready = "starting", False
            kernel.send("restart")
        else:
            kernel.closing = False
            kernel.start()  # the helper is gone too: start it again

    async def ask(self, op: str, code: str, pos: int, *, timeout: float) -> dict[str, Any]:
        """Ask the kernel about the place POS of CODE, as `Kernel.ask` does.
        A cell that was sent to run makes the kernel busy at once: the
        kernel says so a moment later, and a question in between would wait
        for the cell."""
        kernel = self.kernel
        if kernel is None:
            raise NoAnswer("This notebook has no kernel: a run starts one")
        if self.current is not None:
            raise kernel.busy()
        return await kernel.ask(op, code, pos, timeout=timeout)

    def answer(self, value: str) -> None:
        self.asking = None
        if self.kernel is not None:
            self.kernel.send("input", value=value)

    # -- runs ------------------------------------------------------------------------------

    def run(self, records: list[Record]) -> None:
        """Run the cells of RECORDS, in order, after those that wait already."""
        for record in records:
            if record.busy:
                continue  # it waits or runs already
            record.busy = True
            self.waiting.append(record)
        self.notebook.redraw()
        self._next()

    def _next(self) -> None:
        kernel = self.kernel
        while self.current is None and kernel is not None and kernel.ready and self.waiting:
            record = self.waiting.popleft()
            code = self._code(record)
            if code is None or not code.strip():
                # The cell is gone from the text, or has nothing to run.
                record.busy = False
                if code is not None:
                    self._set(record, [], None)
                continue
            buffer = self.notebook.buffer
            limit = int(buffer.options.get("notebook_output_limit", 0)) if buffer is not None else 0
            self._runs += 1
            self.current = _Run(str(self._runs), record, limit)
            self._forget_displays(record)
            kernel.send("execute", id=self.current.id, code=code)
        self.notebook.redraw()

    def _code(self, record: Record) -> str | None:
        """The source of the cell of RECORD as the text has it now."""
        notebook = self.notebook
        for index, cell in enumerate(notebook.cells()):
            if notebook.record(index) is record:
                return cell.source if cell.kind == "code" else None
        return None

    def _set(self, record: Record, outputs: list[dict[str, Any]], count: int | None) -> None:
        record.give(outputs, count)
        self.notebook.changed(record)

    def cleared(self, record: Record) -> None:
        """The outputs of RECORD were removed by the user.  A run of it that
        goes on shows what the kernel sends from now on, and nothing older."""
        self._forget_displays(record)
        run = self.current
        if run is not None and run.record is record:
            run.collector.clear()
            record.give(run.collector.outputs, None)
            run.shown = True

    def adopted(self, replaced: dict[Record, Record]) -> None:
        """The file was read again, and each record that is a key of REPLACED
        gave way to its value.  A run goes on in the new record of its cell,
        and so does a cell that waits."""
        for old, new in replaced.items():
            new.busy = old.busy
        self.waiting = deque(replaced.get(record, record) for record in self.waiting)
        for name, entries in self._displays.items():
            self._displays[name] = [
                (replaced.get(record, record), output) for record, output in entries
            ]
        run = self.current
        if run is not None and run.record in replaced:
            run.record = replaced[run.record]
            if run.shown:
                # What the run has shown so far is shown still, not what the
                # file has: the next message would put it there anyway.
                run.record.give(run.collector.outputs, run.record.count)

    def _forget_waiting(self) -> None:
        for record in self.waiting:
            record.busy = False
        self.waiting.clear()
        self.notebook.redraw()

    def _abandon(self) -> None:
        """Nothing runs and nothing waits any more: the kernel will not answer."""
        run, self.current = self.current, None
        if run is not None:
            self._finish(run, None)
        self.asking = None
        self._forget_waiting()
        # The names of the displays were the old kernel's.  One that is
        # started again may use a name again, for another display.
        self._displays.clear()

    def _finish(self, run: _Run, count: int | None) -> None:
        record = run.record
        record.busy = False
        run.collector.finish()
        self._set(record, run.collector.outputs, count)
        self.notebook.sweep()

    def _forget_displays(self, record: Record) -> None:
        for name in list(self._displays):
            kept = [entry for entry in self._displays[name] if entry[0] is not record]
            if kept:
                self._displays[name] = kept
            else:
                del self._displays[name]

    # -- what the kernel says -----------------------------------------------------------

    def _event(self, event: dict[str, Any]) -> None:
        from rig.editor import ed

        kind = event["ev"]
        if kind == "ready":
            self._ready()
            self._next()
        elif kind == "output":
            self._output(event)
        elif kind == "done":
            run = self.current
            if run is None or run.id != event.get("id"):
                return
            self.current = None
            count = event.get("count")
            self._finish(run, count if isinstance(count, int) else None)
            self.asking = None
            if event.get("status") != "ok":
                self._forget_waiting()  # as Jupyter does: an error stops the cells that wait
            self._next()
        elif kind == "input_request":
            self.asking = {
                "prompt": str(event.get("prompt", "")),
                "password": bool(event.get("password")),
            }
            frame = self._frame()
            if frame is not None:
                ed.start_task(_ask(frame, self.notebook.path), name="kernel input")
        elif kind == "died":
            self._abandon()
            ed.message(f"The kernel {self._name()} stopped: {event.get('reason', '')}", "error")

    def _name(self) -> str:
        return self.kernel.name if self.kernel is not None else ""

    def _ready(self) -> None:
        """The kernel answered: the notebook is in the language that it says."""
        kernel = self.kernel
        assert kernel is not None
        if kernel.info:
            self.notebook.set_language_info(kernel.info)

    def _output(self, event: dict[str, Any]) -> None:
        kind = str(event.get("type", ""))
        content = format_module.obj(event.get("content")) or {}
        if kind == "update_display_data":
            name = outputs_module.display_id(content)
            for record, output in self._displays.get(name, []):
                outputs_module.update(output, content)
                outputs_module.in_file(output)
                self.notebook.changed(record)
            return
        run = self.current
        if run is None or run.id != event.get("id"):
            return  # of a run that has ended: its cell may have been run again since
        made = run.collector.add(kind, content)
        if made is not None and kind == "display_data":
            name = outputs_module.display_id(content)
            if name:
                self._displays.setdefault(name, []).append((run.record, made))
        if not run.shown:
            # The outputs of the last run stay until this one has something
            # to show in their place.
            run.shown = True
            run.record.give(run.collector.outputs, run.record.count)
        self.notebook.changed(run.record)

    def _frame(self) -> Frame | None:
        """A frame to ask in: one that shows the notebook, if one does."""
        from rig.editor import ed

        buffer = self.notebook.buffer
        frames = list(ed.frames.values())
        for frame in frames:
            if frame.attached and frame.focus.buffer is buffer:
                return frame
        for frame in frames:
            if frame.attached and any(view.buffer is buffer for view in frame.views.values()):
                return frame
        return next((frame for frame in frames if frame.attached), None)


def _nothing(event: dict[str, Any]) -> None:
    pass


async def _ask(frame: Frame, path: Path) -> None:
    """Open the prompt for the request of the notebook at PATH.  The command
    is told which notebook asks: another may be waiting for an answer too."""
    from rig.editor import ed

    await ed.dispatcher.call(frame, "notebook.answer_input", [str(path)])

"""Standard commands: files, buffers, running commands by name, frames."""

from __future__ import annotations

import string
from pathlib import Path
from typing import Annotated, Any, cast

from rig import paths
from rig.backup import Copy
from rig.commands import Ask, RawPrefix, command
from rig.completion import Candidate, FunctionCompleter, all_buffers_completer, buffers_completer
from rig.editor import ed
from rig.errors import RigError
from rig.options import Option
from rig.text.buffer import Buffer, about_to_save

Option(
    "confirm_exit",
    bool,
    True,
    "Ask before quitting when files have changes that are not saved. "
    "Off, the editor quits at once and the changes are kept for `recover`.",
    group="Files and session",
)


# What answers a question of `choice` at once.
_ONE_KEY = frozenset(string.ascii_lowercase + string.digits)


async def choice(question: str, answers: dict[str, str]) -> str:
    """Ask QUESTION in the prompt area.  ANSWERS has a letter for each answer
    and the word that it stands for; either may be typed.  Returns the word,
    or "" for anything else, which every caller takes as "do nothing".  One
    letter or digit answers as soon as it is typed, with no Return: one with
    no answer, such as the `n` of "(y yes, n no)", is the "" of doing nothing."""
    typed = (await ed.minibuffer.read(question, keys=_ONE_KEY)).strip().lower()
    if typed in answers:
        return answers[typed]
    return typed if typed in answers.values() else ""


@command(name="files.find")
def find_file(path: Annotated[Path, Ask.file("Find file: ")]) -> None:
    """Visit PATH in a buffer."""
    if Path(path).expanduser().is_dir():
        raise RigError(f"{path} is a directory")
    ed.show(ed.buffers.visit(path), focus=True)


def _saved_for_the_user() -> None:
    """A command has saved a buffer because the user asked.  The user has
    finished something, so the sessions with agents whose notices were held
    are told of now (doc/SUPERVISION.md 7).  The hook `after_save` cannot
    say this: it also runs for a save that nobody asked for, and for one
    that an agent's tool makes."""
    from rig.std import agent_budget

    agent_budget.boundary()


@command(name="files.save")
async def save_file() -> None:
    """Write the buffer to its file, asking for one if it has none."""
    buffer = ed.buffer
    if buffer.file is None:
        text = await ed.minibuffer.read("Write file: ", history="files")
        buffer.file = Path(text).expanduser().resolve()
    elif buffer.changed_on_disk():
        # Another program wrote the file since the buffer read it (ENGINE 11.2).
        answer = await choice(
            f"{buffer.file.name} changed on disk since it was read. "
            "(o overwrite, c compare, q cancel) ",
            {"o": "overwrite", "c": "compare"},
        )
        if answer == "compare":
            await ed.call("diff.with_file")
            ed.message(f"Not saved: {buffer.file.name} on disk is at the left")
            return
        if answer != "overwrite":
            ed.message("Not saved")
            return
    # What changes the text before it is written, such as a formatter.
    await about_to_save.arun(buffer, buffer=buffer)
    buffer.save()
    ed.message(f"Wrote {buffer.file}")
    _saved_for_the_user()


@command(name="files.save_as")
def save_file_as(path: Annotated[Path, Ask.file("Write file: ")]) -> None:
    """Write the buffer to PATH, which becomes its file."""
    ed.buffer.save(Path(path).expanduser().resolve())
    ed.message(f"Wrote {ed.buffer.file}")
    _saved_for_the_user()


@command(name="files.revert")
async def revert_file() -> None:
    """Read the buffer's file again, as it is on disk now.  What was not
    saved goes, and undoing brings it back.  A file that changes on disk is
    read again unasked when its buffer has nothing unsaved (`auto_revert`)."""
    buffer = ed.buffer
    if buffer.file is None:
        raise RigError(f"{buffer.name} has no file")
    if buffer.media is not None:
        raise RigError(f"{buffer.name} is shown, not edited: it is always as the file is")
    if not buffer.file.exists():
        raise RigError(f"{buffer.file} is not on disk")
    disk = ed.disk
    if disk is None or not await disk.revert(buffer):
        raise RigError(f"{buffer.file} could not be read")
    ed.message(f"Read {buffer.file} again")


@command(name="files.restore_backup")
async def restore_backup() -> None:
    """Show a backup of the buffer's file beside the buffer: the copy at the
    left, the buffer at the right.  Asked for is which copy, the newest
    first.  Nothing is changed until text is taken from the copy and saved.
    Backups are made when the `backup` option is on."""
    from rig.std import diff

    buffer = ed.buffer
    backups = ed.backups
    if buffer.file is None:
        raise RigError("The buffer has no file")
    copies: list[Copy] = backups.store.copies(buffer.file) if backups is not None else []
    if not copies:
        raise RigError(f"There are no backups of {buffer.file.name}")
    offered = [Candidate(copy.label, f"{copy.size:,} bytes", copy) for copy in copies]
    # Two copies made within a second read the same: the newer is the one meant.
    by_label = {candidate.text: candidate.value for candidate in reversed(offered)}

    def offer(text: str) -> list[Candidate]:
        return [c for c in offered if text in c.text] if text else offered

    name = buffer.file.name
    typed = await ed.minibuffer.read(
        f"Backup of {name} from: ", completer=FunctionCompleter(offer), submit_selects=True
    )
    copy = by_label.get(typed.strip())
    if copy is None:
        raise RigError(f"There is no backup of {name} from {typed.strip() or 'then'}")
    try:
        # Text may be taken from the copy into the buffer: a buffer with a
        # format keeps what the copy has that is not text (a cell's outputs).
        text = buffer.text_of(copy.path.read_bytes(), learn=True)
    except (OSError, ValueError) as exc:
        raise RigError(f"The backup could not be read: {exc}") from None
    old = diff.temporary(f"*{name} (backup of {copy.label})*", text, name)
    diff.open_diff(old, buffer, title=f"{name}: backup of {copy.label} ↔ buffer", made=[old])


@command(name="buffers.switch")
async def switch_buffer(name: str = "", everywhere: Annotated[Any, RawPrefix] = None) -> None:
    """Show the buffer called NAME in the current window, creating one of
    that name if need be.  Asked for, the choice is among this project's
    buffers; with a prefix argument, among all of them, and one that is in
    another project is shown there."""
    if not name:
        completer = all_buffers_completer if everywhere is not None else buffers_completer
        prompt = "Switch to buffer: " if everywhere is None else "Switch to buffer (any project): "
        name = await ed.minibuffer.read(
            prompt, completer=completer, history="buffers", submit_selects=True
        )
    buffer = ed.buffers.get(name)
    if buffer is None:
        buffer = ed.buffers.new(name)
    ed.show(buffer, focus=True)


@command(name="buffers.kill")
def kill_buffer() -> None:
    """Kill the buffer that has the keyboard.  Its tab goes from every window;
    a window showing it shows the tab beside it, or another buffer; a panel
    tab showing it is closed."""
    kill(ed.buffer)


def kill(buffer: Any) -> None:
    """Kill BUFFER, seeing to every window and panel tab that shows it."""
    scratch = ed.buffers.get("*scratch*")
    if buffer is scratch and len(ed.buffers) == 1:
        raise RigError("This is the only buffer")
    for frame in list(ed.frames.values()):
        # What a window shows instead is another buffer of the same project.
        others = [b for b in ed.workspaces.showable(frame.workspace) if b is not buffer]
        replacement = others[-1] if others else scratch
        if replacement is None or replacement is buffer:
            replacement = ed.buffers.new("*scratch*")
        for view in list(frame.views.values()):
            panel: Any = getattr(view, "panel", None)
            if panel is None:
                view.forget(buffer, replacement)  # a window loses the tab too
            elif view.buffer is buffer:
                panel.close(view)
    ed.buffers.kill(buffer)  # windows of layouts that are not on screen are seen to there


@command
async def execute_command(name: Annotated[str, Ask.command("M-x ")]) -> None:
    """Run a command by name."""
    await ed.call(name)


@command
def new_frame() -> None:
    """Ask the frontend to open another window."""
    frame = ed.frame
    if frame is None or frame.conn is None:
        raise RigError("No frontend is attached")
    frame.conn.notify("ui.open_frame", {})


@command
def drop() -> None:
    """Visit the files that were dropped on the window."""
    event: Any = ed.frame.last_event if ed.frame is not None else None
    paths: list[Any] = []
    if isinstance(event, dict):
        paths = cast(dict[str, Any], event).get("paths", [])
    for path in paths:
        ed.show(ed.buffers.visit(str(path)), focus=True)


@command(name="init.open")
def open_init_file() -> None:
    """Visit the init file, which is loaded each time the editor starts.
    Evaluating its buffer applies it now."""
    ed.show(ed.buffers.visit(paths.init_file()), focus=True)


@command(name="project.reload_settings")
def reload_project_settings() -> None:
    """Read every project's `.rig/settings.toml` again, including one
    made since its files were opened."""
    projects = ed.projects.reload()
    count = len(projects)
    ed.message(f"Read {count} project settings file{'' if count == 1 else 's'}")


@command(name="settings.open")
def open_settings(name: str = "") -> None:
    """Show the settings: every option, to browse, search and set, for
    everything or for this project (doc/SETTINGS.md).  A frontend that
    draws no such view visits the application's settings file instead.
    With NAME, the setting of that name is shown, as the search of
    everything shows one (doc/SEARCH.md 7)."""
    frame = ed.frame
    if name:
        from rig.std import apropos

        apropos.open_setting(name)
        return
    if not frame.draws_workbench:
        open_settings_file()
        return
    if not frame.settings_open:
        frame.settings_find = None  # opened to browse: nothing is searched for
    frame.settings_open = True
    ed.update_frames()


@command(name="settings.close")
def close_settings() -> None:
    """Put the settings view away."""
    ed.frame.settings_open = False
    ed.frame.settings_find = None
    ed.update_frames()


@command(name="settings.open_file")
def open_settings_file(scope: str = "user") -> None:
    """Visit a settings file: the application's, `~/.rig/settings.toml`,
    or with the argument `project` this project's.  The application's is
    made, with a note of what goes in it, if it is not there.  Saving either
    applies it."""
    from rig import meta, settings

    if scope == settings.PROJECT:
        file = settings.project_file(ed.frame)
        if file is None:
            raise RigError("This project has no settings of its own")
    else:
        file = meta.settings_file()
        if not file.exists():
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_text(meta.TEMPLATE)
    ed.frame.settings_open = False  # the file is shown where the view was
    ed.show(ed.buffers.visit(file), focus=True)


def unsaved_files() -> list[Buffer]:
    """The buffers that visit a file and have changes that are not saved:
    what is asked about before the engine stops (ENGINE 11.1)."""
    return [b for b in ed.buffers if b.file is not None and b.media is None and b.modified]


def _named(buffers: list[Buffer]) -> str:
    names = ", ".join(buffer.name for buffer in buffers[:3])
    return names if len(buffers) <= 3 else f"{names} and {len(buffers) - 3} more"


@command(name="engine.show_token")
def show_token() -> None:
    """Show the token that a connection to the engine's socket must present
    first, and the socket's path: what `rig --tui --attach PATH` and a script
    of yours are given (ENGINE 4.1).  They are shown in the echo area and
    are not put in `*messages*`.  A program that has the token can evaluate
    code in the editor, so give it to none that should not."""
    frame = ed.frame
    if ed.listen_token is None or ed.listen_path is None or frame is None:
        raise RigError("The engine is not listening on a socket")
    frame.show_message(f"Token {ed.listen_token} for the socket {ed.listen_path}")


@command(name="engine.exit")
async def exit_engine() -> None:
    """Stop the engine.  If files have changes that are not saved, they are
    named and asked about first: save all of them, quit and leave the changes
    to `recover`, or do not quit.  The `confirm_exit` option, when off, quits
    without the question."""
    unsaved = unsaved_files() if ed.options.confirm_exit and ed.frame is not None else []
    if not unsaved:
        ed.stop()
        return
    journal = ed.journal
    lost = [buffer for buffer in unsaved if journal is None or not journal.wanted(buffer)]
    what = "1 file has" if len(unsaved) == 1 else f"{len(unsaved)} files have"
    leave = "quit and keep the changes for recover"
    if lost:
        # The journal is off, or one of them is too long for it.
        leave = f"quit and LOSE the changes to {_named(lost)}"
    answer = await choice(
        f"{what} changes that are not saved: {_named(unsaved)}. (s save all, q {leave}, c cancel) ",
        {"s": "save", "q": "quit"},
    )
    if answer not in ("quit", "save"):
        ed.message("Not quitting")
        return
    # The question gave up the command lane while it waited, so another
    # window may have changed a file that it did not name.
    now = unsaved_files()
    if answer == "quit":
        late = [buffer for buffer in now if buffer not in unsaved]
        if late:
            ed.message(
                f"Not quitting: {_named(late)} changed while the question was open",
                kind="warning",
            )
            return
        ed.stop()
        return
    kept: list[str] = []
    for buffer in now:
        if buffer.changed_on_disk():
            kept.append(f"{buffer.name} changed on disk")  # which `files.save` asks about
            continue
        try:
            buffer.save()
        except OSError as exc:
            kept.append(f"{buffer.name} could not be written ({exc.strerror or exc})")
    if kept:
        ed.message(f"Not quitting: {'; '.join(kept)}", kind="warning")
        return
    ed.stop()

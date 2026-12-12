"""Standard commands: grammars the editor builds for itself (doc/GRAMMARS.md)."""

from __future__ import annotations

import sys

from rig.commands import command
from rig.editor import current, ed
from rig.errors import RigError
from rig.syntax import grammars
from rig.syntax import tree as tree_module


def _pin(name: str) -> grammars.Pin:
    known = grammars.pins()
    pin = known.get(name.strip().replace("-", "_"))
    if pin is None:
        raise RigError(f"No grammar called {name} is pinned. There are: {', '.join(sorted(known))}")
    return pin


def _look_again(name: str) -> None:
    """The grammar NAME was built or taken away: buffers with a parse tree
    decide again.  All of them, since a language may be inside another (a
    fence in Markdown) and not only the language of the buffer."""
    tree_module.forget(name)
    for buffer in ed.buffers:
        if getattr(buffer.mode, "grammar", None):
            buffer.syntax.reconsider_tree()
    ed.update_frames()


@command(name="grammars.install")
async def install_grammar(name: str = "") -> None:
    """Fetch a grammar's sources and build it, after asking.  They come from
    the grammar's own repository at a pinned release, are checked against a
    pinned checksum, and are compiled with this machine's C compiler."""
    if not name:
        name = await ed.minibuffer.read("Build the grammar for: ", history="grammars")
    pin = _pin(name)
    if grammars.compiler() is None:
        raise RigError("A C compiler is needed to build a grammar, and none was found")
    answer = await ed.minibuffer.read(
        f"Fetch {pin.url} and compile it on this machine? (y or n) ", keys="yn"
    )
    if answer.strip().lower() not in ("y", "yes"):
        ed.message("Nothing was fetched")
        return
    ed.message(f"Building the grammar for {pin.name}…")
    try:
        await current().in_thread(grammars.install_pin, pin)
    except grammars.GrammarError as exc:
        raise RigError(str(exc)) from None
    _look_again(pin.name)
    ed.message(f"Built the grammar for {pin.name} ({pin.version})")


@command(name="grammars.remove")
async def remove_grammar(name: str = "") -> None:
    """Take away a grammar that was built.  Its language is highlighted from
    its table again."""
    if not name:
        name = await ed.minibuffer.read("Remove the grammar for: ", history="grammars")
    pin = _pin(name)
    if not grammars.remove(pin.name):
        raise RigError(f"The grammar for {pin.name} was not built")
    _look_again(pin.name)
    ed.message(f"Removed the grammar for {pin.name}")


@command(name="grammars.list")
def list_grammars() -> None:
    """Say which grammars can be built, and which have been."""
    have = grammars.installed()
    names = [f"{name}{' (built)' if name in have else ''}" for name in sorted(grammars.pins())]
    ed.message("Grammars: " + ", ".join(names))


@command(name="syntax.toggle_tree_sitter")
async def toggle_tree_sitter() -> None:
    """Highlight this buffer from a tree-sitter parse tree, or from its
    mode's syntax table: whichever it is not highlighted from now.  The
    choice is this buffer's (its value of the option `tree_sitter`); other
    buffers go on following the option's value elsewhere.  Where loading
    the parser would turn the global interpreter lock back on, it asks first."""
    buffer = ed.buffer
    syntax = buffer.syntax
    grammar = getattr(buffer.mode, "grammar", None)
    if not grammar:
        mode = buffer.mode.display() if buffer.mode is not None else "This"
        raise RigError(f"{mode} mode has no tree-sitter grammar")
    if syntax.tree is not None:
        buffer.options.tree_sitter = "never"
        ed.message("Tree-sitter is off in this buffer: its mode's syntax table is used")
        return
    if buffer.options.tree_sitter == "never":
        # Take away what was said for this buffer, by this command or by
        # hand.  If it is "never" more widely too, say otherwise here.
        buffer.options.unset("tree_sitter")
        if buffer.options.tree_sitter == "never":
            buffer.options.tree_sitter = "auto"
    loaded = "tree_sitter" in sys.modules
    if tree_module.why_not(buffer.options.tree_sitter) is not None:
        # Only the lock stands in the way (ENGINE 5.9).  Its return is for
        # the whole editor and lasts until it is restarted, so it is asked.
        answer = await ed.minibuffer.read(
            "Loading tree-sitter turns the global interpreter lock back on "
            "until the editor is restarted. Load it? (y or n) ",
            keys="yn",
        )
        if answer.strip().lower() not in ("y", "yes"):
            ed.message("Tree-sitter was not loaded")
            return
        buffer.options.tree_sitter = "always"
    syntax.reconsider_tree()
    found = syntax.tree
    if not loaded and "tree_sitter" in sys.modules:
        # The parser is in now, and nothing is saved by doing without it:
        # buffers that were waiting on the lock look again.  That is so even
        # if this buffer's own grammar then failed to load.
        for other in ed.buffers:
            if other is not buffer and getattr(other.mode, "grammar", None):
                if other.syntax.tree is None:
                    other.syntax.reconsider_tree()
        ed.update_frames()
    if found is None:
        raise RigError(f"No parse tree for {grammar}: {tree_module.failure(grammar)}")
    ed.message("Tree-sitter is on in this buffer")

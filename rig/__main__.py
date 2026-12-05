"""Command line entry point: start an engine."""

from __future__ import annotations

import argparse
import os
import stat
import subprocess
import sys
import threading
import time
from pathlib import Path

import rig
from rig import paths
from rig.editor import Editor
from rig.rpc.transport import TOKEN_VARIABLE, listening_line, token_of


def _watch_parent(editor: Editor) -> None:
    """Stop the engine when the process that started it goes away."""
    parent = os.getppid()

    def watch() -> None:
        while True:
            time.sleep(1.0)
            if os.getppid() != parent:
                try:
                    editor.call_from_thread(editor.stop)
                except RuntimeError, AssertionError:
                    os._exit(0)
                return

    threading.Thread(target=watch, name="parent-watch", daemon=True).start()


def _tui(attach: str | None, file: str | None, safe: bool = False) -> int:
    """Run the terminal frontend, on its own engine unless told to attach to one."""
    from rig.frontends import tui

    if attach is not None:
        from rig.testing.client import Refused

        try:
            tui.run(attach, file, token=_token_from_the_person())
        except Refused as refused:
            print(f"rig: the engine refused the connection: {refused}", file=sys.stderr)
            return 1
        return 0
    path = paths.socket_path(f"tui-{os.getpid()}")
    engine = subprocess.Popen(
        [sys.executable, "-m", "rig", "--listen", str(path), "--exit-with-parent"]
        + (["--safe"] if safe else []),
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
    )
    try:
        assert engine.stdout is not None
        token = token_of(engine.stdout.readline())
        if token is None:
            print("rig: the engine did not start", file=sys.stderr)
            return 1
        tui.run(path, file, token=token)
    finally:
        engine.terminate()
        try:
            engine.wait(timeout=5)
        except subprocess.TimeoutExpired:
            engine.kill()
    return 0


def _token_from_the_person() -> str:
    """The token of an engine that this process did not start (ENGINE 4.1):
    from the variable, or typed at a question that does not show it."""
    token = os.environ.get(TOKEN_VARIABLE)
    if token:
        return token
    if not sys.stdin.isatty():
        raise SystemExit("the terminal frontend needs a terminal")
    import getpass

    return getpass.getpass("The engine's token (engine.show_token shows it): ").strip()


def _output_is_a_file() -> bool:
    try:
        return stat.S_ISREG(os.fstat(sys.stdout.fileno()).st_mode)
    except OSError, ValueError:
        return False


def main(argv: list[str] | None = None) -> int:
    arguments = sys.argv[1:] if argv is None else argv
    if arguments[:1] == ["ext"]:
        from rig.ext import cli

        return cli.main(arguments[1:])
    if arguments[:1] == ["grammars"]:
        from rig.syntax import grammars

        return grammars.main(arguments[1:])
    parser = argparse.ArgumentParser(
        prog="rig",
        description="The Rig engine.",
        epilog="`rig ext ...` manages extensions; see `rig ext --help`. "
        "`rig grammars list|install NAME...|install --all|remove NAME...` "
        "builds tree-sitter grammars.",
    )
    parser.add_argument("--version", action="store_true", help="print versions and exit")
    parser.add_argument("--listen", metavar="PATH", help="listen on a Unix socket at PATH")
    parser.add_argument("--stdio", action="store_true", help="serve one client on stdio")
    parser.add_argument(
        "--exit-with-parent",
        action="store_true",
        help="exit when the parent process does",
    )
    parser.add_argument(
        "--safe", action="store_true", help="start with no extensions and no init file"
    )
    parser.add_argument("--tui", action="store_true", help="run the terminal frontend")
    parser.add_argument(
        "--attach", metavar="PATH", help="with --tui: attach to the engine listening at PATH"
    )
    parser.add_argument("file", nargs="?", help="with --tui: a file to visit")
    args = parser.parse_args(argv)

    if args.version:
        gil = getattr(sys, "_is_gil_enabled", lambda: True)()
        from rig.rpc.api import PROTOCOL

        print(f"rig {rig.__version__}")
        print(f"protocol {PROTOCOL}")
        print(f"python {sys.version.split()[0]} (GIL {'enabled' if gil else 'disabled'})")
        return 0

    if args.tui:
        return _tui(args.attach, args.file, args.safe)

    listen: Path | None = None
    if args.listen:
        listen = Path(args.listen)
        paths.check_socket_path(listen)
    elif not args.stdio:
        listen = paths.socket_path()
    if listen is not None and not args.stdio and _output_is_a_file():
        # The line that says the socket is ready carries its token (ENGINE
        # 4.1), and the token is not to be in a file.
        print(
            "rig: standard output is a file, and the engine's token would be written to it. "
            "Start the engine with its output on a pipe or a terminal.",
            file=sys.stderr,
        )
        return 2
    # The token of another engine, which a person exported in a shell, is
    # not for the programs that this engine starts.
    os.environ.pop(TOKEN_VARIABLE, None)

    editor = Editor()
    editor.safe = args.safe
    if args.exit_with_parent:
        _watch_parent(editor)

    def ready() -> None:
        if listen is not None and not args.stdio:
            # A parent process waits for this line before connecting, and
            # takes the socket's token from it.
            assert editor.listen_token is not None
            print(listening_line(listen, editor.listen_token), flush=True)

    try:
        editor.serve_forever(listen=listen, stdio=args.stdio, ready=ready)
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

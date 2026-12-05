"""Byte transports: newline-delimited messages over a socket or stdio.

Each connection has a reader thread and a writer thread, so the engine's
event loop never blocks on I/O and an interrupt can be seen while the loop
is busy (ENGINE 3, 4.8).
"""

from __future__ import annotations

import contextlib
import hmac
import json
import os
import queue
import secrets
import socket
import sys
import threading
import time
from collections.abc import Callable
from pathlib import Path

QUEUE_LIMIT = 16 * 1024 * 1024  # bytes queued for a frontend before we give up on it

# The socket's token (ENGINE 4.1).  A connection's first line is TOKEN_WORD,
# a space and the token.  A client that is not started by the engine it
# connects to may be given the token in the variable TOKEN_VARIABLE.
TOKEN_WORD = "RIG-TOKEN"
TOKEN_VARIABLE = "RIG_TOKEN"
TOKEN_SECONDS = 5.0  # how long a connection has to present the token
TOKEN_LINE_LIMIT = 256  # bytes of a first line, with its newline
TOKEN_PENDING_LIMIT = 32  # connections that may be waiting to present it at one time
TOKEN_REFUSED = -32004  # the code of the error that a refused connection is sent


def new_token() -> str:
    """A token for a socket: 256 random bits, in letters that need no quoting."""
    return secrets.token_urlsafe(32)


def token_line(token: str) -> bytes:
    """The line that presents TOKEN, with its newline."""
    return f"{TOKEN_WORD} {token}\n".encode()


def refusal_line() -> bytes:
    """What a refused connection is sent before it is closed.  It says the
    same whatever the reason, and repeats nothing that the connection sent."""
    error = {
        "code": TOKEN_REFUSED,
        "message": "this socket needs the engine's token as the first line of a connection "
        "(ENGINE 4.1): the command engine.show_token shows it",
    }
    return json.dumps({"jsonrpc": "2.0", "id": None, "error": error}).encode() + b"\n"


def _first_line(sock: socket.socket, seconds: float) -> bytes | None:
    """The first line that SOCK sends, without its newline.  None if a whole
    line of at most TOKEN_LINE_LIMIT bytes has not come within SECONDS.

    It is read a byte at a time, so that nothing after the newline is taken
    from the connection: that belongs to whoever reads the connection next.
    """
    deadline = time.monotonic() + seconds
    line = bytearray()
    while len(line) < TOKEN_LINE_LIMIT:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return None
        sock.settimeout(remaining)
        try:
            byte = sock.recv(1)
        except OSError:  # which a timeout is
            return None
        if not byte:
            return None
        if byte == b"\n":
            return bytes(line)
        line += byte
    return None


def listening_line(path: Path | str, token: str) -> str:
    """What an engine prints on standard output when its socket is ready."""
    return f"RIG-LISTENING {path} {token}"


def token_of(line: str) -> str | None:
    """The token in the line that an engine printed when its socket was
    ready; None if the line is not that one.  The path may have spaces in
    it, and the token has none, so the token is what follows the last."""
    words = line.rstrip("\r\n").split(" ")
    if len(words) < 3 or words[0] != "RIG-LISTENING" or not words[-1]:
        return None
    return words[-1]


def check_token(sock: socket.socket, token: str, seconds: float = TOKEN_SECONDS) -> str | None:
    """Read the first line of SOCK and compare it with TOKEN's.  Returns None
    when the token was presented, and otherwise why it was not, in words
    that hold nothing of what was sent."""
    line = _first_line(sock, seconds)
    if line is None:
        return (
            f"it did not send a first line, of at most {TOKEN_LINE_LIMIT} bytes, "
            f"within {seconds:g} seconds"
        )
    word = f"{TOKEN_WORD} ".encode()
    line = line.removesuffix(b"\r")
    if not line.startswith(word):
        return "it sent something else before the token"
    if not hmac.compare_digest(line[len(word) :], token.encode()):
        return "its token was wrong"
    return None


class Transport:
    """One connection.  Callbacks run on the reader thread."""

    def __init__(
        self,
        read_line: Callable[[], bytes],
        write: Callable[[bytes], None],
        close_io: Callable[[], None],
        *,
        name: str,
    ) -> None:
        self.name = name
        self._read_line = read_line
        self._write = write
        self._close_io = close_io
        self._out: queue.SimpleQueue[bytes | None] = queue.SimpleQueue()
        self._queued = 0
        self._lock = threading.Lock()
        self._closed = False
        self._writer_thread: threading.Thread | None = None
        self.on_line: Callable[[bytes], None] = lambda line: None
        self.on_close: Callable[[], None] = lambda: None

    def start(self) -> None:
        threading.Thread(target=self._reader, name=f"{self.name}-reader", daemon=True).start()
        self._writer_thread = threading.Thread(
            target=self._writer, name=f"{self.name}-writer", daemon=True
        )
        self._writer_thread.start()

    def send(self, data: bytes) -> None:
        """Queue DATA (one message, without its newline).  Never blocks."""
        with self._lock:
            if self._closed:
                return
            self._queued += len(data)
            over = self._queued > QUEUE_LIMIT
        if over:
            self.close()
            return
        self._out.put(data)

    @property
    def queued_bytes(self) -> int:
        return self._queued

    def close(self, drain: float = 0.0) -> None:
        """Close the connection.  With DRAIN, first give queued output that many
        seconds to be written, so a reply sent just before shutdown is not lost."""
        with self._lock:
            if self._closed:
                return
            self._closed = True
        self._out.put(None)
        writer = self._writer_thread
        if drain > 0 and writer is not None and writer is not threading.current_thread():
            writer.join(drain)
        with contextlib.suppress(OSError):
            self._close_io()

    def _reader(self) -> None:
        try:
            while True:
                line = self._read_line()
                if not line:
                    break
                line = line.rstrip(b"\r\n")
                if line:
                    self.on_line(line)
        except OSError, ValueError:
            pass
        finally:
            # Do not close here: replies to lines already read may still be
            # on their way.  The owner closes once it has handled them.
            self.on_close()

    def _writer(self) -> None:
        while True:
            data = self._out.get()
            if data is None:
                return
            try:
                self._write(data + b"\n")
            except OSError, ValueError:
                self.close()
                return
            with self._lock:
                self._queued -= len(data)


def socket_transport(sock: socket.socket, name: str) -> Transport:
    sock.setblocking(True)
    reader = sock.makefile("rb")

    def close_io() -> None:
        with contextlib.suppress(OSError):
            sock.shutdown(socket.SHUT_RDWR)
        sock.close()

    return Transport(reader.readline, sock.sendall, close_io, name=name)


def stdio_transport() -> Transport:
    # Read and write the file descriptors directly.  A daemon thread blocked
    # inside sys.stdin's buffered reader makes interpreter shutdown abort.
    in_fd = sys.stdin.fileno()
    out_fd = sys.stdout.fileno()
    buffer = bytearray()

    def read_line() -> bytes:
        while True:
            newline = buffer.find(b"\n")
            if newline >= 0:
                line = bytes(buffer[: newline + 1])
                del buffer[: newline + 1]
                return line
            chunk = os.read(in_fd, 65536)
            if not chunk:
                rest = bytes(buffer)
                buffer.clear()
                return rest
            buffer.extend(chunk)

    def write(data: bytes) -> None:
        view = memoryview(data)
        while view:
            written = os.write(out_fd, view)
            view = view[written:]

    return Transport(read_line, write, lambda: None, name="stdio")


class Listener:
    """Accepts connections on a Unix socket.  A connection must present TOKEN
    in its first line (ENGINE 4.1).  ON_ACCEPT is called with one that did,
    and ON_REFUSE with the reason for one that did not, which is closed.
    Neither is called after `close` has returned.

    Each connection is checked on a thread of its own.  At most PENDING_LIMIT
    are being checked at one time, and one that comes while that many wait
    is refused at once, so that connections which send nothing cannot use
    up the engine's threads."""

    def __init__(
        self,
        path: Path,
        on_accept: Callable[[socket.socket], None],
        *,
        token: str,
        on_refuse: Callable[[str], None] = lambda reason: None,
        token_seconds: float = TOKEN_SECONDS,
        pending_limit: int = TOKEN_PENDING_LIMIT,
    ) -> None:
        self.path = path
        self._on_accept = on_accept
        self._on_refuse = on_refuse
        self._token = token
        self._token_seconds = token_seconds
        self._pending_limit = pending_limit
        self._stop = False
        # The connections that are being checked.  The lock is held while
        # `_stop` is read and a callback is made, so that `close` is certain
        # that none is made after it.  It is one that its holder may take
        # again, because a callback may close the listener.
        self._pending: set[socket.socket] = set()
        self._lock = threading.RLock()
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with contextlib.suppress(FileNotFoundError):
            path.unlink()
        self._sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        old_umask = os.umask(0o177)
        try:
            self._sock.bind(str(path))
        finally:
            os.umask(old_umask)
        os.chmod(path, 0o600)
        self._sock.listen(8)
        self._sock.settimeout(0.2)
        self._thread = threading.Thread(target=self._accept, name="listener", daemon=True)

    def start(self) -> None:
        self._thread.start()

    def _accept(self) -> None:
        while not self._stop:
            try:
                conn, _ = self._sock.accept()
            except TimeoutError:
                continue
            except OSError:
                return
            with self._lock:
                room = len(self._pending) < self._pending_limit
                if room:
                    self._pending.add(conn)
            if not room:
                self._refuse(conn, "too many connections were waiting to present the token")
                continue
            # On a thread of its own: a connection that sends nothing must
            # not keep the next one waiting.
            try:
                threading.Thread(
                    target=self._admit, args=(conn,), name="admit", daemon=True
                ).start()
            except RuntimeError:
                # No thread could be started.  This loop must go on all the
                # same, or nothing could connect from now on.
                with self._lock:
                    self._pending.discard(conn)
                self._refuse(conn, "the engine could not start a thread to check its token")

    def _admit(self, conn: socket.socket) -> None:
        reason = check_token(conn, self._token, self._token_seconds)
        with self._lock:
            self._pending.discard(conn)
            stopped = self._stop
            if reason is None and not stopped:
                self._on_accept(conn)
                return
        if stopped or reason is None:
            # The listener was closed while this one was being checked.
            with contextlib.suppress(OSError):
                conn.close()
            return
        self._refuse(conn, reason)

    def _refuse(self, conn: socket.socket, reason: str) -> None:
        """Close CONN, with a line that says why if it can be sent at once,
        and tell ON_REFUSE unless the listener has been closed."""
        with contextlib.suppress(OSError):
            conn.setblocking(False)  # this may be the thread that accepts
            conn.sendall(refusal_line())
        with contextlib.suppress(OSError):
            conn.shutdown(socket.SHUT_RDWR)
        conn.close()
        with self._lock:
            if not self._stop:
                self._on_refuse(reason)

    def close(self) -> None:
        """Stop accepting.  No callback is made after this returns: a
        connection that is still being checked is closed when its check ends."""
        with self._lock:
            self._stop = True
            waiting = list(self._pending)
        for conn in waiting:
            # This ends the check's wait.  The thread that checks closes it.
            with contextlib.suppress(OSError):
                conn.shutdown(socket.SHUT_RDWR)
        with contextlib.suppress(OSError):
            self._sock.close()
        with contextlib.suppress(OSError):
            self.path.unlink()

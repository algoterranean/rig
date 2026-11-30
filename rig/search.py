"""Finding text: patterns and their switches, replacement templates, and the
lines of a result (SEARCH 10).

Nothing here touches editor state.  Every function takes text as a string
and gives back plain values, so each may run in a worker thread.
"""

from __future__ import annotations

import bisect
import os
import re
import threading
from collections.abc import Callable, Iterator, Sequence
from concurrent.futures import Future
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from rig.errors import RigError

QUICK = 200_000  # characters: literal text in no more than this is searched directly
GRACE = 0.05  # seconds a caller on the loop waits for a search before it lets go
MAX_LINE = 240  # characters of a result's line that are shown
LEAD = 40  # characters kept before the first match of a line that is cut
MAX_FILE = 2_000_000  # bytes: a larger file is not searched
SNIFF = 8192  # bytes looked at to tell a binary file

type Span = tuple[int, int]
type IsWord = Callable[[str], bool]


class BadPattern(RigError):
    """A pattern, or a replacement template, that `re` does not accept."""


@dataclass
class Switches:
    """What changes the meaning of a pattern (SEARCH 10.3)."""

    regexp: bool = False
    case: bool = False
    word: bool = False

    def copy(self) -> Switches:
        return Switches(self.regexp, self.case, self.word)


def is_word(ch: str) -> bool:
    """A word character where no syntax table says: a letter, a digit or `_`."""
    return ch.isalnum() or ch == "_"


def folds(pattern: str, *, regexp: bool = False) -> bool:
    """Case is ignored unless the pattern has a capital in it.  In a regular
    expression a letter after a backslash is not one: `\\W` is not a capital."""
    if regexp:
        pattern = re.sub(r"\\.", "", pattern, flags=re.DOTALL)
    return pattern == pattern.lower()


def compile_pattern(pattern: str, switches: Switches | None = None) -> re.Pattern[str]:
    """PATTERN as `re` is to match it under SWITCHES."""
    switches = switches or Switches()
    flags = re.MULTILINE
    if not switches.case and folds(pattern, regexp=switches.regexp):
        flags |= re.IGNORECASE
    try:
        return re.compile(pattern if switches.regexp else re.escape(pattern), flags)
    except (re.error, RecursionError, OverflowError) as exc:
        raise BadPattern(str(exc)) from None


def matches(
    text: str,
    compiled: re.Pattern[str],
    *,
    word: IsWord | None = None,
    empty: bool = False,
    start: int = 0,
    end: int | None = None,
) -> Iterator[re.Match[str]]:
    """Each match of COMPILED in TEXT between START and END, without overlaps.

    With WORD, a match counts only when the characters on each side of it are
    not word characters.  A match of no width counts only with EMPTY.  After
    one, the search goes on a character later, so no pattern can loop.
    """
    stop = len(text) if end is None else min(end, len(text))
    at = start
    # Matched against the text as it is, so positions are right even where
    # changing a character's case would change its length.
    while at <= stop:
        match = compiled.search(text, at, stop)
        if match is None:
            return
        first, last = match.span()
        if word is not None and (
            (first > 0 and word(text[first - 1])) or (last < len(text) and word(text[last]))
        ):
            at = first + 1
        elif last == first:
            if empty:
                yield match
            at = last + 1
        else:
            yield match
            at = last


def find(
    text: str,
    compiled: re.Pattern[str],
    *,
    word: IsWord | None = None,
    empty: bool = False,
    start: int = 0,
    end: int | None = None,
) -> list[Span]:
    """Where each match is: `matches`, as (start, end)."""
    found = matches(text, compiled, word=word, empty=empty, start=start, end=end)
    return [m.span() for m in found]


def quick(text: str, switches: Switches) -> bool:
    """Whether a search of TEXT cannot be slow: literal text takes time in
    proportion to the text, whatever the pattern."""
    return not switches.regexp and len(text) <= QUICK


def in_background[T](fn: Callable[..., T], *args: Any, **kwargs: Any) -> Future[T]:
    """Run FN in a thread of its own and return at once.

    A thread for each call, and not a pool: `re` cannot be interrupted, and a
    pattern that never finishes must not hold up the searches that follow.
    """
    future: Future[T] = Future()
    # Running from the start: whoever stops waiting cannot cancel it then, and
    # the thread can still give its answer to a future that nobody reads.
    future.set_running_or_notify_cancel()

    def work() -> None:
        try:
            future.set_result(fn(*args, **kwargs))
        except BaseException as exc:  # noqa: BLE001 - handed to whoever asks for the result
            future.set_exception(exc)

    threading.Thread(target=work, name="rig-search", daemon=True).start()
    return future


# -- replacing -----------------------------------------------------------------


def expander(
    compiled: re.Pattern[str], replacement: str, switches: Switches | None = None
) -> Callable[[re.Match[str]], str]:
    """What a match is replaced with.  With regular expressions on, REPLACEMENT
    is a template of `re` (`\\1`, `\\g<name>`), checked here against the
    pattern; with them off it is the text itself."""
    if switches is None or not switches.regexp:
        return lambda match: replacement
    try:
        compiled.sub(replacement, "")  # parses the template, and replaces nothing
    except (re.error, IndexError) as exc:
        raise BadPattern(f"Bad replacement ({exc})") from None
    return lambda match: match.expand(replacement)


def replacements(
    text: str,
    compiled: re.Pattern[str],
    expand: Callable[[re.Match[str]], str],
    *,
    word: IsWord | None = None,
    start: int = 0,
    end: int | None = None,
) -> list[tuple[int, int, str]]:
    """Each match between START and END, with what is to replace it: (start,
    end, new text).  A match of no width counts."""
    found = matches(text, compiled, word=word, empty=True, start=start, end=end)
    return [(*m.span(), expand(m)) for m in found]


# -- the lines of a result -----------------------------------------------------


@dataclass(frozen=True)
class Hit:
    """One line with a match in it."""

    line: int  # from 1
    column: int  # of the first match, in characters from the start of the line
    text: str  # the line, cut if it is long
    spans: tuple[Span, ...]  # where the matches are in `text`


def _cut(line: str, spans: list[Span]) -> tuple[str, list[Span]]:
    """LINE no longer than MAX_LINE, cut around its first match."""
    if len(line) <= MAX_LINE:
        return line, spans
    first = max(0, spans[0][0] - LEAD)
    shown = line[first : first + MAX_LINE]
    before = "…" if first > 0 else ""
    after = "…" if first + MAX_LINE < len(line) else ""
    shift = len(before) - first
    limit = len(before) + len(shown)
    kept = [
        (max(a + shift, len(before)), min(b + shift, limit))
        for a, b in spans
        if a + shift < limit and b + shift > len(before)
    ]
    return before + shown + after, kept


def hits(
    text: str,
    compiled: re.Pattern[str],
    *,
    word: IsWord | None = None,
    limit: int | None = None,
) -> list[Hit]:
    """The lines of TEXT that have a match, at most LIMIT of them.  A match
    that covers several lines is at its first line, and is shown to the end
    of that line."""
    found: list[Hit] = []
    starts: list[int] | None = None  # where each line starts: made at the first match
    line = 0
    spans: list[Span] = []

    def close() -> None:
        assert starts is not None
        begin = starts[line - 1]
        end = starts[line] - 1 if line < len(starts) else len(text)
        whole = text[begin:end].rstrip("\r")
        inside = [(a - begin, min(b - begin, len(whole))) for a, b in spans]
        shown, kept = _cut(whole, inside)
        found.append(Hit(line, inside[0][0], shown, tuple(kept)))

    for match in matches(text, compiled, word=word):
        if starts is None:
            starts = [0, *(m.end() for m in re.finditer("\n", text))]
        at = bisect.bisect_right(starts, match.start())
        if at != line:
            if spans:
                close()
                if limit is not None and len(found) >= limit:
                    return found
            line, spans = at, []
        spans.append(match.span())
    if spans:
        close()
    return found


def read_text(path: Path) -> str | None:
    """The text of the file at PATH, or None for one that is not searched:
    a binary file, a very large one, one that cannot be read."""
    try:
        with path.open("rb") as file:
            head = file.read(SNIFF)
            if b"\0" in head:
                return None
            rest = file.read(MAX_FILE - len(head) + 1)
    except OSError:
        return None
    if len(head) + len(rest) > MAX_FILE:
        return None
    # Line ends as a buffer has them, so a line number means the same in both.
    return (head + rest).decode("utf-8", "replace").replace("\r\n", "\n")


def search_files(
    root: Path,
    names: Sequence[str],
    unsaved: dict[str, str],
    compiled: re.Pattern[str],
    *,
    word: IsWord | None = None,
    limit: int | None = None,
    stop: threading.Event | None = None,
) -> list[tuple[str, list[Hit]]]:
    """Search the files NAMES under ROOT, and give each one that has a match
    with its lines.  UNSAVED has the text to search in place of a file's own,
    by the file's real path: a name that is a link to that file gets it too.
    At most LIMIT lines are given in all.  Setting STOP ends it at the next file."""
    found: list[tuple[str, list[Hit]]] = []
    left = limit
    for name in names:
        if stop is not None and stop.is_set():
            break
        # The real path is asked for only when there is something unsaved.
        text = unsaved.get(os.path.realpath(root / name)) if unsaved else None
        if text is None:
            text = read_text(root / name)
        if text is None:
            continue
        lines = hits(text, compiled, word=word, limit=left)
        if not lines:
            continue
        found.append((name, lines))
        if left is not None:
            left -= len(lines)
            if left <= 0:
                break
    return found


# -- what the results buffer shows ----------------------------------------------

type Mark = tuple[int, int, dict[str, Any]]
NUMBER_WIDTH = 5


def group(name: str, file: str, lines: Sequence[Hit]) -> tuple[str, list[Mark]]:
    """The text of one file's results, and the spans to put on it: (start,
    end, properties), counted from the start of that text.

    NAME is what the file is called in the list, and FILE is its full path,
    which is what a link names.
    """
    text = name + "\n"
    marks: list[Mark] = [(0, len(name), {"face": "heading", "jump": (file, 1)})]
    for hit in lines:
        number = f"{hit.line:>{NUMBER_WIDTH}}: "
        begin = len(text)
        body = begin + len(number)
        text += number + hit.text + "\n"
        marks.append((begin, len(text) - 1, {"jump": (file, hit.line, hit.column), "result": True}))
        marks.append((begin, body - 2, {"face": "dim"}))
        marks.extend((body + a, body + b, {"face": "match"}) for a, b in hit.spans)
    return text, marks


def describe(switches: Switches) -> str:
    """The switches that are on, as they are shown: `.* Aa W`."""
    shown = [
        text
        for text, on in ((".*", switches.regexp), ("Aa", switches.case), ("W", switches.word))
        if on
    ]
    return " ".join(shown)

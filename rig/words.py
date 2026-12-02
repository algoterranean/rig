"""The words of open text that complete what is being typed (doc/TYPING.md 4.1).

Nothing here touches a buffer: `candidates` is given text.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from typing import Any

from rig.stability import provisional

# How much of one text is read, and how much of all the other texts together.
LIMIT = 1_000_000
OTHERS_LIMIT = 4_000_000


def _pattern(prefix: str, word_chars: str) -> re.Pattern[str]:
    """Matches a word that begins with PREFIX and is longer than it.  A word
    is letters, digits and WORD_CHARS, as a syntax table has it."""
    extra = re.escape(word_chars.replace("_", ""))
    alnum = r"\w" if "_" in word_chars else r"[^\W_]"
    char = f"(?:{alnum}|[{extra}])" if extra else alnum
    behind = f"(?<!{alnum})" + (f"(?<![{extra}])" if extra else "")
    # A prefix with a capital in it matches by case; one without matches
    # whatever the case.
    flags = 0 if prefix != prefix.lower() else re.IGNORECASE
    return re.compile(f"{behind}{re.escape(prefix)}{char}+", flags)


@provisional("0.1")
def candidates(
    prefix: str,
    text: str,
    pos: int,
    others: Iterable[tuple[str, Any]] = (),
    *,
    word_chars: str = "_",
) -> list[tuple[str, str]]:
    """The words that complete PREFIX, which ends at POS of TEXT, best first.

    Each is (word, where it is from).  The words of TEXT come first, the one
    with a use nearest to POS before the others; of two that are as near,
    the one before POS is first.  They are from "".  The words of OTHERS,
    which are (name, text) pairs, follow in the order in which they are
    first met, each from the name of its text.  A text of OTHERS may be a
    string or anything with a length that gives a piece of itself as a
    string, as a buffer does: only as much of it as is looked at is taken.
    A word is given once.  PREFIX itself is not given, and neither is the
    word that POS is in.
    """
    if not prefix:
        return []
    pattern = _pattern(prefix, word_chars)
    # Around POS, if TEXT is very long.
    low = max(0, pos - LIMIT // 2)
    nearest: dict[str, tuple[int, int]] = {}
    high = min(len(text), low + LIMIT)
    for match in pattern.finditer(text, low, high):
        start, end = match.span()
        if start <= pos <= end:
            continue  # the word that is being typed
        if end == high < len(text):
            continue  # cut short by where the reading stops
        key = (pos - end, 0) if end <= pos else (start - pos, 1)
        word = match.group()
        if word not in nearest or key < nearest[word]:
            nearest[word] = key
    found = [(word, "") for word in sorted(nearest, key=lambda w: nearest[w])]
    seen = set(nearest)
    budget = OTHERS_LIMIT
    for name, other in others:
        if budget <= 0:
            break
        end = min(len(other), LIMIT, budget)
        budget -= end
        for match in pattern.finditer(other[0:end]):
            word = match.group()
            if match.end() == end < len(other):
                continue  # cut short by where the reading stops
            if word not in seen:
                seen.add(word)
                found.append((word, name))
    return found

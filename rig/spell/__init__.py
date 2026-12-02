"""Spell checking (doc/TYPING.md 5): which words of a piece of text are
checked, where dictionaries are found, and the words that the user and a
project have added.

The check itself is `Speller.check`.  Nothing here touches a buffer.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from pathlib import Path

from rig import paths
from rig.safeio import read_regular
from rig.spell.hunspell import Dictionary
from rig.stability import provisional

DIRECTORY = "dictionaries"  # in the configuration directory
WORDS = "dictionary.txt"  # the user's own words, and a project's in its `.rig`
MAX_WORDS = 4_000_000  # bytes of a file of words that are read

# A run of letters, digits, underscores and apostrophes.  What is checked is
# the runs that are letters and apostrophes alone.
_TOKEN = re.compile(r"[\w'’]+")
# What a language may be called: it becomes the name of a file.
LANGUAGE = re.compile(r"[A-Za-z0-9_-]+")
# Text between backquotes is code, in a comment as in Markdown.
_CODE = re.compile(r"(`+)[^`\n]+?\1")
# A word that follows one of these with no space between is part of a path,
# an address, an escape or a name, and so is one that is followed by one.
_BEFORE = frozenset("\\/@#$%&{<=")
_AFTER = frozenset("\\/@(=")


def _inside_capital(word: str) -> bool:
    return any(ch.isupper() for ch in word[1:])


@provisional("0.1")
def words(text: str) -> list[tuple[int, int, str]]:
    """The words of TEXT that are checked, each as (start, end, word).

    A word is a run of letters, which may have apostrophes inside it.  A
    word of one letter is left out, and so is one that touches a digit or
    an underscore, one with a capital after its first letter, and one that
    is part of an address, a path, an escape or a piece of code."""
    found: list[tuple[int, int, str]] = []
    code = [match.span() for match in _CODE.finditer(text)] if "`" in text else []
    size = len(text)
    for match in _TOKEN.finditer(text):
        start, end = match.span()
        token = match.group()
        while token and token[0] in "'’":
            token, start = token[1:], start + 1
        while token and token[-1] in "'’":
            token, end = token[:-1], end - 1
        if len(token) < 2 or not token.replace("'", "").replace("’", "").isalpha():
            continue
        if _inside_capital(token):
            continue  # camelCase, an acronym, a name written its own way
        before = text[start - 1] if start > 0 else ""
        after = text[end] if end < size else ""
        if before in _BEFORE or after in _AFTER:
            continue
        if before == "." and start > 1 and not text[start - 2].isspace():
            continue  # the `txt` of `notes.txt`
        if after == "." and end + 1 < size and text[end + 1].isalpha():
            continue  # the `notes` of it
        if after == ":" and text.startswith("//", end + 1):
            continue
        if before == "-" and (start == 1 or text[start - 2].isspace() or text[start - 2] == "-"):
            continue  # an option of a command: `-v`, `--verbose`
        if any(a <= start < b for a, b in code):
            continue
        found.append((start, end, token))
    return found


# -- dictionaries --------------------------------------------------------------------


def directories(extra: str = "") -> list[Path]:
    """Where a dictionary is looked for, in order (TYPING 5.4)."""
    found: list[Path] = []
    if extra:
        found.append(Path(extra).expanduser())
    found.append(paths.config_dir() / DIRECTORY)
    found.extend(
        [
            Path.home() / "Library" / "Spelling",
            Path("/Library/Spelling"),
            Path("/usr/share/hunspell"),
            Path("/usr/share/myspell"),
            Path("/usr/share/myspell/dicts"),
        ]
    )
    return found


@provisional("0.1")
def find(language: str, extra: str = "") -> Path | None:
    """The `.dic` file of the dictionary for LANGUAGE (`en_US`), which has
    its `.aff` file beside it.  A language with no country (`en`) is the
    first dictionary of that language."""
    if LANGUAGE.fullmatch(language) is None:
        return None
    names = list(dict.fromkeys([language, language.replace("-", "_"), language.replace("_", "-")]))
    for directory in directories(extra):
        for name in names:
            dic = directory / f"{name}.dic"
            if dic.is_file() and dic.with_suffix(".aff").is_file():
                return dic
        if "_" not in language and "-" not in language:
            try:
                near = sorted(directory.glob(f"{language}[_-]*.dic"))
            except OSError:
                near = []
            for dic in near:
                if dic.with_suffix(".aff").is_file():
                    return dic
    return None


def read_words(file: Path) -> set[str]:
    """The words of a file that has one on a line.  None, if there is no such file."""
    try:
        text = read_regular(file, MAX_WORDS).decode("utf-8", "replace")
    except OSError:
        return set()
    return {line.strip() for line in text.splitlines() if line.strip() and line[0] != "#"}


def add_word(file: Path, word: str) -> None:
    """Add WORD to the file of words FILE, which is made if it is not there."""
    file.parent.mkdir(parents=True, exist_ok=True)
    try:
        existing = file.read_text(encoding="utf-8")
    except OSError:
        existing = ""
    if word in existing.splitlines():
        return
    separator = "" if not existing or existing.endswith("\n") else "\n"
    with file.open("a", encoding="utf-8") as out:
        out.write(f"{separator}{word}\n")


@provisional("0.1")
class Speller:
    """A dictionary and the words that have been added to it."""

    def __init__(self, dictionary: Dictionary | None, own: Iterable[str] = ()) -> None:
        self.dictionary = dictionary
        self.own = set(own)
        self._known: dict[str, bool] = {}

    @provisional("0.1")
    def check(self, word: str) -> bool:
        """Whether WORD is right.  With no dictionary every word is."""
        found = self._known.get(word)
        if found is None:
            if len(self._known) > 50_000:
                self._known.clear()
            found = self._known[word] = self._check(word)
        return found

    def _check(self, word: str) -> bool:
        dictionary = self.dictionary
        if dictionary is None:
            return True
        own = self.own
        if own:
            # A word that was added is right as it was written, with a
            # capital first, and all in capitals.
            straight = word.replace("’", "'")
            if straight in own or straight[:1].lower() + straight[1:] in own:
                return True
            if straight.isupper() and any(straight == w.upper() for w in own):
                return True
        if not dictionary.knows(word):
            return True  # in letters that the dictionary has no word in: not for it to say
        return dictionary.check(word)

    @provisional("0.1")
    def suggest(self, word: str) -> list[str]:
        return self.dictionary.suggest(word) if self.dictionary is not None else []


# The dictionaries that have been read, by file and by when it was written.
_dictionaries: dict[tuple[str, int], Dictionary] = {}


def dictionary(dic: Path) -> Dictionary:
    """The dictionary whose list of words is the file DIC.  Read once."""
    try:
        stamp = dic.stat().st_mtime_ns
    except OSError:
        stamp = 0
    key = (str(dic), stamp)
    found = _dictionaries.get(key)
    if found is None:
        if len(_dictionaries) > 8:
            _dictionaries.clear()
        found = _dictionaries[key] = Dictionary.load(dic)
    return found

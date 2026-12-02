"""A reader of Hunspell dictionaries (doc/TYPING.md 5.4), in Python.

A dictionary is two files.  The `.dic` file is a list of words, each with
flags.  The `.aff` file says what the flags mean: mostly which prefixes and
suffixes a word with a flag may take.  This reads what most dictionaries
need of that, and does not build compound words.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from rig.stability import provisional

_ENCODINGS = {
    "utf-8": "utf-8",
    "iso8859-1": "iso8859-1",
    "iso8859-2": "iso8859-2",
    "iso8859-15": "iso8859-15",
    "koi8-r": "koi8-r",
    "koi8-u": "koi8-u",
    "microsoft-cp1251": "cp1251",
    "cp1251": "cp1251",
    "microsoft-cp1250": "cp1250",
}
_SET = re.compile(rb"^\s*SET\s+(\S+)", re.MULTILINE)
SUGGESTIONS = 8


@dataclass(frozen=True, slots=True)
class Affix:
    flag: str
    strip: str  # what the affix takes off the word before it is added
    add: str
    condition: re.Pattern[str] | None  # what the word must be like to take it
    cross: bool  # whether a prefix and a suffix may be on the same word
    more: frozenset[str]  # the flags of the affixes that may follow this one


def _condition(text: str, *, suffix: bool) -> re.Pattern[str] | None:
    """A condition of an affix as a pattern: characters, `.`, and sets in
    brackets.  A suffix's is about the end of the word and a prefix's about
    its start."""
    if text in (".", ""):
        return None
    out: list[str] = []
    i = 0
    while i < len(text):
        ch = text[i]
        if ch == "[":
            end = text.find("]", i + 1)
            if end < 0:
                out.append(re.escape(text[i:]))
                break
            inner = text[i + 1 : end]
            negate = inner.startswith("^")
            chars = re.escape(inner[1:] if negate else inner).replace("\\-", "-")
            out.append(f"[{'^' if negate else ''}{chars}]" if chars else "")
            i = end + 1
        else:
            out.append("." if ch == "." else re.escape(ch))
            i += 1
    source = "".join(out)
    try:
        return re.compile(f"(?:{source})$" if suffix else source)
    except re.error:
        return None


@provisional("0.1")
class Dictionary:
    """The words that a Hunspell dictionary accepts."""

    def __init__(self, dic: str, aff: str = "") -> None:
        self.flag_type = "char"
        self.try_chars = ""
        self.forbidden = ""
        self.need_affix = ""
        self.keep_case = ""
        self.no_suggest = ""
        self.only_compound = ""
        self.replacements: list[tuple[str, str]] = []
        self.conversions: list[tuple[str, str]] = []
        self._aliases: list[frozenset[str]] = []
        # Affixes by the last character of what a suffix adds, or the first
        # of what a prefix adds.  Those that add nothing are under "".
        self.suffixes: dict[str, list[Affix]] = {}
        self.prefixes: dict[str, list[Affix]] = {}
        # Each word, with the flags of each of its entries.
        self.words: dict[str, tuple[frozenset[str], ...]] = {}
        self._letters: str | None = None
        self._script: frozenset[str] | None = None
        self._read_aff(aff)
        self._read_dic(dic)

    @classmethod
    @provisional("0.1")
    def load(cls, dic: Path, aff: Path | None = None) -> Dictionary:
        """Read the dictionary whose list of words is the file DIC.  Its
        other file is AFF, or the file beside DIC that ends in `.aff`."""
        aff = aff if aff is not None else dic.with_suffix(".aff")
        try:
            raw = aff.read_bytes()
        except OSError:
            raw = b""
        named = _SET.search(raw)
        name = named.group(1).decode("ascii", "replace").lower() if named else "iso8859-1"
        encoding = _ENCODINGS.get(name, "iso8859-1")
        return cls(dic.read_bytes().decode(encoding, "replace"), raw.decode(encoding, "replace"))

    # -- reading -----------------------------------------------------------------

    def _flags(self, text: str) -> frozenset[str]:
        if not text:
            return frozenset()
        if self._aliases and text.isdigit():
            index = int(text)
            return self._aliases[index - 1] if 0 < index <= len(self._aliases) else frozenset()
        if self.flag_type == "long":
            return frozenset(text[i : i + 2] for i in range(0, len(text), 2))
        if self.flag_type == "num":
            return frozenset(part for part in text.split(",") if part)
        return frozenset(text)

    def _read_aff(self, aff: str) -> None:
        lines = aff.lstrip("﻿").splitlines()
        headers: dict[tuple[str, str], bool] = {}
        aliases_begun = False
        for line in lines:
            parts = line.split()
            if not parts or parts[0].startswith("#"):
                continue
            key = parts[0]
            if key == "FLAG" and len(parts) > 1:
                self.flag_type = {"long": "long", "num": "num"}.get(parts[1], "char")
            elif key == "AF" and len(parts) > 1:
                if aliases_begun:
                    self._aliases.append(self._plain_flags(parts[1]))
                aliases_begun = True  # the first line says how many follow
            elif key == "TRY" and len(parts) > 1:
                self.try_chars = parts[1]
            elif key in ("FORBIDDENWORD", "NEEDAFFIX", "PSEUDOROOT", "KEEPCASE", "NOSUGGEST",
                         "ONLYINCOMPOUND") and len(parts) > 1:  # fmt: skip
                name = {
                    "FORBIDDENWORD": "forbidden", "NEEDAFFIX": "need_affix",
                    "PSEUDOROOT": "need_affix", "KEEPCASE": "keep_case",
                    "NOSUGGEST": "no_suggest", "ONLYINCOMPOUND": "only_compound",
                }[key]  # fmt: skip
                setattr(self, name, parts[1])
            elif key == "REP" and len(parts) > 2:
                self.replacements.append((parts[1].replace("_", " "), parts[2].replace("_", " ")))
            elif key == "ICONV" and len(parts) > 2:
                self.conversions.append((parts[1], parts[2]))
            elif key in ("PFX", "SFX") and len(parts) >= 4:
                flag = parts[1]
                if (key, flag) not in headers and parts[3].isdigit() and parts[2] in ("Y", "N"):
                    headers[(key, flag)] = parts[2] == "Y"  # the line that begins the group
                    continue
                cross = headers.get((key, flag), False)
                strip = "" if parts[2] == "0" else parts[2]
                added, _, more = parts[3].partition("/")
                added = "" if added == "0" else added
                suffix = key == "SFX"
                condition = _condition(parts[4] if len(parts) > 4 else ".", suffix=suffix)
                affix = Affix(flag, strip, added, condition, cross, self._flags(more))
                table = self.suffixes if suffix else self.prefixes
                index = (added[-1] if suffix else added[0]) if added else ""
                table.setdefault(index, []).append(affix)

    def _plain_flags(self, text: str) -> frozenset[str]:
        """The flags of an alias, which are never aliases themselves."""
        aliases, self._aliases = self._aliases, []
        try:
            return self._flags(text)
        finally:
            self._aliases = aliases

    def _read_dic(self, dic: str) -> None:
        words: dict[str, list[frozenset[str]]] = {}
        lines = dic.lstrip("﻿").splitlines()
        if lines and lines[0].strip().isdigit():
            lines = lines[1:]  # the first line says how many words follow
        for line in lines:
            # What follows a tab, or a space and a field such as `po:noun`,
            # describes the word and is not part of it.
            entry = line.split("\t", 1)[0].strip()
            if not entry or entry.startswith("#"):
                continue
            cut = re.search(r"\s+\w\w:", entry)
            if cut is not None:
                entry = entry[: cut.start()]
            word, slash, flags = entry.replace("\\/", "\0").partition("/")
            word = word.replace("\0", "/")
            if word:
                words.setdefault(word, []).append(
                    self._flags(flags.strip()) if slash else frozenset()
                )
        self.words = {word: tuple(entries) for word, entries in words.items()}

    # -- checking ----------------------------------------------------------------

    def _has(self, stem: str, flag: str, other: str | None = None) -> bool:
        """Whether STEM is an entry that may take the affix FLAG (and OTHER)."""
        for flags in self.words.get(stem, ()):
            if flag in flags and (other is None or other in flags):
                if self.forbidden not in flags:
                    return True
        return False

    def _suffixes_of(self, word: str) -> list[Affix]:
        found = self.suffixes.get(word[-1:], [])
        return [*found, *self.suffixes.get("", [])] if "" in self.suffixes else found

    def _prefixes_of(self, word: str) -> list[Affix]:
        found = self.prefixes.get(word[:1], [])
        return [*found, *self.prefixes.get("", [])] if "" in self.prefixes else found

    def _accepts(self, word: str, *, exact: bool = True) -> bool:
        """Whether WORD, in just these letters, is a word.  EXACT false means
        that the case of WORD has been changed to look it up, which an entry
        marked to keep its case does not allow."""
        entries = self.words.get(word)
        if entries is not None:
            for flags in entries:
                if self.forbidden and self.forbidden in flags:
                    return False
            for flags in entries:
                if self.need_affix and self.need_affix in flags:
                    continue
                if self.only_compound and self.only_compound in flags:
                    continue
                if not exact and self.keep_case and self.keep_case in flags:
                    continue
                return True
        for suffix in self._suffixes_of(word):
            if suffix.add and not word.endswith(suffix.add):
                continue
            stem = word[: len(word) - len(suffix.add)] + suffix.strip
            if not stem or (suffix.condition is not None and not suffix.condition.search(stem)):
                continue
            if self._has(stem, suffix.flag):
                return True
            # A suffix on a suffix: the inner one says that this one may follow it.
            for inner in self._suffixes_of(stem):
                if suffix.flag not in inner.more:
                    continue
                if inner.add and not stem.endswith(inner.add):
                    continue
                root = stem[: len(stem) - len(inner.add)] + inner.strip
                if inner.condition is not None and not inner.condition.search(root):
                    continue
                if root and self._has(root, inner.flag):
                    return True
            if not suffix.cross:
                continue
            # A prefix as well: the entry has to allow both.
            for prefix in self._prefixes_of(stem):
                if not prefix.cross or (prefix.add and not stem.startswith(prefix.add)):
                    continue
                root = prefix.strip + stem[len(prefix.add) :]
                if prefix.condition is not None and not prefix.condition.match(root):
                    continue
                if root and self._has(root, suffix.flag, prefix.flag):
                    return True
        for prefix in self._prefixes_of(word):
            if prefix.add and not word.startswith(prefix.add):
                continue
            stem = prefix.strip + word[len(prefix.add) :]
            if not stem or (prefix.condition is not None and not prefix.condition.match(stem)):
                continue
            if self._has(stem, prefix.flag):
                return True
        return False

    def _convert(self, word: str) -> str:
        for old, new in self.conversions:
            if old in word:
                word = word.replace(old, new)
        return word

    @provisional("0.1")
    def check(self, word: str) -> bool:
        """Whether WORD is spelled as the dictionary has it.  A word that the
        dictionary has in small letters is also right with a capital first,
        and all in capitals."""
        word = self._convert(word)
        if not word or self._accepts(word):
            return True
        lower = word.lower()
        if word == lower:
            return False
        if word == lower.capitalize() or word[1:] == lower[1:]:
            return self._accepts(lower, exact=False)  # a capital first
        if word == word.upper():
            return self._accepts(lower, exact=False) or self._accepts(
                lower.capitalize(), exact=False
            )
        return False

    @provisional("0.1")
    def knows(self, word: str) -> bool:
        """Whether WORD is in letters that the dictionary has words in.  A
        word in another script is not one that it can say is wrong."""
        letters = self._script
        if letters is None:
            seen: set[str] = set()
            for entry in self.words:
                seen.update(entry)
            seen.update(self.try_chars)
            letters = self._script = frozenset(
                {c.lower() for c in seen} | {c.upper() for c in seen} | {"'", "’"}
            )
        return all(ch in letters for ch in word)

    # -- suggesting --------------------------------------------------------------

    def _alphabet(self) -> str:
        if self._letters is None:
            letters = self.try_chars
            if not letters:
                seen: set[str] = set()
                for word in self.words:
                    seen.update(word)
                    if len(seen) > 200:
                        break
                letters = "".join(sorted(c for c in seen if c.isalpha() or c == "'"))
            self._letters = letters
        return self._letters

    def _hidden(self, word: str) -> bool:
        """Whether WORD is one that is right and is never offered."""
        if not self.no_suggest:
            return False
        return any(self.no_suggest in flags for flags in self.words.get(word, ()))

    def _near(self, word: str, *, replaced: bool) -> list[str]:
        """Spellings one change away from WORD.  With REPLACED they are the
        ones with one letter put for another, which are many and are tried
        last; without, the rest, the likeliest first."""
        letters = self._alphabet()
        if word == word.lower():
            letters = "".join(c for c in letters if c == c.lower())
        splits = [(word[:i], word[i:]) for i in range(len(word) + 1)]
        if replaced:
            return [a + c + b[1:] for a, b in splits if b for c in letters if c != b[0]]
        found: list[str] = []
        for old, new in self.replacements:
            anchored_start, anchored_end = old.startswith("^"), old.endswith("$")
            plain = old.strip("^$")
            if not plain:
                continue
            at = word.find(plain)
            while at >= 0:
                if (not anchored_start or at == 0) and (
                    not anchored_end or at + len(plain) == len(word)
                ):
                    found.append(word[:at] + new + word[at + len(plain) :])
                at = word.find(plain, at + 1)
        found.extend(a + b[1] + b[0] + b[2:] for a, b in splits if len(b) > 1)  # swapped
        found.extend(a + b[1:] for a, b in splits if b)  # one too many
        found.extend(a + c + b for a, b in splits for c in letters)  # one missing
        return found

    @provisional("0.1")
    def suggest(self, word: str, limit: int = SUGGESTIONS) -> list[str]:
        """Words to put in place of WORD, the likeliest first: at most LIMIT."""
        word = self._convert(word)
        lower = word.lower()
        capital = len(word) > 1 and word == lower.capitalize()
        upper = len(word) > 1 and word == word.upper() and word != lower
        found: list[str] = []

        def offer(candidate: str, recase: bool) -> None:
            if recase:
                candidate = candidate.upper() if upper else candidate[:1].upper() + candidate[1:]
            if candidate != word and candidate not in found:
                found.append(candidate)

        def good(candidate: str) -> bool:
            return bool(candidate) and self.check(candidate) and not self._hidden(candidate)

        # As it is written, and then in small letters: `Teh` is `teh` with a capital.
        for form, recase in (
            ((word, False), (lower, True)) if capital or upper else ((word, False),)
        ):
            if form != word and good(form):
                offer(form, recase)
            for candidate in self._near(form, replaced=False):
                if len(found) >= limit:
                    return found
                if candidate not in found and good(candidate):
                    offer(candidate, recase)
            # Two words that were run together.
            for i in range(1, len(form)):
                if len(found) >= limit:
                    return found
                if len(form) - i < 2 or (i < 2 and form[:i] not in ("a", "I")):
                    continue
                if good(form[:i]) and good(form[i:]):
                    offer(f"{form[:i]} {form[i:]}", recase)
            for candidate in self._near(form, replaced=True):
                if len(found) >= limit:
                    return found
                if candidate not in found and good(candidate):
                    offer(candidate, recase)
        return found[:limit]

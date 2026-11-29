"""What a terminal sends a program for a key, a paste and a mouse event
(doc/TERMINAL.md 4.4), as xterm sends them."""

from __future__ import annotations

from rig import keys as keys_module

_CURSOR = {"<up>": "A", "<down>": "B", "<right>": "C", "<left>": "D", "<home>": "H", "<end>": "F"}
_TILDE = {
    "<insert>": 2, "<delete>": 3, "<prior>": 5, "<next>": 6,
    "<f5>": 15, "<f6>": 17, "<f7>": 18, "<f8>": 19, "<f9>": 20, "<f10>": 21,
    "<f11>": 23, "<f12>": 24,
}  # fmt: skip
_FUNCTION = {"<f1>": "P", "<f2>": "Q", "<f3>": "R", "<f4>": "S"}
# What Control makes of a key that is not a letter.
_CONTROL = {
    "@": "\x00", "<space>": "\x00", "2": "\x00", "[": "\x1b", "3": "\x1b", "\\": "\x1c",
    "4": "\x1c", "]": "\x1d", "5": "\x1d", "^": "\x1e", "6": "\x1e", "_": "\x1f", "7": "\x1f",
    "/": "\x1f", "?": "\x7f", "8": "\x7f",
}  # fmt: skip


def encode_key(key: str, *, app_cursor: bool = False) -> str | None:
    """What is sent for KEY, which is in the engine's notation (ENGINE 4.7).
    None for a key that a terminal has nothing to send for: one with Super,
    or a mouse button."""
    mods, base = keys_module.split(key)
    if "s" in mods:
        return None
    control, meta, shift = "C" in mods, "M" in mods, "S" in mods
    lead = "\x1b" if meta else ""
    # How xterm writes the modifiers of a named key: 1, and 1 for Shift, 2 for Meta, 4 for Control.
    modifier = 1 + (1 if shift else 0) + (2 if meta else 0) + (4 if control else 0)
    if base in _CURSOR:
        if modifier > 1:
            return f"\x1b[1;{modifier}{_CURSOR[base]}"
        return ("\x1bO" if app_cursor else "\x1b[") + _CURSOR[base]
    if base in _TILDE:
        return f"\x1b[{_TILDE[base]};{modifier}~" if modifier > 1 else f"\x1b[{_TILDE[base]}~"
    if base in _FUNCTION:
        return f"\x1b[1;{modifier}{_FUNCTION[base]}" if modifier > 1 else "\x1bO" + _FUNCTION[base]
    if base == "<return>":
        return lead + "\r"
    if base == "<tab>":
        return "\x1b[Z" if shift else lead + "\t"
    if base == "<backspace>":
        return lead + ("\x08" if control else "\x7f")
    if base == "<escape>":
        return lead + "\x1b"
    if control:
        if base in _CONTROL:
            return lead + _CONTROL[base]
        if len(base) == 1 and base.isascii() and base.isalpha():
            return lead + chr(ord(base.upper()) & 0x1F)
    text = keys_module.text_of(base)
    if text is None:
        return None
    return lead + text


def encode_paste(text: str, *, bracketed: bool) -> str:
    """TEXT as it is sent when pasted.  A program that asked to be told
    where a paste begins and ends is told; one that did not is sent the lines
    as if they were typed."""
    text = text.replace("\r\n", "\n").replace("\n", "\r")
    if bracketed:
        # What would end the paste early is taken out of it.
        return "\x1b[200~" + text.replace("\x1b", "") + "\x1b[201~"
    return text


def encode_mouse(
    button: int, action: str, column: int, row: int, mods: str, *, sgr: bool
) -> str | None:
    """A mouse event at COLUMN and ROW of the screen, both from 0.  BUTTON is
    1 to 3, or 4 and 5 for the wheel turned up and down; ACTION is "press",
    "release" or "drag"."""
    if button in (4, 5):
        if action != "press":
            return None
        code = 64 + (button - 4)
    else:
        code = button - 1
        if action == "drag":
            code += 32
    code += (4 if "S" in mods else 0) + (8 if "M" in mods else 0) + (16 if "C" in mods else 0)
    if sgr:
        return f"\x1b[<{code};{column + 1};{row + 1}{'m' if action == 'release' else 'M'}"
    if action == "release":
        code = (code & ~3) | 3
    if column > 222 or row > 222:
        return None  # the older form has no way to say it
    return "\x1b[M" + chr(32 + code) + chr(33 + column) + chr(33 + row)

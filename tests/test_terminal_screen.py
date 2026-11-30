"""The terminal's screen and what it sends for keys (doc/TERMINAL.md 4): no
engine, no process."""

from __future__ import annotations

from rig.terminal.keys import encode_key, encode_mouse, encode_paste
from rig.terminal.screen import BOLD, DEFAULT, REVERSE, UNDERLINE, Screen, char_width


def screen(cols: int = 20, rows: int = 5) -> Screen:
    return Screen(cols, rows)


def text(s: Screen) -> list[str]:
    return [row.render()[0] for row in s.grid]


def fed(data: str, cols: int = 20, rows: int = 5) -> Screen:
    s = screen(cols, rows)
    s.feed(data)
    return s


# -- text ----------------------------------------------------------------------------


def test_text_goes_where_the_cursor_is_and_moves_it() -> None:
    s = fed("hello\r\nworld")
    assert text(s) == ["hello", "world", "", "", ""]
    assert (s.x, s.y) == (5, 1)


def test_a_line_feed_alone_keeps_the_column() -> None:
    s = fed("ab\ncd")
    assert text(s) == ["ab", "  cd", "", "", ""]


def test_text_wraps_at_the_last_column_only_when_more_is_written() -> None:
    s = fed("abcde", cols=5)
    assert (s.x, s.y, s.wrap_next) == (4, 0, True)
    s.feed("f")
    assert text(s)[:2] == ["abcde", "f"] and (s.x, s.y) == (1, 1)
    # With wrapping off, what does not fit is written over the last column.
    t = fed("\x1b[?7labcdefg", cols=5)
    assert text(t)[:2] == ["abcdg", ""]


def test_backspace_tab_and_carriage_return() -> None:
    s = fed("abc\x08\x08X\tY\rZ")
    assert text(s)[0] == "ZXc     Y"
    s = fed("\x1b[3g\x1b[5G\x1bH\ra\tb")  # every stop cleared, one set at column 5
    assert text(s)[0] == "a   b"


def test_a_sequence_may_arrive_in_pieces() -> None:
    s = screen()
    for piece in ("a\x1b", "[", "3", "1", "mb\x1b]0;ti", "tle\x07c"):
        s.feed(piece)
    assert text(s)[0] == "abc" and s.title == "title"
    assert s.grid[0].render()[1] == ((1, 3, (1, None, 0)),)


def test_wide_characters_take_two_cells_and_joining_ones_none() -> None:
    assert [char_width(c) for c in "a中́"] == [1, 2, 0]
    s = fed("中b")
    assert s.grid[0].chars[:3] == ["中", "", "b"] and s.x == 3
    assert s.cursor_offset() == 2  # in code points, where the buffer's cursor goes
    s.feed("\ré")
    assert s.grid[0].chars[:3] == ["é", " ", "b"]  # half a wide character is not left
    # One that does not fit in the last column goes to the next row whole.
    t = fed("abcd中", cols=5)
    assert text(t)[:2] == ["abcd", "中"]


def test_the_line_drawing_set() -> None:
    s = fed("\x1b(0lqk\x1b(Blqk")
    assert text(s)[0] == "┌─┐lqk"


# -- colours -------------------------------------------------------------------------


def test_colours_and_flags() -> None:
    s = fed("\x1b[1;31;44mA\x1b[0mB\x1b[38;5;200mC\x1b[48;2;1;2;3mD\x1b[38:2::10:20:30mE")
    row = s.grid[0]
    assert row.attrs[0] == (1, 4, BOLD)
    assert row.attrs[1] == DEFAULT
    assert row.attrs[2] == (200, None, 0)
    assert row.attrs[3] == (200, "#010203", 0)
    assert row.attrs[4] == ("#0a141e", "#010203", 0)
    s = fed("\x1b[4;7mA\x1b[24mB\x1b[27;91;102mC")
    assert [a for a in s.grid[0].attrs[:3]] == [
        (None, None, UNDERLINE | REVERSE), (None, None, REVERSE), (9, 10, 0),
    ]  # fmt: skip


def test_a_row_is_its_text_and_the_parts_not_in_the_default_colours() -> None:
    s = fed("ab\x1b[32mcd\x1b[0m  \x1b[41m  \x1b[0m   ")
    rendered = s.grid[0].render()
    # Blank cells at the end are left out, but not ones with a background.
    assert rendered == ("abcd    ", ((2, 4, (2, None, 0)), (6, 8, (None, 1, 0))))
    assert s.grid[0].render() is rendered  # kept until the row changes
    s.feed("\rX")
    assert s.grid[0].render()[0] == "Xbcd    "


def test_erasing_keeps_the_background_that_is_set() -> None:
    s = fed("abcdef\x1b[3G\x1b[44m\x1b[K")
    assert s.grid[0].render() == ("ab" + " " * 18, ((2, 20, (None, 4, 0)),))
    s = fed("one\r\ntwo\r\nthree\x1b[2;2H\x1b[1J")
    assert text(s)[:3] == ["", "  o", "three"]
    s.feed("\x1b[J")
    assert text(s)[:3] == ["", "", ""]
    s = fed("abcdef\x1b[2G\x1b[2X")
    assert text(s)[0] == "a  def"


# -- moving and scrolling --------------------------------------------------------------


def test_the_cursor_is_moved_and_kept_on_the_screen() -> None:
    s = fed("\x1b[3;4Hx\x1b[2A\x1b[10Cy\x1b[99B\x1b[99Dz\x1b[2;2fw\x1b[4dv\x1b[1Gu")
    assert text(s) == ["              y", " w", "   x", "u v", "z"]
    assert (s.x, s.y) == (1, 3)


def test_rows_that_scroll_off_the_main_screen_are_kept() -> None:
    s = fed("1\r\n2\r\n3\r\n4\r\n", rows=3)
    assert text(s) == ["3", "4", ""]
    assert [row.render()[0] for row in s.take_scrolled()] == ["1", "2"]
    assert s.take_scrolled() == []


def test_a_scrolling_region_scrolls_alone() -> None:
    s = fed("a\r\nb\r\nc\r\nd\r\ne\x1b[2;4r\x1b[4;1H\nX")
    assert text(s) == ["a", "c", "d", "X", "e"]
    assert s.take_scrolled() == []  # the top row did not leave the screen
    s.feed("\x1b[2;1H\x1bM")  # a reverse index at the top of the region
    assert text(s) == ["a", "", "c", "d", "e"]
    s.feed("\x1b[r\x1b[1;1H\x1b[2S")
    assert text(s) == ["c", "d", "e", "", ""] and len(s.take_scrolled()) == 2
    s.feed("\x1b[T")
    assert text(s) == ["", "c", "d", "e", ""]


def test_lines_and_characters_are_inserted_and_deleted() -> None:
    s = fed("a\r\nb\r\nc\r\nd\r\ne\x1b[2;1H\x1b[L")
    assert text(s) == ["a", "", "b", "c", "d"]
    s.feed("\x1b[2M")
    assert text(s) == ["a", "c", "d", "", ""]
    s.feed("\x1b[1;1H\x1b[M")
    assert text(s)[0] == "c" and s.take_scrolled() == []  # a deleted row is not history
    s = fed("abcdef\x1b[2G\x1b[2@")
    assert text(s)[0] == "a  bcdef"
    s.feed("\x1b[3P")
    assert text(s)[0] == "acdef"
    s = fed("\x1b[4habc\rX")  # insert mode
    assert text(s)[0] == "Xabc"


def test_the_alternate_screen_is_another_screen() -> None:
    s = fed("shell\x1b[?1049h")
    assert s.alternate and text(s)[0] == ""
    s.feed("vim\r\n" * 9)
    assert s.take_scrolled() == []  # nothing of it is history
    s.feed("\x1b[?1049l")
    assert not s.alternate and text(s)[0] == "shell" and (s.x, s.y) == (5, 0)


def test_the_saved_cursor() -> None:
    s = fed("\x1b[2;3H\x1b[31m\x1b7\x1b[H\x1b[0mab\x1b8c")
    assert text(s)[:2] == ["ab", "  c"] and s.grid[1].attrs[2] == (1, None, 0)


# -- modes and answers -----------------------------------------------------------------


def test_modes_that_say_how_input_is_sent() -> None:
    s = fed("\x1b[?1h\x1b[?2004h\x1b[?1000h\x1b[?1006h\x1b[?25l\x1b=")
    assert (s.app_cursor, s.bracketed_paste, s.mouse, s.sgr_mouse) == (True, True, "press", True)
    assert not s.cursor_visible and s.app_keypad
    s.feed("\x1b[?1l\x1b[?2004l\x1b[?1003h\x1b[?25h\x1b[6 q")
    assert (s.app_cursor, s.bracketed_paste, s.mouse) == (False, False, "any")
    assert s.cursor_visible and s.cursor_shape == "bar"
    s.feed("\x1b[?1003l\x1b[2 q")
    assert s.mouse is None and s.cursor_shape == "block"


def test_what_a_program_asks_is_answered() -> None:
    s = screen()
    said: list[str] = []
    s.reply = said.append
    s.colours = lambda: ("#d4d4d4", "#1e1e1e")
    s.feed("\x1b[3;5H\x1b[6n\x1b[5n\x1b[c\x1b[>c\x1b[18t\x1b]11;?\x07\x1b[?2004$p\x1b[?9999$p")
    assert said == [
        "\x1b[3;5R", "\x1b[0n", "\x1b[?62;22c", "\x1b[>1;10;0c", "\x1b[8;5;20t",
        "\x1b]11;rgb:1e1e/1e1e/1e1e\x1b\\", "\x1b[?2004;2$y", "\x1b[?9999;0$y",
    ]  # fmt: skip


def test_strings_that_are_not_acted_on_are_not_printed() -> None:
    s = fed("a\x1bP1$r0m\x1b\\b\x1b_junk\x1b\\c\x1b]8;;http://x\x1b\\link\x1b]8;;\x1b\\")
    assert text(s)[0] == "abclink"
    s = fed("\x1b]7;file://host/tmp/dir\x07\x1b[3J")
    assert s.cwd == "/tmp/dir" and s.clear_history


def test_the_whole_reset() -> None:
    s = fed("\x1b[31mabc\x1b[?1049h\x1b[2;4r\x1bc")
    assert text(s)[0] == "" and s.attr == DEFAULT and not s.alternate and s.bottom == 4


# -- another size ----------------------------------------------------------------------


def test_a_smaller_screen_keeps_the_cursor_and_what_is_above_it() -> None:
    s = fed("1\r\n2\r\n3\r\n4\r\n5")
    s.resize(20, 3)
    assert text(s) == ["3", "4", "5"] and (s.x, s.y) == (1, 2)
    assert [row.render()[0] for row in s.take_scrolled()] == ["1", "2"]
    # Rows below the cursor go first, and they are not history.
    s = fed("1\r\n2\x1b[1;1H")
    s.resize(20, 2)
    assert text(s) == ["1", "2"] and s.take_scrolled() == []


def test_the_screen_that_is_not_on_show_keeps_its_cursor_and_the_rows_above_it() -> None:
    # A shell with its prompt on the last row, and then a program with the
    # whole screen, in a panel that is made smaller.
    s = fed("1\r\n2\r\n3\r\n4\r\nprompt> \x1b[?1049h\x1b[Hvim")
    s.resize(20, 2)
    assert text(s) == ["vim", ""]
    # What was above the prompt is history at once; nothing of the program's is.
    assert [row.render()[0] for row in s.take_scrolled()] == ["1", "2", "3"]
    s.feed("\x1b[?1049l")
    # The prompt is still there, with the cursor after it.
    assert text(s) == ["4", "prompt>"] and (s.x, s.y) == (8, 1)
    assert s.take_scrolled() == []
    # A cursor that a program saved moves with the rows it was on.
    t = fed("1\r\n2\r\n3\r\n4\r\n\x1b[4;3H\x1b7\x1b[5;1H")
    t.resize(20, 3)
    t.feed("\x1b8X")
    assert text(t) == ["3", "4 X", ""]


def test_a_larger_or_narrower_screen() -> None:
    s = fed("abcdefgh\r\nxy")
    s.resize(4, 7)
    assert text(s)[:2] == ["abcd", "xy"] and len(s.grid) == 7 and s.bottom == 6
    s.feed("\x1b[7;1Hend")
    assert text(s)[6] == "end"
    s.resize(12, 7)
    s.feed("\x1b[1;1H\tT")
    assert text(s)[0] == "abcd    T"  # the stops are there in the columns that are new


# -- keys ------------------------------------------------------------------------------


def test_keys_as_a_terminal_sends_them() -> None:
    sent = {
        "a": "a", "A": "A", "<space>": " ", "é": "é", "<return>": "\r", "<tab>": "\t",
        "S-<tab>": "\x1b[Z", "<backspace>": "\x7f", "<escape>": "\x1b",
        "C-c": "\x03", "C-x": "\x18", "C-<space>": "\x00", "C-[": "\x1b", "C-_": "\x1f",
        "M-f": "\x1bf", "M-<backspace>": "\x1b\x7f", "C-M-a": "\x1b\x01",
        "<up>": "\x1b[A", "<left>": "\x1b[D", "<home>": "\x1b[H", "<end>": "\x1b[F",
        "C-<right>": "\x1b[1;5C", "S-<up>": "\x1b[1;2A", "M-<left>": "\x1b[1;3D",
        "<delete>": "\x1b[3~", "<prior>": "\x1b[5~", "<next>": "\x1b[6~", "C-<delete>": "\x1b[3;5~",
        "<f1>": "\x1bOP", "<f5>": "\x1b[15~", "<f12>": "\x1b[24~", "S-<f1>": "\x1b[1;2P",
    }  # fmt: skip
    assert {key: encode_key(key) for key in sent} == sent
    assert encode_key("<up>", app_cursor=True) == "\x1bOA"
    assert encode_key("C-<up>", app_cursor=True) == "\x1b[1;5A"
    # Nothing is sent for what a terminal has no key for.
    assert encode_key("s-c") is None and encode_key("<mouse-1>") is None


def test_a_paste_is_marked_for_a_program_that_asked() -> None:
    assert encode_paste("a\nb\r\nc", bracketed=False) == "a\rb\rc"
    assert encode_paste("a\x1b[201~b", bracketed=True) == "\x1b[200~a[201~b\x1b[201~"


def test_the_mouse_as_a_terminal_reports_it() -> None:
    assert encode_mouse(1, "press", 4, 2, "", sgr=True) == "\x1b[<0;5;3M"
    assert encode_mouse(1, "release", 4, 2, "", sgr=True) == "\x1b[<0;5;3m"
    assert encode_mouse(3, "drag", 0, 0, "C", sgr=True) == "\x1b[<50;1;1M"
    assert encode_mouse(4, "press", 0, 0, "", sgr=True) == "\x1b[<64;1;1M"
    assert encode_mouse(5, "press", 0, 0, "", sgr=True) == "\x1b[<65;1;1M"
    assert encode_mouse(1, "press", 4, 2, "", sgr=False) == "\x1b[M %#"
    assert encode_mouse(1, "release", 4, 2, "", sgr=False) == "\x1b[M#%#"
    assert encode_mouse(1, "press", 300, 2, "", sgr=False) is None

"""The pure parts of the small text commands (ENGINE 7.8): text in, text out."""

from __future__ import annotations

from rig.syntax.table import DEFAULT, Syntax
from rig.text import transform
from rig.text.graphemes import text_width

BRACKETS = DEFAULT.brackets


# -- width -----------------------------------------------------------------------


def test_width_counts_clusters_and_wide_characters() -> None:
    assert text_width("plain") == 5
    assert text_width("中文") == 4  # a wide character is two columns
    assert text_width("é") == 1  # a letter and its accent are one cluster
    assert text_width("👨‍👩‍👧") == 2  # five code points, one wide cluster
    assert text_width("\tx", 4) == 5 and text_width("ab\tx", 4) == 5  # to the next tab stop
    assert text_width("\t", 4, start=3) == 1


# -- joining ---------------------------------------------------------------------


def test_join_gap_is_one_space() -> None:
    assert transform.join_gap("one", "two", BRACKETS) == " "
    assert transform.join_gap("one,", "two", BRACKETS) == " "


def test_join_gap_is_nothing_beside_a_bracket_or_an_empty_line() -> None:
    assert transform.join_gap("f(", "x", BRACKETS) == ""
    assert transform.join_gap("x", ")", BRACKETS) == ""
    assert transform.join_gap("[", "]", BRACKETS) == ""
    assert transform.join_gap("x", "]  # done", BRACKETS) == ""
    assert transform.join_gap("", "x", BRACKETS) == ""
    assert transform.join_gap("x", "", BRACKETS) == ""
    # A closing bracket on the left and an opening one on the right are words.
    assert transform.join_gap("f()", "(g)", BRACKETS) == " "
    assert transform.join_gap("f(", "x") == " "  # no brackets given: none are known


# -- case ------------------------------------------------------------------------


def test_capitalize_words() -> None:
    assert transform.capitalize_words("hello wORLD") == "Hello World"
    assert transform.capitalize_words("  two  spaces ") == "  Two  Spaces "
    assert transform.capitalize_words("snake_case-name") == "Snake_Case-Name"
    assert transform.capitalize_words("3rd place") == "3rd Place"


def test_capitalize_words_takes_what_a_word_is_from_the_table() -> None:
    prose = Syntax(word_chars="_'")
    assert transform.capitalize_words("don't stop", prose.is_word) == "Don't Stop"
    assert transform.capitalize_words("don't stop", DEFAULT.is_word) == "Don'T Stop"
    assert transform.capitalize_words("snake_case", DEFAULT.is_word) == "Snake_case"


def test_case_of_awkward_characters() -> None:
    assert transform.capitalize_words("ǆungla") == "ǅungla"  # a title-case letter of its own
    assert transform.capitalize_words("ﬁsh") == "Fish"  # the ligature becomes two letters
    assert transform.capitalize_words("ΟΔΟΣ") == "Οδος"  # the last sigma takes its final form
    assert transform.capitalize_words("éCOLE") == "École"


# -- sorting ---------------------------------------------------------------------


def test_sort_lines() -> None:
    lines = ["pear", "Apple", "fig", "apple"]
    assert transform.sort_lines(lines) == ["Apple", "apple", "fig", "pear"]
    assert transform.sort_lines(lines, reverse=True) == ["pear", "fig", "apple", "Apple"]


def test_sort_lines_ignoring_case_keeps_the_order_of_equal_lines() -> None:
    lines = ["b", "A", "a", "B"]
    assert transform.sort_lines(lines) == ["A", "B", "a", "b"]
    assert transform.sort_lines(lines, ignore_case=True) == ["A", "a", "b", "B"]
    assert transform.sort_lines(lines, ignore_case=True, reverse=True) == ["b", "B", "A", "a"]


def test_sort_lines_by_number() -> None:
    lines = ["10 ten", "9 nine", "none", "-2 minus", "item 1.5", "100"]
    assert transform.sort_lines(lines) == [
        "-2 minus",
        "10 ten",
        "100",
        "9 nine",
        "item 1.5",
        "none",
    ]
    assert transform.sort_lines(lines, numeric=True) == [
        "none", "-2 minus", "item 1.5", "9 nine", "10 ten", "100",
    ]  # fmt: skip
    assert transform.sort_lines(["b 2", "a 2", "c 1"], numeric=True) == ["c 1", "b 2", "a 2"]


def test_sort_lines_by_number_tells_large_whole_numbers_apart() -> None:
    # Above 2**53 a float cannot tell one whole number from the next.
    lines = ["9007199254740993", "9007199254740992", "9007199254740994"]
    assert transform.sort_lines(lines, numeric=True) == [
        "9007199254740992", "9007199254740993", "9007199254740994",
    ]  # fmt: skip
    assert transform.sort_lines(["0.30000000000000001", "0.3"], numeric=True) == [
        "0.3", "0.30000000000000001",
    ]  # fmt: skip


def test_first_number() -> None:
    assert transform.first_number("version 12 of 40") == 12
    assert transform.first_number("-3.5 degrees") == -3.5
    assert transform.first_number("item-7") == 7  # a hyphen, not a sign
    assert transform.first_number("no digits") is None


def test_sort_lines_unique() -> None:
    lines = ["b", "a", "b", "", "a", ""]
    assert transform.sort_lines(lines, unique=True) == ["", "a", "b"]
    assert transform.sort_lines(["B", "b", "a"], unique=True) == ["B", "a", "b"]
    assert transform.sort_lines(["B", "b", "a"], unique=True, ignore_case=True) == ["a", "B"]


# -- filling ---------------------------------------------------------------------


def test_words_of() -> None:
    assert transform.words_of("  one\ttwo \n three  ") == ["one", "two", "three"]
    assert transform.words_of("10 km away") == ["10 km", "away"]  # a no-break space
    assert transform.words_of(" \n ") == []


def test_fill_breaks_at_the_width() -> None:
    words = "the quick brown fox jumps over the lazy dog".split()
    assert transform.fill(words, 15) == ["the quick brown", "fox jumps over", "the lazy dog"]
    assert transform.fill(words, 16) == ["the quick brown", "fox jumps over", "the lazy dog"]
    assert transform.fill(words, 19) == ["the quick brown fox", "jumps over the lazy", "dog"]
    assert transform.fill(words, 1000) == [" ".join(words)]
    assert transform.fill([], 10) == []


def test_fill_gives_a_long_word_a_line_to_itself() -> None:
    assert transform.fill(["a", "https://example.org/long", "b", "c"], 6) == [
        "a", "https://example.org/long", "b c",
    ]  # fmt: skip


def test_fill_counts_the_prefix_and_keeps_it_on_every_line() -> None:
    words = "one two three four".split()
    assert transform.fill(words, 11, "# ") == ["# one two", "# three", "# four"]
    assert transform.fill(words, 13, "  - ", "    ") == ["  - one two", "    three", "    four"]
    # A tab in the prefix goes to the next tab stop: eight columns, or four.
    assert transform.fill(words, 16, "\t") == ["\tone two", "\tthree", "\tfour"]
    assert transform.fill(words, 16, "\t", tab_width=4) == ["\tone two", "\tthree four"]


def test_fill_counts_a_wide_character_as_two_columns() -> None:
    assert transform.fill(["中文中文", "中文"], 12) == ["中文中文", "中文"]  # 8 + 1 + 4 is 13
    assert transform.fill(["中文中文", "中"], 12) == ["中文中文 中"]  # 8 + 1 + 2 is 11
    assert transform.fill(["éé", "ab"], 5) == ["éé ab"]  # two clusters


def test_place_after_filling() -> None:
    old = "one two\nthree"
    new = "one\ntwo three"
    assert transform.place_after_filling(old, new, 0) == 0
    assert transform.place_after_filling(old, new, 2) == 2  # inside "one"
    assert transform.place_after_filling(old, new, 3) == 3  # just after "one"
    assert transform.place_after_filling(old, new, 4) == 4  # at the start of "two"
    assert transform.place_after_filling(old, new, 8) == 8  # at the start of "three"
    assert transform.place_after_filling(old, new, 13) == 13  # the end
    assert transform.place_after_filling("a  b", "a b", 3) == 2
    assert transform.place_after_filling("a b  ", "a b", 5) == 3  # in whitespace at the end


# -- trailing whitespace -----------------------------------------------------------


def test_trailing_whitespace() -> None:
    text = "one  \n\ttwo\t \n\n   \nthree"
    assert transform.trailing_whitespace(text) == [(3, 5), (10, 12), (14, 17)]
    assert transform.trailing_whitespace("clean\nlines\n") == []
    assert transform.trailing_whitespace("a \n") == []  # a no-break space is not removed

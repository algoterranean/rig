"""Spell checking (doc/TYPING.md 5)."""

from __future__ import annotations

import shutil
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from rig import spell
from rig.spell.hunspell import Dictionary
from rig.testing import running_engine
from rig.testing.headless import HeadlessUI

DATA = Path(__file__).parent / "data" / "dictionaries"

# -- the reader of dictionaries: no engine -----------------------------------------------


@pytest.fixture(scope="module")
def words() -> Dictionary:
    return Dictionary.load(DATA / "xx_TEST.dic")


def test_words_and_their_suffixes(words: Dictionary) -> None:
    right = (
        "the cat cats cat's bus buses city cities city's day days walk walks walked walking "
        "like likes liked liking receive received receiving word words colour colours"
    )
    for word in right.split():
        assert words.check(word), word
    # The condition of a suffix says which words take it.
    for word in "citys buss dayes walkd likeed likeing thes quicks cates xyzzy".split():
        assert not words.check(word), word


def test_prefixes_and_a_suffix_on_a_suffix(words: Dictionary) -> None:
    for word in "unhappy unlike unliked unliking reread careful carefully cared".split():
        assert words.check(word), word
    # `walk` does not take un-, `re-` goes with no suffix, and -ly only after -ful.
    for word in "unwalk unwalked rereading rereads carely happyful uncat".split():
        assert not words.check(word), word


def test_capitals(words: Dictionary) -> None:
    for word in "The THE Cats CATS Paris PARIS Paris's iPhone iPhones Don't".split():
        assert words.check(word), word
    for word in "paris Iphone tHe".split():
        assert not words.check(word), word
    # A word that is marked to keep its case is right only as it is written.
    assert words.check("kept") and not words.check("Kept") and not words.check("KEPT")


def test_what_a_flag_can_forbid(words: Dictionary) -> None:
    assert not words.check("color")  # in the list, and forbidden
    assert not words.check("pseudo") and words.check("pseudos")  # only with an affix
    assert words.check("don’t")  # the typographic apostrophe is read as the plain one
    assert words.check("")


def test_suggestions(words: Dictionary) -> None:
    assert words.suggest("teh")[0] == "the"  # two letters swapped
    assert words.suggest("recieve")[0] == "receive"  # from the table of usual mistakes
    assert words.suggest("fone")[0] == "phone"
    assert "word" in words.suggest("wrod") and "word" in words.suggest("wod")
    assert "cat" in words.suggest("caat") and "cat" in words.suggest("cut")
    assert "the cat" in words.suggest("thecat")
    assert words.suggest("Teh")[0] == "The" and words.suggest("TEH")[0] == "THE"
    assert words.suggest("pariz") == [] and words.suggest("Pariz") == ["Paris"]
    # A word that is right and is never offered.
    assert words.check("damn") and "damn" not in words.suggest("damm")
    assert words.suggest("qqqqqq") == []
    assert len(words.suggest("ca", limit=3)) <= 3


def test_the_other_ways_of_writing_flags() -> None:
    long = Dictionary(
        "2\nfoo/AaBb\nbar/Bb\n", "FLAG long\nSFX Aa Y 1\nSFX Aa 0 s .\nSFX Bb Y 1\nSFX Bb 0 ed .\n"
    )
    assert long.check("foos") and long.check("fooed") and long.check("bared")
    assert not long.check("bars")
    numbers = Dictionary(
        "1\nfoo/101,7\n", "FLAG num\nSFX 101 Y 1\nSFX 101 0 s .\nSFX 7 Y 1\nSFX 7 0 ed .\n"
    )
    assert numbers.check("foos") and numbers.check("fooed") and not numbers.check("fooing")
    # Sets of flags that are given numbers, and words that name a set.
    aliased = Dictionary(
        "2\nfoo/1\nbar/2\n", "AF 2\nAF A\nAF AB\nSFX A Y 1\nSFX A 0 s .\nSFX B Y 1\nSFX B 0 ed .\n"
    )
    assert aliased.check("foos") and not aliased.check("fooed") and aliased.check("bared")
    # With no file of affixes, the words are the list.
    assert Dictionary("word\nother\n").check("other")


def test_a_dictionary_in_another_encoding(tmp_path: Path) -> None:
    (tmp_path / "fr.aff").write_bytes("SET ISO8859-1\nSFX S Y 1\nSFX S 0 s .\n".encode("latin-1"))
    (tmp_path / "fr.dic").write_bytes("1\ncafé/S\n".encode("latin-1"))
    french = Dictionary.load(tmp_path / "fr.dic")
    assert french.check("café") and french.check("cafés") and not french.check("cafe")


# -- which words are checked: no engine --------------------------------------------------


def checked(text: str) -> list[str]:
    return [word for _, _, word in spell.words(text)]


def test_the_words_of_a_piece_of_text() -> None:
    assert spell.words("A cat, the 'quoted' one.") == [
        (2, 5, "cat"),
        (7, 10, "the"),
        (12, 18, "quoted"),
        (20, 23, "one"),
    ]
    assert checked("don't it’s the cats' toys") == ["don't", "it’s", "the", "cats", "toys"]
    assert checked("naïve café über") == ["naïve", "café", "über"]
    assert checked("well-known and re-read") == ["well", "known", "and", "re", "read"]


def test_what_is_not_a_word_of_the_language() -> None:
    # Names as code writes them, and words with digits.
    assert checked("camelCase snake_case HeadlessUI HTTP utf8 x86 v2 __init__ iPhone") == []
    # Paths, addresses and what is like them.
    assert checked("see notes.txt in /usr/share/dict or C:\\temp\\file") == ["see", "in", "or"]
    assert checked("at https://example.com/path and mail user@host.org now") == [
        "at", "and", "mail", "now",
    ]  # fmt: skip
    # Escapes, formats, options, calls, and assignments.
    assert checked("a\\nb %s {name} $HOME &amp; #tag <div> key=value call(arg)") == ["arg"]
    assert checked("run --verbose -q fast") == ["run", "fast"]
    # Code between backquotes.
    assert checked("the `valu` of ``some code`` here") == ["the", "of", "here"]


def test_finding_a_dictionary(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RIG_CONFIG_DIR", str(tmp_path / "config"))
    monkeypatch.setattr(Path, "home", lambda: tmp_path / "home")
    assert spell.find("xx_TEST", str(DATA)) == DATA / "xx_TEST.dic"
    assert spell.find("xx-TEST", str(DATA)) == DATA / "xx_TEST.dic"
    assert spell.find("xx", str(DATA)) == DATA / "xx_TEST.dic"  # a language with no country
    assert spell.find("zz_NONE", str(DATA)) is None
    # The name becomes the name of a file, and is nothing but a name.
    assert spell.find("../dictionaries/xx_TEST", str(DATA)) is None
    assert spell.find("", str(DATA)) is None
    # The configuration directory is looked in, and a list with no affixes is not one.
    mine = tmp_path / "config" / "dictionaries"
    mine.mkdir(parents=True)
    (mine / "qq_QQ.dic").write_text("1\nword\n")
    assert spell.find("qq_QQ") is None
    (mine / "qq_QQ.aff").write_text("SET UTF-8\n")
    assert spell.find("qq_QQ") == mine / "qq_QQ.dic"


def test_words_that_were_added(tmp_path: Path, words: Dictionary) -> None:
    file = tmp_path / "deep" / "dictionary.txt"
    assert spell.read_words(file) == set()
    spell.add_word(file, "frobnicate")
    spell.add_word(file, "Rig")
    spell.add_word(file, "frobnicate")  # there already
    assert file.read_text() == "frobnicate\nRig\n"
    speller = spell.Speller(words, spell.read_words(file))
    # Right as it was written, with a capital first, and all in capitals.
    for word in "frobnicate Frobnicate FROBNICATE Rig RIG the".split():
        assert speller.check(word), word
    assert not speller.check("rig") and not speller.check("frobnicat")
    assert speller.suggest("teh")[0] == "the"
    # A word in letters that the dictionary has no word in is not its to judge.
    assert not words.check("слово") and not words.knows("слово") and words.knows("Xyzzy")
    assert speller.check("слово") and speller.check("日本語") and not speller.check("xyzzy")
    # With no dictionary nothing is wrong, and nothing is offered.
    assert spell.Speller(None).check("xyzzy") and spell.Speller(None).suggest("xyzzy") == []


# -- in a running engine -----------------------------------------------------------------


@pytest.fixture(scope="module")
def engine() -> Iterator[Path]:
    with running_engine() as path:
        shutil.copytree(DATA, path.parent / "config" / "dictionaries")
        yield path


def value(ui: HeadlessUI, expr: str) -> Any:
    return eval(ui.client.eval(expr))  # noqa: S307 - a repr from our own engine


def start(ui: HeadlessUI, path: Path, text: str, *, mode: bool = True) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    ui.eval(f"_w = ed.frames[{ui.frame_id}].window")
    ui.open(path)
    ui.eval("_b = _w.buffer; _w.selections.set([(len(_b), len(_b))])")
    if mode:
        ui.call("spell_mode")
        settle(ui)


@pytest.fixture
def ui(engine: Path) -> Iterator[HeadlessUI]:
    with HeadlessUI(engine, rows=20, cols=70) as session:
        session.eval(
            "import rig.std.spell as _sp\n"
            "ed.options.spell_language = 'xx_TEST'\n"
            "ed.options.spell_check = False"
        )
        yield session
        session.eval(
            "[ed.buffers.kill(b) for b in list(ed.buffers) if b.file is not None]; "
            f"ed.frames[{session.frame_id}].window.show(ed.buffers.get('*scratch*'))"
        )
        session.client.notify("ui.detach")


def settle(ui: HeadlessUI, timeout: float = 5.0) -> None:
    """Wait until the check that runs after a pause has run, and has no more to do."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        ui.idle()
        waiting = "_sp._timer[0] is not None or any(s.pending for s in _sp._states())"
        if not value(ui, waiting):
            ui.idle()
            return
        time.sleep(0.05)
    raise TimeoutError("the spell check did not finish")


def marked(ui: HeadlessUI) -> list[str]:
    """The words that are marked as misspelled, in order."""
    return value(ui, "[_b[s.start:s.end] for s in _b.layer('spell')]")


def test_misspelled_words_are_marked_with_the_face(ui: HeadlessUI, tmp_path: Path) -> None:
    start(ui, tmp_path / "notes.txt", "The quik cat is rihgt.\nIt walkd of the citys\n")
    assert marked(ui) == ["quik", "rihgt", "walkd", "citys"]
    assert ui.modeline.rstrip().endswith("(text spell)")
    names = value(ui, "['+'.join(n) for n in ed.faces._names]")
    runs = (ui.view.line(1) or [{}, []])[1]
    assert [(run[1], names[run[2]] if run[2] else "") for run in runs] == [
        ("The ", ""),
        ("quik", "misspelled"),
        (" cat is ", ""),
        ("rihgt", "misspelled"),
        (".", ""),
    ]
    assert value(ui, "ed.faces.attrs(ed.faces.id_for('misspelled'))").get("underline")
    ui.call("spell_mode")  # off: the marks go
    assert marked(ui) == [] and not ui.modeline.rstrip().endswith("spell)")


def test_the_marks_after_an_edit(ui: HeadlessUI, tmp_path: Path) -> None:
    start(ui, tmp_path / "notes.txt", "the quik cat\n")
    assert marked(ui) == ["quik"]
    # Put right: the mark goes at once, without waiting for the check.
    ui.eval("_p = _b.text.index('quik'); _w.selections.set([(_p + 3, _p + 3)])")
    ui.type("c")
    assert marked(ui) == [] and value(ui, "_b.text") == "the quick cat\n"
    settle(ui)
    assert marked(ui) == []
    # A word that is being typed is not marked while the cursor is at its end.
    ui.keys("C-e")
    ui.type(" is wrnog")
    settle(ui)
    assert marked(ui) == []
    # A command that asks about misspelled words has it all the same.
    ui.call("spell.check_buffer")
    assert ui.message == "1 misspelled word" and marked(ui) == ["wrnog"]
    ui.keys("<backspace>")
    ui.type("g")  # typed again: held back again
    settle(ui)
    assert marked(ui) == []
    ui.keys("C-c", "$", "p")
    assert marked(ui) == ["wrnog"] and ui.message.startswith("wrnog")
    ui.keys("C-e", "<backspace>")
    ui.type("g")
    settle(ui)
    assert marked(ui) == []
    # It is once the cursor has left it, or the word has been ended.
    ui.keys("C-a")
    settle(ui)
    assert marked(ui) == ["wrnog"]
    ui.keys("C-e")
    ui.type(" and rihgt ")
    settle(ui)
    assert marked(ui) == ["wrnog", "rihgt"]
    # Undoing brings the mark back with the word.
    ui.eval("_p = _b.text.index('wrnog'); _b.replace(_p, _p + 5, 'wrong')")
    settle(ui)
    assert marked(ui) == ["rihgt"]
    ui.keys("C-/")
    settle(ui)
    assert marked(ui) == ["wrnog", "rihgt"]
    # Lines put in the middle move the marks, and only the new lines are checked.
    ui.eval("_b.insert(0, 'a cta\\n')")
    settle(ui)
    assert marked(ui) == ["cta", "wrnog", "rihgt"]


def test_in_source_code_only_comments_and_strings_are_checked(
    ui: HeadlessUI, tmp_path: Path
) -> None:
    code = (
        "valu = 1  # the quik cat\n"
        'naem = "a wrnog word"\n'
        "def walkd(citys):\n"
        '    """The cta is rihgt."""\n'
        "    return citys  # of `citys`, {citys} and the_citys\n"
    )
    start(ui, tmp_path / "code.py", code)
    assert marked(ui) == ["quik", "wrnog", "cta", "rihgt"]
    assert ui.modeline.rstrip().endswith("(python auto-pair spell)")
    # What is a comment follows the text: a line that becomes one is checked.
    ui.eval("_b.insert(0, '# ')")
    settle(ui)
    assert marked(ui) == ["valu", "quik", "wrnog", "cta", "rihgt"]
    # A quote that is typed makes a string of what follows it on the line.
    ui.eval("_p = _b.text.index('walkd(citys)'); _b.insert(_p + 6, '\"')")
    settle(ui)
    assert "citys" in marked(ui)
    ui.keys("C-/")
    settle(ui)
    assert "citys" not in marked(ui)
    # And with another major mode, all of it is prose.
    ui.eval("_b.set_mode('text')")
    settle(ui)
    assert {"valu", "naem"} <= set(marked(ui))


def test_going_through_the_misspelled_words(ui: HeadlessUI, tmp_path: Path) -> None:
    start(ui, tmp_path / "notes.txt", "the quik cat\nis rihgt of\nthe wrod\n", mode=False)
    ui.keys("C-c", "$", "n")
    assert ui.message.startswith("Spell mode is off in this buffer")
    ui.call("spell_mode")
    ui.eval("_w.selections.set([(0, 0)])")
    at = "_b[_w.cursor.pos:].split()[0]"
    ui.keys("C-c", "$", "n")  # with no wait: what is on the way is checked first
    assert value(ui, at) == "quik" and ui.message == "quik"
    ui.keys("C-c", "$", "n", "C-c", "$", "n")
    assert value(ui, at) == "wrod"
    ui.keys("C-c", "$", "n")
    assert value(ui, at) == "quik" and ui.message == "quik (from the other end of the buffer)"
    ui.keys("C-c", "$", "p")
    assert value(ui, at) == "wrod"
    ui.keys("C-c", "$", "p")
    assert value(ui, at) == "rihgt"
    ui.call("spell.check_buffer")
    assert ui.message == "3 misspelled words"


def test_correcting_a_word(ui: HeadlessUI, tmp_path: Path) -> None:
    start(ui, tmp_path / "notes.txt", "teh quik cat recieve\n")
    ui.eval("_w.selections.set([(1, 1)])")
    ui.keys("M-$")
    assert ui.prompt is not None and ui.prompt.startswith("Replace teh with: ")
    assert ui.candidates()[0] == "the"
    ui.keys("<return>")  # the first suggestion is the one that Return takes
    assert value(ui, "_b.text") == "the quik cat recieve\n"
    assert value(ui, "_w.cursor.pos") == 3
    # Another may be typed, and need not be a suggestion.
    ui.keys("C-c", "$", "n", "M-$")
    ui.type("quick\n")
    assert value(ui, "_b.text") == "the quick cat recieve\n"
    # Given the word, the command asks nothing.
    ui.keys("C-e")
    ui.call("spell.correct", "receive")
    assert value(ui, "_b.text") == "the quick cat receive\n"
    settle(ui)
    assert marked(ui) == []
    ui.keys("C-a", "M-$")
    assert ui.message == "the is spelled as the dictionary has it" and ui.prompt is None
    ui.keys("C-e", "<return>", "M-$")
    assert ui.message == "No word at the cursor"


def test_adding_a_word_to_ones_own_dictionary_and_to_the_projects(
    ui: HeadlessUI, engine: Path, tmp_path: Path
) -> None:
    root = tmp_path / "proj"
    (root / ".rig").mkdir(parents=True)
    (root / ".rig" / "settings.toml").write_text("")
    start(ui, root / "notes.txt", "frobnicate the Blarg and blarg\n")
    assert marked(ui) == ["frobnicate", "Blarg", "blarg"]
    ui.eval("_w.selections.set([(3, 3)])")
    ui.keys("C-c", "$", "a")
    own = engine.parent / "config" / "dictionary.txt"
    try:
        assert own.read_text() == "frobnicate\n" and ui.message.startswith("frobnicate is in ")
        assert marked(ui) == ["Blarg", "blarg"]
        ui.keys("C-c", "$", "n", "C-c", "$", "A")
        assert (root / ".rig" / "dictionary.txt").read_text() == "Blarg\n"
        assert marked(ui) == ["blarg"]  # as it was written, and not in small letters
        # The project's words are the project's: another file does not have them.
        start(ui, tmp_path / "other.txt", "frobnicate the Blarg\n")
        assert marked(ui) == ["Blarg"]
        ui.keys("C-a", "C-c", "$", "A")
        assert "Blarg" in marked(ui)
    finally:
        own.unlink(missing_ok=True)
        ui.eval("_sp.reset()")


def test_the_options(ui: HeadlessUI, tmp_path: Path) -> None:
    # With `spell_check` on, a file that is opened has the mode.
    ui.eval("ed.options.spell_check = True")
    start(ui, tmp_path / "one.txt", "a wrnog word\n", mode=False)
    settle(ui)
    assert marked(ui) == ["wrnog"]
    # A project may set it for its files.
    ui.eval("ed.options.spell_check = False")
    assert "spell" not in value(ui, "[m.name for m in _b.minor_modes]")
    root = tmp_path / "proj"
    (root / ".rig").mkdir(parents=True)
    (root / ".rig" / "settings.toml").write_text("[options]\nspell_check = true\n")
    start(ui, root / "two.txt", "a wrnog word\n", mode=False)
    settle(ui)
    assert marked(ui) == ["wrnog"]
    # The name of a language is a name: it cannot say where a file is.
    with pytest.raises(Exception, match="not a valid value for option spell_language"):
        ui.client.eval("setattr(_b.options, 'spell_language', '../xx_TEST')")
    # A language with no dictionary: the mode says so and marks nothing.
    ui.eval("_b.options.spell_language = 'zz_NONE'")
    settle(ui)
    assert marked(ui) == []
    assert "no dictionary" in ui.modeline
    assert any("No dictionary for zz_NONE" in m for m in value(ui, "ed.messages[-6:]"))
    ui.keys("C-c", "$", "n")
    assert ui.message == "There is no dictionary for zz_NONE"
    ui.eval("_b.options.unset('spell_language'); _sp.reset()")
    settle(ui)
    assert marked(ui) == ["wrnog"]


def test_a_long_buffer_is_checked_in_view_first_and_then_the_rest(
    ui: HeadlessUI, tmp_path: Path
) -> None:
    lines = "the cat is rihgt of the day\n" * 3000
    start(ui, tmp_path / "long.txt", lines, mode=False)
    ui.eval("_w.selections.set([(0, 0)])")
    ui.idle()
    ui.eval("_sp.SLICE = 0.0005")  # short turns, so that there are many of them
    try:
        # One turn, with the next one held back: the lines in view are done,
        # with a little of what follows them, and the rest is still to do.
        ui.eval(
            "_kick = _sp._kick\n_sp._kick = lambda delay=0: None\n"
            "_b.enable_minor(_sp.SpellMode)\n_sp._run()\n"
            "_first = (len(_b.layer('spell')), bool(_b.locals['_spell'].pending),"
            " max(s.start for s in _b.layer('spell')))\n"
            "_sp._kick = _kick\n_sp._kick()"
        )
        first = value(ui, "_first")
        assert 20 <= first[0] < 1500 and first[1]
        assert first[2] < value(ui, "_b.line_start(1500)")
        settle(ui, timeout=30)
        assert value(ui, "len(_b.layer('spell'))") == 3000
    finally:
        ui.eval("_sp.SLICE = 0.008")

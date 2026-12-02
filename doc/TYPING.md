# Help with typing: snippets, completion of words, spell checking

Status: built, 2026-12-02 (ALG-39), all three stages. Section 2 holds the
decisions taken. Section 10 says how what was built differs from what is
described before it, and what has and has not been verified.

This describes three things that help while text is typed. A *snippet*
expands a short word into a template with places to fill in. `complete_word`
finishes the word before the cursor from text that is already open. Spell
mode marks the words that a dictionary does not have. It assumes ENGINE.md
(4.3, 5.3, 5.4, 5.7, 7.2, 7.3) and FRONTEND.md (5.6).

## 1. What is there already

- A view has several selections, and a command that takes `sel: Selection`
  runs once for each (`rig/selection.py`).
- `self_insert` calls `pair_insert` before it inserts, which is how the
  auto-pair mode takes a typed character (`rig/std/structure.py`).
- `rig/completion.py` has `Candidate`, `Completer` and `matches`. Only
  prompts use them.
- The protocol has `popup_show` with a view, a line and an offset (ENGINE
  4.3). The engine sends it only for the candidates of a prompt, and the
  Electron frontend draws it only under the prompt.
- The keymaps of a buffer's minor modes are asked before those of its major
  mode (`Dispatcher.active_keymaps`).
- A span can carry a face, and a marker moves with the text.
- `M-/` runs `redo`.

## 2. Decisions taken

| # | Decision | Reason |
|---|---|---|
| T1 | A snippet's body is written in the syntax of VS Code and LSP: `$1`, `${1:default}`, `${1\|a,b\|}`, `$0`, `$NAME` and `${NAME/regex/format/flags}`. | A language server sends this syntax in its completions, so the parser that serves the user's snippets will serve those too. Existing snippet files can be used. |
| T2 | A linked stop is several selections. When the stop is reached, every copy of it is selected, and typing changes them all. | The ticket's suggestion. Every editing command then works on a linked stop with no code of its own, and one undo step restores all the copies. |
| T3 | An abbreviation is a snippet with `auto = true`. It expands when a character that is not part of a word is typed after its trigger. Its stops are filled with their defaults and are not visited. | One list, one file format and one parser serve both. A template that starts a tour of stops while the user is typing prose would take the next TAB away from them. |
| T4 | A project's snippet files are data, like its settings file. A snippet from a project is never automatic, and it may not use a transform. | `.rig/settings.toml` is read without asking because it can only set options. A project that could rewrite words as they are typed could do more than that. A transform runs a regular expression, and one that is written to can keep the engine busy for ever. |
| T5 | TAB is chosen by the order of the keymaps, and no command decides among the three uses. A popup that takes TAB comes first, then the snippet that is being filled in, then the mode's own binding, which expands a trigger before the cursor and otherwise does what it did before. | The order of keymaps is the mechanism that the engine already has (ENGINE 7.2). Each use is on only while it applies, so the rule is the same in every mode. |
| T6 | `complete_word` puts its candidate in the text at once, and repeating it puts the next one in its place. The popup shows the list and where the user is in it. Nothing has to be accepted. | This is `dabbrev-expand`, which the ticket names. The key can be pressed without looking at the list. TAB keeps its meaning while the popup is open, which matters inside a snippet. |
| T7 | `complete_word` is on `C-M-/`, and on `C-M-_` for a terminal that sends `C-/` as `C-_`. `M-/` stays `redo`. | `C-/` is undo and `M-/` is redo, so the key joins a family that the hand has. Emacs binds `C-M-/` to `dabbrev-completion`. A binding that exists is not taken from the user. |
| T8 | Dictionaries are Hunspell files (`xx_YY.dic` and `xx_YY.aff`), read by a reader written in Python that is part of the engine. | The engine has no required dependency with a C extension (ENGINE 15). Hunspell's format is the one that dictionaries for nearly every language are published in. The check is the same on Linux, macOS and Windows, and the tests need no program to be installed. |
| T9 | Rig does not ship a dictionary in this change. It looks for one in its configuration directory and in the places where a system keeps them. | A dictionary is a large file under another licence. Whether to ship `en_US` in the wheel is the user's decision (section 9). |
| T10 | In a `ProgMode` buffer only comments and strings are checked. Words with digits, with an underscore or with a capital inside them are never checked. | A name in code is not a word of the language. `HeadlessUI` and `utf8` are right as they are. |
| T11 | The user's own words are in `dictionary.txt` in the configuration directory, and a project's are in `.rig/dictionary.txt`. Each is plain text with one word on a line. | The project's file can be committed, so the names that a project uses are right for everyone who works on it. |

## 3. Snippets

### 3.1 What a snippet is

A snippet has a name, a trigger, the modes that it belongs to, a description
and a body. It may be automatic (T3).

```python
@dataclass(frozen=True)
class Snippet:
    name: str
    body: str
    trigger: str = ""  # empty: only `snippet.insert` reaches it
    modes: tuple[str, ...] = ()  # empty: every mode
    description: str = ""
    auto: bool = False
    source: str = ""  # the file or module that it came from
```

A snippet belongs to a buffer when it names no mode, or when it names the
buffer's major mode or a mode that the major mode is derived from. A snippet
for `prog` is therefore available in every language.

### 3.2 The body

The body is parsed into a tree by `rig.snippets.body.parse`. The parser accepts
the whole of the grammar in the LSP specification.

| Written | Meaning |
|---|---|
| `$1`, `${1}` | A stop. The cursor visits the stops in the order of their numbers. |
| `${1:text}` | A stop with default text, which is selected when the stop is reached. The text may hold further stops. |
| `${1\|one,two\|}` | A stop with choices. The first is the default. |
| `$0` | The final stop: where the cursor is left. Reaching it ends the snippet. A body without one ends after its last character. |
| `$NAME`, `${NAME:text}` | A variable. One with no value gives its default text. A name that is not known becomes a stop with the name as its text, as in VS Code. |
| `${NAME/regex/format/flags}` | A variable, changed by a regular expression. |
| `\$`, `\}`, `\\` | The character itself. |

A stop that is written more than once is *linked*: its copies hold the same
text (T2). The copy that has default text gives it to the others.

The variables are `TM_SELECTED_TEXT`, `TM_CURRENT_LINE`, `TM_CURRENT_WORD`,
`TM_LINE_INDEX`, `TM_LINE_NUMBER`, `TM_FILENAME`, `TM_FILENAME_BASE`,
`TM_DIRECTORY`, `TM_FILEPATH`, `CLIPBOARD`, `CURRENT_YEAR`,
`CURRENT_YEAR_SHORT`, `CURRENT_MONTH`, `CURRENT_DATE`, `CURRENT_HOUR`,
`CURRENT_MINUTE`, `CURRENT_SECOND`, `LINE_COMMENT`, `BLOCK_COMMENT_START` and
`BLOCK_COMMENT_END`. No variable reads the environment or runs anything.

The regular expression of a transform is given to Python's `re`, which
differs from JavaScript's in a few places. The format may use `$1`, `${1}`,
`${1:/upcase}`, `${1:/downcase}`, `${1:/capitalize}`, `${1:+if}`, `${1:-else}`
and `${1:?if:else}`. A transform on a stop is parsed and has no effect: the
copies of a linked stop are selections, and hold the same text.

### 3.3 Putting a body in the text

`render(tree, indent, unit, variables)` is a pure function. It returns the
text to insert and the places of the stops within it.

- **Indentation.** Every line of the body after the first is given the
  leading whitespace of the line that the snippet is put on. Each tab at the
  start of a line of the body becomes one level of indentation, which is a
  tab or `tab_width` spaces as the buffer's options say.
- **Stops.** Each copy of a stop is an offset and a length in the text that
  is returned, so the places are right whatever the indentation added.

The text is inserted in one change, which is one undo step.

### 3.4 Filling in the stops

A snippet that is being filled in is a *session*. It belongs to one view,
and it holds two markers for each copy of each stop and two for the whole
body. While a view has a session its buffer has the minor mode `snippet`,
whose keymap binds:

| Key | Command |
|---|---|
| `<tab>` | `snippet.next_stop` |
| `S-<tab>` | `snippet.previous_stop` |
| `<escape>` | `snippet.leave` |

Reaching a stop selects every copy of it. The copy that came first in the
body is the primary selection.

A copy of a stop must grow when text is typed at its edge, and a copy of
another stop that touches it must not. The markers of the copies that are
selected are therefore set to take in text inserted at either edge, the
markers of copies before them are set to stay, and the markers of copies
after them are set to move along.

A stop inside the default text of another is dropped when that text is
changed, since it is no longer in the buffer.

The session ends when:

- the final stop is reached;
- a command ends with the primary cursor outside the body, or with another
  view focused;
- `<escape>` or `C-g` is pressed;
- the body has been removed, as when the expansion is undone.

A snippet may be expanded inside a stop of another. The sessions are a
stack: the inner one ends at its final stop and the outer one goes on.

A snippet is filled in at one cursor. With several cursors,
`snippet.expand` and `snippet.insert` refuse.

### 3.5 How TAB chooses (T5)

The keymaps are asked in this order, and the first that binds TAB has it.

1. **A popup that takes TAB.** The popup of `complete_word` does not (T6). A
   popup that inserts nothing until it is asked, which ALG-42 needs, gives a
   keymap with TAB and Return in it when it opens (section 4.3).
2. **The snippet that is being filled in.** TAB goes to the next stop.
3. **The mode's binding.** This is `indent_line` in a `ProgMode` buffer and
   `self_insert_tab` elsewhere. With one empty selection and
   `tab_expands_snippets` on, each first tries `snippet.expand`. When no
   trigger is before the cursor they do what they did before. They also do
   so when a word follows the cursor on its line: TAB with the cursor after
   the `for` of a line that is already written indents the line.

A mode that binds TAB to something else has no expansion on TAB. Its users
have `snippet.expand` on `C-c s e`.

### 3.6 Abbreviations (T3)

`self_insert` already asks `pair_insert` whether a typed character is half
of a pair. Before that it now asks `snippets.abbreviate`. When the character
is not part of a word, and the word before the cursor is the trigger of an
automatic snippet for this buffer, the trigger is replaced by the body with
its stops filled in. The character is then inserted as usual, so auto-pair
sees it after the expansion.

The expansion and the character are one undo step. `auto_snippets` turns
this off.

### 3.7 Where snippets come from

A later source in this list replaces a snippet of the same name and mode
from an earlier one.

1. **The standard set** is `rig/snippets/standard/*.toml` in the package. This change
   adds `python.toml`.
2. **An extension** calls `rig.snippets.add(Snippet(...))`. What it adds is
   removed when the extension is unloaded, as its commands are.
3. **The user's files** are `snippets/*.toml` and `snippets/*.json` in the
   configuration directory.
4. **A project's files** are `.rig/snippets/*.toml` and `*.json` under the
   project's root. They apply to buffers whose file is in the project.

In a TOML file each table is a snippet, and the name of the file is the mode
(`python.toml`, `prog.toml`). `all.toml` is for every mode.

```toml
[def]
trigger = "def"
description = "A function"
body = """
def ${1:name}(${2}):
	${0:pass}
"""

[teh]
trigger = "teh"
auto = true
body = "the"
```

`body` is a string or a list of lines. `modes = ["python", "text"]` in a
table overrides the name of the file.

A JSON file is one that VS Code would read: an object from names to objects
with `prefix`, `body` and `description`, and `scope` for the modes. Line
comments and trailing commas are accepted.

Files are read when they are first needed. They are read again when one of
them is saved from Rig, and by `snippet.reload`. A file that cannot be read,
and a table that is not a snippet, is reported once in a message and
skipped.

### 3.8 Commands, keys and options

| Command | Key | What it does |
|---|---|---|
| `snippet.insert` | `C-c s i` | Asks for a snippet of this buffer by name and inserts it. The selection, if there is one, is replaced and is `TM_SELECTED_TEXT`. |
| `snippet.expand` | `C-c s e`, and TAB (3.5) | Expands the trigger before the cursor. |
| `snippet.next_stop` | `<tab>` in a session | Goes to the next stop. |
| `snippet.previous_stop` | `S-<tab>` in a session | Goes to the stop before. |
| `snippet.leave` | `<escape>` in a session | Ends the session and leaves the text. |
| `snippet.reload` | | Reads the files again. |

| Option | Default | Meaning |
|---|---|---|
| `tab_expands_snippets` | true | TAB expands a trigger before the cursor. A project may set it. |
| `auto_snippets` | true | Automatic snippets expand as they are typed. A project may set it. |

## 4. Completion of words from open text

### 4.1 The candidates

`complete_word` takes the word characters before the cursor as the prefix.
What is a word character is the buffer's syntax table's business.

`rig.words.candidates(prefix, text, pos, others)` is a pure function that
gives the candidates in order.

1. The words of this buffer that begin with the prefix come first, ordered
   by how far the nearest use of each is from the cursor. Of two that are
   equally far, the one before the cursor is first.
2. The words of the other buffers follow, in the order in which they are
   first met. The buffers are those shown in the frame's windows, then the
   rest of the project's.

A word is offered once. The prefix itself is not offered, and neither is the
word that the cursor is in. A prefix with a capital in it matches by case;
one without matches whatever the case. A word is inserted as it was found.

At most a million characters of a buffer are read, around the cursor in this
one and from the start in the others, and at most four million in all.

### 4.2 Repeating

The first press puts the first candidate in place of the prefix and opens
the popup. Each press after it puts the next candidate in place of the last.
After the last candidate the prefix is put back, and the next press starts
again. `<down>` and `C-n` in the popup are the same as another press. `<up>`
and `C-p` go the other way. `<escape>` and `C-g` put the prefix back and
close the popup.

Any other command closes the popup and leaves the word. The key that ran it
does what it always does.

With several cursors the candidates are those of the primary cursor. Every
cursor that has the same prefix before it is completed in the same way, so a
linked stop of a snippet is completed in all its copies.

### 4.3 The popup in a buffer

A frame may have one popup of its own, beside the one that a prompt has.

```python
frame.show_popup(view, pos, items, selected=0, keymap=None, on_close=None)
frame.hide_popup()
```

`items` are `Candidate`s. `pos` is where the popup is anchored: for
`complete_word`, the start of the word. While the popup is shown and its
view is focused, `keymap` is asked for a key before every other keymap but a
transient one (T5). The popup is hidden when its view loses the focus or
shows another buffer.

The protocol does not change. `popup_show` already carries a view, a line
and an offset. A frontend draws a popup whose view is a prompt under the
prompt, as before, and any other popup at its position in that view.

- **Electron.** The list is the element that the prompt's popup uses, placed
  under the line of the position and flipped above it when there is no room
  below (FRONTEND 5.6).
- **Terminal.** The rows are drawn under the cursor's row, or above it when
  there is no room.

## 5. Spell checking

### 5.1 The mode

`spell` is a minor mode. While it is on, each word that the dictionary does
not have carries a span with the face `misspelled` in the layer `spell`. The
face is an underline in the theme's `error` colour.

| Option | Default | Meaning |
|---|---|---|
| `spell_check` | false | Turn the mode on in every buffer of a file. A project may set it, for all its files or for one mode. |
| `spell_language` | `en_US` | The dictionary. A project may set it. It is letters, digits, `_` and `-` only, since it becomes the name of a file. |
| `spell_dictionaries` | empty | A further directory to look for dictionaries in. |

### 5.2 What is checked (T10)

`rig.spell.words(text)` is a pure function that gives the words to check in
a piece of text, each with its place. A word is a run of letters, which may
have apostrophes inside it. These are left out:

- a word of one letter;
- a word that touches a digit or an underscore, and one with a capital after
  a small letter (`camelCase`);
- a word all in capitals;
- a word that is part of an address, a path or an escape: one that follows
  `\`, `/`, `@`, `#`, `$`, `%`, `&`, `{`, `<`, `=`, `.` or `-` with no space
  between, or that is followed by `/`, `@`, `(`, `=`, `://`, or a full stop
  and a letter.

A word in letters that the dictionary has no word in is not marked. An
English dictionary has nothing to say about a word in Cyrillic.

In a buffer whose mode is derived from `ProgMode`, the text that is checked
is the comments and strings that the scanner finds on each line (ENGINE
5.9). In any other buffer it is every line.

### 5.3 When it is checked

Each buffer with the mode on has a list of ranges that have not been
checked, kept as pairs of markers. Turning the mode on makes the whole
buffer one such range. A change adds the lines that it touched, and at once
removes the marks on the words that it touched, so a word that has just been
put right is not shown as wrong.

The check runs when the user has done nothing for 0.4 seconds. It first
checks the unchecked text on the lines that the buffer's views show. It then
goes on through the rest in pieces of a few milliseconds, and stops as soon
as there is input. The next pause takes it up again.

The word that the cursor is at the end of is not marked while it is the last
thing that was typed. It is checked when the cursor leaves it.

### 5.4 Dictionaries (T8, T9)

`rig.spell.hunspell.Dictionary` reads a `.dic` and an `.aff` file. It
handles what most dictionaries need:

- the encoding (`SET`) and the three ways of writing flags (`FLAG`), with
  flag aliases (`AF`);
- prefixes and suffixes with their conditions, a prefix and a suffix on the
  same word, and a suffix on a suffix;
- `FORBIDDENWORD`, `NEEDAFFIX`, `KEEPCASE`, `NOSUGGEST`, `ICONV`, and for
  suggestions `REP` and `TRY`;
- capitals: a word in the dictionary in small letters is also right with a
  capital first and all in capitals.

It does not build compound words, so a dictionary for German, Dutch, Finnish
or Hungarian marks many words that are right.

A dictionary for a language `xx_YY` is the first `xx_YY.dic` with its `.aff`
in these directories:

1. the directory in `spell_dictionaries`;
2. `dictionaries` in the configuration directory;
3. `~/Library/Spelling` and `/Library/Spelling`;
4. `/usr/share/hunspell`, `/usr/share/myspell` and `/usr/share/myspell/dicts`.

When there is none, the mode stays on and marks nothing. Its note in the
modeline is `no dictionary`, and a message says where the files would be
looked for.

The user's and the project's own words (T11) are added to what the
dictionary accepts. A word in them is right in any case that it is written
in there, and with a capital first.

### 5.5 Corrections

`Dictionary.suggest(word)` gives up to eight words. It tries the pairs in
the `REP` table, then the words that are one change away: two letters
swapped, a letter removed, a letter added, a letter replaced, and the word
split in two. The letters come from `TRY`.

### 5.6 Commands and keys

| Command | Key | What it does |
|---|---|---|
| `spell_mode` | | Turns the mode on or off in this buffer. |
| `spell.next` | `C-c $ n` | Goes to the next misspelled word, checking the text on the way. |
| `spell.previous` | `C-c $ p` | Goes to the one before. |
| `spell.correct` | `M-$` | Asks what to put in place of the misspelled word at the cursor, with the suggestions as candidates. |
| `spell.add_word` | `C-c $ a` | Adds the word to the user's dictionary. |
| `spell.add_word_to_project` | `C-c $ A` | Adds the word to the project's dictionary. |

## 6. Where things are

| File | Holds |
|---|---|
| `rig/snippets/__init__.py` | `Snippet`, the registry and the files. |
| `rig/snippets/body.py` | The parser and `render`. |
| `rig/snippets/standard/*.toml` | The standard set. |
| `rig/std/snippets.py` | The session, the mode, the commands. |
| `rig/words.py` | The candidates of `complete_word`. |
| `rig/std/words.py` | `complete_word` and its popup. |
| `rig/spell/__init__.py` | `words`, where dictionaries are found, the user's and the project's words. |
| `rig/spell/hunspell.py` | The reader of Hunspell dictionaries. |
| `rig/std/spell.py` | The mode, the check, the commands. |
| `rig/window.py`, `rig/dispatch.py` | The frame's own popup and its keymap. |
| `frontend/src/renderer/chrome.ts`, `renderer.ts` | The popup at a position in a view. |

## 7. Stages

The stages do not depend on each other, but for the popup, which stage 2
makes. Each ends in something that can be used.

1. **Snippets.** The parser, `render`, the registry, the files, the session,
   abbreviations and the standard set for Python. *Runnable:* in a Python
   file, type `def`, press TAB, fill in the name, TAB, the arguments, TAB.
2. **Completion of words.** The frame's popup in both frontends,
   `rig.words` and `complete_word`. *Runnable:* type the start of a word
   that is in the buffer and press `C-M-/` twice.
3. **Spell checking.** The reader of dictionaries, `rig.spell.words`, the
   mode and its commands. *Runnable:* with a dictionary in place, turn
   `spell_mode` on in a text file and press `C-c $ n` and `M-$`.

## 8. Verification

- **Unit tests** cover the parser of bodies, the places of stops after
  indentation, transforms, the reading of snippet files, the order of word
  candidates, the words that are checked in a piece of text, and the reader
  of dictionaries against a small dictionary in `tests/data`.
- **Tests against a running engine** cover moving between stops, typing at a
  linked stop and undoing it, the ways of leaving a snippet, abbreviations
  with auto-pair, TAB with and without a trigger, `complete_word` with its
  popup and its repeats, the marks of a misspelled word before and after an
  edit, comments and strings in a Python buffer, and the commands of spell
  mode.
- **The smoke test** covers the popup at the cursor in the Electron
  frontend: that it is shown, where it is, and that it goes.
- `python -m rig.tools.manifest --write` records the new commands, options
  and API.

## 9. Risks and open questions

- **No dictionary is shipped (T9).** On a machine without Hunspell
  dictionaries, which a new macOS is, spell mode marks nothing until the
  user puts one in place. Shipping `en_US` (about 550 KB, under the licence
  of SCOWL, which allows it with its notice) would make the mode work at
  once. This is for the user to decide.
- **Loading a dictionary takes time.** Reading 50 000 entries in Python
  takes about a tenth of a second, on the main thread, the first time a
  language is used. A dictionary several times that size would be noticed.
- **A transform uses Python's regular expressions.** A snippet written for
  VS Code with a pattern that only JavaScript accepts is reported and its
  variable is left as it was.
- **Text in strings is often not prose.** The rules of 5.2 leave out most of
  what is not, and will not leave out all of it.

## 10. As built

All three stages were built as described, with the differences below.

### Snippets

- **Undoing an expansion ends the session.** The session keeps the undo
  step that put the body in, and ends when that step is no longer on the
  path from the root of the undo tree to the present. The design said that
  it ends when the body has been removed. That cannot be seen from the
  text: undoing puts the trigger back where the body was.
- **A session waits while a question is asked.** While a prompt has the
  keyboard the session is neither ended nor moved, so `M-x` and a search
  can be used between two stops.
- **A choice is its first choice.** `${1|a,b|}` is read, and the stop holds
  `a`. The other choices are not offered yet. The popup of stage 2 can show
  them.
- **Mode `snippet` has no command.** It is on only while a session is, and
  the modeline shows it.
- **Classes in `rig/std` have no `__slots__`.** A class with slots cannot be
  patched in place when its module is evaluated again (ENGINE 9.3). Gate D
  found this in the class of a stop's copy.
- **`rig.project.root_of(buffer)`** is new. It gives the directory whose
  `.rig` holds a project's snippets and words: the one that the buffer's
  settings came from, or else the root of its project.

### Completion of words

- **The commands are three:** `complete_word`, `complete_word.previous` and
  `complete_word.cancel`. The presses of one completion are one undo step.
- **`Frame.show_popup` and `Frame.hide_popup`** are as in 4.3, with `keymap`
  and `on_close` given by keyword. The list is a `rig.window.Popup`. Setting
  its `selected` and calling `frame.popup_changed()` moves the highlight.
- **The list's place is sent when the list changes.** Text that is put
  before the place on its line moves the place in the engine, and the
  frontend is not told until the list is next sent. `complete_word` does
  not put text there.
- **The terminal frontend** draws the list as wide as its longest item.

### Spell checking

- **`spell.check_buffer`** is a further command. It checks the whole buffer
  at once and says how many words are marked.
- **`spell_check` set by a project** turns the mode on in the files that are
  opened after the setting is read. A buffer that is open when the setting
  changes keeps the mode as it was.
- **Lines whose look changes are checked again**, as well as lines whose
  text changes. Typing a quote makes what follows it a string, and the
  words of the string are then checked.
- **Text between backquotes is not checked**, and neither is a word that
  follows the hyphens of an option (`--verbose`). These are two more rules
  than 5.2 lists.
- **A name written with a capital inside it is right only as written.** The
  dictionary's `iPhone` is not accepted as `IPHONE`. Words all in capitals
  are not checked in a buffer, so this is seen only by a caller of
  `Dictionary.check`.
- **The face is a plain underline** in the theme's `error` colour. A face
  cannot ask for a wavy line.
- **The dictionary is read on the main thread.** `en_US`, with 49 568
  entries, takes 0.05 seconds. Checking a source file of 1 500 lines takes
  0.08 seconds.

### What the review found

Greptile's review of pull request 11 found five faults. Each is fixed, with
a test that fails without the fix.

- **A body nested very deeply ended the reading of its file with an
  error**, and so stopped typing, since the files are read when a word ends.
  Stops are now read to a depth of 32, and what is deeper is text. A file's
  snippet that is deeper is skipped and reported. An error in reading one
  file no longer stops the reading of the others.
- **A stop whose default text referred to itself (`${1:$1}`) never
  finished.** A stop that is met inside its own default text now has no text
  there.
- **The word that was being typed was missed by the commands.** `spell.next`
  and `spell.check_buffer` now check it like any other.
- **A list stayed when its view was given another buffer.** The frame now
  looks at this on every update, and not only when a list has changed.
- **`complete_word` copied the text of every other buffer** before the limit
  on how much is read was applied. The buffers are now given as they are,
  and only what is looked at is taken from each. A word that the limit cuts
  short is no longer offered.

### Verified

- `tests/test_snippets.py` (35 tests), `tests/test_words.py` (15) and
  `tests/test_spell.py` (19) pass, and so does
  `frontend/test/popupplace.test.ts`.
- The whole suite passes with `-n auto`, but for
  `test_history.py::test_the_histories_are_written_as_they_change`, which
  fails now and then on `main` as well: the test reads the file of histories
  as soon as it exists, and the file can be written between the two entries
  that the test makes.
- Gate D passes but for that test and for
  `test_fifty_installed_extensions_add_no_measurable_startup_time`, which
  measures time and fails when every core is running tests. Both pass when
  they are run alone.
- The latency benchmark is as on `main`: 0.5 ms for a key, at the median.
- The smoke test passes, with one new check: `words.list_at_the_cursor`.
- The reader of dictionaries was tried against LibreOffice's `en_US`, which
  is not in the repository.

### Not verified

- The marks of misspelled words have not been looked at in the Electron
  window. The tests show that the lines sent to a frontend carry the face.
- The terminal frontend's list has not been looked at in a real terminal.
  A test shows the cell that it is drawn under.
- Dictionaries other than `en_US` and the one of the tests have not been
  read.

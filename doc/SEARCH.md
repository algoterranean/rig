# Search everything: one field for finding and doing

Status: built (ALG-19). Section 9 says what was built and what was not.
Searching text (the search box's switches, replacing, a project's files) is
sections 10 and 11 (ALG-33).

The ticket: the field in the meta bar ran `M-x`. It is to be a global
"apropos" instead: type a few letters, and open, run or view a project, a
file of the project, a buffer, a command, a variable, a setting, a piece of
help, what belongs to the buffer's mode, or a key binding. Results that
were used recently or often come first.

## 1. What is there already

- A prompt with candidates under it (ENGINE 7.5): `Minibuffer` with a
  `Completer`. A candidate has a text, an annotation and a value. `M-x`,
  `buffers.switch`, `project.switch` and `files.find` are each one prompt
  over one kind of thing.
- Help: `describe_command`, `describe_option`, `describe_key`, and
  `apropos`, which lists what matches a regular expression in a buffer.
- The settings view (`doc/SETTINGS.md`), which has a search of its own.
- A prompt's history is the texts typed, for the session. Nothing records
  what was chosen, or how often.

## 2. Decisions

| # | Decision | Reason |
|---|---|---|
| S1 | One command, `apropos.search`, opens a prompt labelled `Search: `. The field in the meta bar runs it, and so does `s-p`. `M-x` stays as it is. | The ticket asks for the field to change. `M-x` is in people's fingers, and is a narrower thing: commands only. |
| S2 | The engine finds, ranks and acts. A frontend shows the prompt and its candidates as it shows any. | Every frontend gets it, the terminal's included, with no new protocol. |
| S3 | A result is an **item**: a kind, an identity, a text to match and show, a note, and what choosing it does. Each kind has a **source** that lists its items. | New kinds are a source more, and an extension can add one. |
| S4 | With nothing typed, the list is what was used, most used and most recent first, then the projects and the buffers. | An empty field is a way back to what one was doing. |
| S5 | A first character narrows the search to one kind (section 4). Help and key bindings are found only so, or by a query that can only mean them. | Every command has help and most have a key: listed three times each, nothing else would be seen. |
| S6 | Order: an exact match; then what has been used, by how much and how lately; then how well the text matches; then the kind; then the shorter text. | The ticket: used results are higher. An exact match is what was typed, and outranks habit. |
| S7 | Use is counted for each item, and decays: a use is worth half after 14 days. Kept in `apropos.json` in the data directory, at most 2,000 items. | "Recently or most often" is one number so, and an old habit fades. |
| S8 | A thing is listed once, as the kind nearest the buffer among the kinds that were asked for: a visited file as its buffer; a command as the mode's before a command; an option as local, then the mode's, then a setting. A kind that was not asked for hides nothing: `=` lists a mode's option as a setting. Use is counted against the thing, whichever kind listed it. | Fewer lines to read for the same things, and nothing lost by narrowing. |

## 3. The kinds

| Kind | The items | Choosing one |
|---|---|---|
| project | Every project in the list. | Shows it. |
| buffer | Every buffer, with its project where that is not the one on show. | Shows it. |
| file | The files of the project on show: what git lists there (tracked, and new but not ignored), or with no repository, what is under the root, less hidden directories and those nobody means (`node_modules`, `__pycache__`, `.venv`). At most 20,000. | Visits it. |
| bookmark | Every bookmark (ENGINE 7.6), with its file and line. | Goes to it, visiting the file. |
| command | Every command, with its key and its summary. | Runs it. |
| mode | The commands and the options that the buffer's modes define: its major mode's, its minor modes', the global ones'. | A command is run. An option is shown as a setting is. |
| setting | Every option, with its value here. | Opens the settings view with that setting found, in a frontend that has the view; shows the option's help in one that has not. |
| local | What is this buffer's own: each option whose value here comes from the buffer, its mode or its project, and each of the buffer's local variables that is not private (a name with no `_` before it). The line says the value, and where it comes from. | An option is shown as a setting is. A variable is shown in the help buffer, with its value. |
| help | The documentation of every command and option. | Shows it in the help buffer. |
| key | Every key sequence bound where the cursor is, with the command it runs. | Runs the command. |
| symbol | The symbols of the buffer that the search is about (ENGINE 5.9): its functions, classes and headings, each with its kind and its line. Listed in the order of the text until something is typed. | Puts the cursor on the symbol's name, leaving an entry in the jump list. |

"Global variables" in the ticket are the options: this editor has no other
kind of variable that is meant to be set. "Buffer-local variables" are the
options a buffer overrides and its `locals`.

## 4. Narrowing to a kind

| Typed first | Searches |
|---|---|
| `>` | commands, and the mode's |
| `@` | projects |
| `/` | files |
| `#` | buffers |
| `=` | settings, and what is local to the buffer |
| `?` | help |
| `^` | key bindings |
| `$` | the buffer's symbols |

Without one, every kind is searched but help, keys and symbols.
`symbol.search` (`M-g i`, `s-O`) opens the search with `$` typed already.
A symbol that is chosen is not counted as a use (section 6): its place in
the list is its place in the text. No character narrows
the search to bookmarks: `bookmark.jump` lists them alone. A key binding is
also found by a query that is written as a key is: one with a modifier and
a hyphen (`C-x`, `M-`, `s-p`) or that starts with `<`.

## 5. Matching and order

A query is words. An item matches when every word is in its text, whatever
the case. How well, best first:

1. the text is the query;
2. the text starts with it;
3. every word starts a part of the text (after a space or one of `. _ - /`);
4. every word is somewhere in the text;
5. every word is in the text and the note together (a command's summary, an
   option's documentation).

The order of the list is S6: exact; used; quality; kind (project, buffer,
file, mode, command, local, setting, help, key); length; alphabet. Fifty
are shown.

## 6. Use

- Choosing an item counts as a use of it. The count is a score: each use
  adds 1, and the score halves every 14 days.
- An item is known by its kind and its identity: a command's name, a
  file's full path, a project's root, a buffer's name.
- The scores are read when the editor starts and written when an item is
  chosen. A file that cannot be read is passed over; one that cannot be
  written is said once.
- `apropos.forget` empties them.

## 7. Protocol

None is new. The prompt is a prompt, and a candidate's annotation is its
kind and its note. The `settings` event gains `find`: the name of a setting
for the view to search for when it opens (an addition; `doc/SETTINGS.md`).

## 8. Stages

1. The engine: items, sources, order, use, the command.
2. The Electron frontend: the field in the meta bar, and the settings view
   finding a setting.

## 9. What was built

Built as above, with these details.

- **The symbols of the buffer (ALG-38)** are a kind that only `$` searches.
  `Item` has a `position`, which orders things that match equally well, so
  that the symbols are in the order of the text until something is typed.
  Choosing one calls `outline.go_to` and is not counted as a use.
  `symbol.search` is `apropos.search` with `$` typed. The source and the
  jump are in `rig/outline.py`; `tests/test_apropos.py` has four tests.

- **Where things are.** `rig/apropos.py`: items, sources, matching,
  order, use. `rig/std/apropos.py`: the commands `apropos.search` and
  `apropos.forget`, and what choosing an item does. Electron: the field in
  `workbench.ts`, and `settings.ts` for `find`.
- **The search is about the view that had the keyboard** when it was
  opened. The prompt takes the keyboard, and it is not the prompt's mode,
  variables and keys that are wanted.
- **A mode's own** are the commands and options that the module of the
  mode's class defines, and the commands that the mode's keymaps run. The
  modes everything is made from (`fundamental`, `text`, `prog`) own nothing.
- **The files are asked for again** when the editor says the files have
  changed, which is when the file tree is read again, and not at each key.
- **The candidates are found by a task of the prompt's**, as any prompt's
  are: a key typed while git is still answering starts the search again.
- **A source that fails** is reported in the messages and passed over. The
  other kinds are still listed.
- **An extension adds a kind** with `@apropos.source("kind")` on a function
  of the editor and the frame that returns items. Its kind is searched with
  the general ones, and its source goes when the extension is disabled. An
  item of a kind that `choose` does not know says so when chosen: teaching
  `choose` a new kind is not built.
- **The key beside a command is one that runs it here.** A sequence that a
  nearer keymap gives to another command is not shown for this one: in a
  program's buffer Return is `newline_and_indent`'s, not `newline`'s.
- **A search opened from a search's prompt** is about what the first is
  about. Each prompt keeps the view it is about.
- **A setting that the chosen tab of the settings view does not have** (one
  a project cannot set, with Project chosen) is shown under User.
- **`apropos`**, the older command that lists what matches a regular
  expression in a buffer, is as it was, on `C-h a`.
- **Verified:** 12 tests with no engine (how well a text matches, the
  narrowing characters, what is written as a key, the order, the count and
  its fading, the file kept and read again, a file that is not ours, the
  limit, a file that cannot be written, the walk of a directory). 13
  against a running engine with a frontend attached: every kind found and
  named, a file visited and then listed as its buffer, git's list and the
  walk, a command run and a project shown, what was chosen first the next
  time and kept, help, a key, a setting opening the settings view, what is
  the buffer's own, the mode's own, nothing found, cancelling, and a
  frontend with no settings view. In `npm run smoke`: the field opens the
  search, and a setting found there opens the settings view with it
  searched for. A picture was saved and looked at.
- **Not verified:** a project with tens of thousands of files, for speed;
  the terminal frontend by hand; the look of a long list in a visible
  window.
- **Not built:** fuzzy matching (letters in order, not together); a kind
  for the lines of the current buffer; showing a
  kind's icon in the list, which is text; a way for an extension to say
  what choosing its kind does.

## 10. Searching text: patterns, replacing, a project's files

Status: built (ALG-33). Section 11 says what was built and what was not.

Sections 1 to 9 are about finding a thing by its name. This section is
about finding text: in a buffer with the search box, in a buffer with a
replace command, and in the files of a project.

### 10.1 What is there already

- `search_forward` and `search_backward` open the search box, which matches
  literal text. Case is ignored unless the pattern has a capital letter.
- `search.all` puts a selection on every match. Typing then changes all of
  them, and that is the only way to replace.
- A span with a `jump` property is a link, and `follow_link` opens the file
  and line that the span names.
- The role `search` has a place already: a panel at the bottom.

### 10.2 Decisions

| # | Decision | Reason |
|---|---|---|
| T1 | A pattern is written in the syntax of Python's `re`. `^` and `$` match at the start and end of each line, and `.` does not match a line end. | Extensions are written in Python, so a pattern that works in a command works in an extension. A line is the unit that people mean by `^` in an editor. |
| T2 | Three switches change what a pattern means: **regular expression**, **match case** and **whole word**. They are kept for the session, so the next search starts as the last one ended. | The three are what Emacs, Vim and VS Code have in common. A user who turns regular expressions on usually wants them on for the next search too. |
| T3 | With match case off, case is ignored unless the pattern has a capital letter, as before. In a regular expression, a letter after a backslash does not count as a capital (`\W`, `\S`). | The behaviour of the search box does not change for anyone who never touches the switch. |
| T4 | One function finds matches for the search box, for replacing and for a project's files: `rig.search.find`. The files of a project are searched by Python, in worker threads. | A pattern then means the same thing in a buffer and in a project. An unsaved buffer must be searched by Python in any case, because no other program can see its text. `git grep` and `rg` each have a different syntax, and `rg` may not be installed. |
| T5 | A search that could be slow runs in a worker thread on the text as a string. The caller waits for it for a short time (`search_timeout`, 2 seconds), then reports "Pattern too slow" and stops waiting. A search is run directly only when it cannot be slow: literal text in a buffer of at most 200,000 characters. | `re` cannot be interrupted, so the wait is what is stopped, not the search. The engine answers keys the whole time. |
| T6 | An empty match is never a match in the search box or in a project. In a replace command an empty match is a match, so `^` can be replaced with `# `. No pattern can loop: after an empty match the search continues one character later. | A match with no width cannot be shown or counted in a useful way. Replacing at the start or end of every line is a common use of `^` and `$`. |
| T7 | Replacing is a pair of prompts, as in Emacs: the pattern, then the replacement. It is not a second field in the search box. | A prompt works in every frontend with no new protocol. The question at each match needs a prompt of its own in any case. |
| T8 | A replace command finds every match first, in the text as it was, and then replaces. Replaced text is not searched again. All the replacements of one run are one undo step. | This is what `re.sub` does, and it cannot loop. One undo step is what the ticket asks for. |
| T9 | The results of a project search go to the buffer `*search*`, with the role `search`. A search runs as a task, so the editor can be used while results arrive. | The role has a place already. A project search can take seconds, and the first results are useful before the last. |
| T10 | `next_result` and `previous_result` work on the *results buffer*: the last buffer that was registered with `rig.results.use`. A result is a span with a `jump` property and `result=True`. | The builds ticket (ALG-36) registers its own buffer and gets the two commands with no further code. |

### 10.3 The switches

| Switch | Key in the box | Command | Shown as |
|---|---|---|---|
| Regular expression | `M-r` | `search.toggle_regexp` | `.*` |
| Match case | `M-c` | `search.toggle_case` | `Aa` |
| Whole word | `M-w` | `search.toggle_word` | `W` |

The keys are the letters that VS Code uses with Alt. They are bound only in
the keymap of the search box and of the two prompts that ask for a pattern
(`replace`, `project_search`), so `M-w` copies everywhere else.

A minibuffer has a list of switches, and the `minibuffer` event carries it
as `switches` in the options (an addition to the protocol): for each one its
name, its short text, its title, whether it is on, and the command that
changes it. A frontend draws them as it likes. The Electron frontend draws
three small buttons in the search box. A frontend that draws text puts the
short texts of the switches that are on before the label: `[.* Aa] Search: `.

A pattern that does not compile is reported in the label, with the reason
that `re` gives: `Bad pattern (missing ), unterminated subpattern): `. No
match is marked and nothing is raised. With whole word on, a match counts
only when the characters on each side of it are not word characters, by the
syntax table of the buffer.

### 10.4 Replacing

| Command | Key | What it does |
|---|---|---|
| `replace` | `M-%` | Asks for a pattern and a replacement, then stops at each match and asks what to do. |
| `replace_all` | `C-M-%` | Asks for the same two things and replaces every match. |

At each match `replace` selects the match and asks with one key:

| Key | Answer |
|---|---|
| `y` or Space | Replace this match and go to the next. |
| `n` or Backspace | Skip this match. |
| `!` | Replace this match and all the rest, without asking. |
| `.` | Replace this match and stop. |
| `q` or Return | Stop. |
| `C-g` | Stop. What was replaced stays replaced, and one undo takes it back. |

- The search starts at the cursor and goes to the end of the buffer. When
  the primary selection covers more than one line, only the selection is
  searched, from its start.
- With regular expressions on, the replacement is a template of `re`:
  `\1` and `\g<name>` name groups, and `\n` is a line end. With them off,
  the replacement is inserted as it was typed. A template that names a group
  the pattern has not is refused before anything is replaced.
- The replacement is inserted as typed. Its case is not changed to follow
  the case of the match.
- The message at the end says how many matches were replaced.

### 10.5 Searching a project

`project_search` (`s-F`) asks for a pattern, with the same three switches,
and searches the files of the project on show.

- The files are the ones that the `file` source of section 3 lists. A file
  is passed over when it has a NUL character in its first 8,192 bytes, when
  it is larger than 2,000,000 bytes, or when it cannot be read. Text is
  decoded as UTF-8, and bytes that are not valid become U+FFFD.
- A buffer that visits one of those files and has unsaved changes is
  searched in place of its file.
- The search runs as a task named `search`. Files are searched 40 at a time
  in a worker thread, and the results of each group are written when the
  group is done.
- `C-g` in `*search*` stops the search, and so does starting another.
  `g` there searches again.
- A result is a line with at least one match. The search stops at
  `search_result_limit` results (2,000), and the last line of the buffer
  says that the limit was reached.

The buffer is read-only and grouped by file:

```
Search: find_all  [Aa]

rig/std/search.py
   53: def find_all(buffer: Buffer, pattern: str) -> list[tuple[int, int]]:
  119:         self.matches = find_all(buffer, self.pattern)
tests/test_modes.py
  573:     assert value(ui, "...find_all(_b, 'foo')") == [

3 results in 2 files.
```

- Each match in a line has the face `match`. A line longer than 240
  characters is cut around its first match.
- A result line is a link to its line and column, and a file's name is a
  link to its first line. Return and a double click follow a link, as in
  any buffer of the editor's own. `jump` gains a third, optional element:
  the column, counted in characters from the start of the line.
- A match that covers more than one line is listed once, at its first line.

### 10.6 Going through results

`next_result` (`M-g n`) and `previous_result` (`M-g p`) go to the result
after and before the last one visited, from any window. The cursor of the
results buffer moves to the result's line, and the place that the result
names is shown in the main area. After the last result the command says
that there are no more.

A build has a list of the same kind (`doc/ENGINE.md` 11.4), so there can be
two lists. The two commands go through the list that was started last. A
link that is followed with Return or a double click in the other list makes
that list the current one again.

### 10.7 Where things are

| File | Holds |
|---|---|
| `rig/search.py` | No editor state: the switches, compiling a pattern, finding matches, the replacement template, searching one text for result lines, searching files. |
| `rig/results.py` | The results buffer: registering one, and stepping through its results. |
| `rig/std/search.py` | The search box, the switches' commands, `replace`, `replace_all`. |
| `rig/std/project_search.py` | `project_search` and the mode of `*search*`. |
| `rig/std/results.py` | `next_result` and `previous_result`. |

### 10.8 Stages

1. This design.
2. Matching with the three switches, in the search box.
3. `replace` and `replace_all`.
4. `project_search`, the results buffer, `next_result` and `previous_result`.
5. The Electron frontend: the switches in the search box.

### 10.9 Not part of this

Replacing across the files of a project, treating composed and decomposed
characters as equal (`doc/ENGINE.md` section 16), fuzzy matching in
`apropos`, and going from the search box to a replace with the same pattern.

## 11. Searching text: what was built

Built as section 10 says, with these details.

- **A search that could be slow is waited for briefly on the loop.** The
  search box needs its matches before the next key is handled, so it waits
  50 milliseconds for the worker thread. Almost every search is done by
  then. One that is not goes on in its thread: the label says `Searching: `,
  the keys are answered, and the matches are shown when they arrive. After
  `search_timeout` the label says `Pattern too slow: `.
- **A thread that `re` holds cannot be stopped.** It runs until the pattern
  finishes, in a thread of its own, and its answer is dropped. On a build
  of Python that has the global interpreter lock, the thread holds the lock
  while `re` works, and the engine does not answer keys until it is done.
  The desktop app bundles a build of Python that does not have the lock
  (`doc/DISTRIBUTION.md`, P2).
- **A project search has no time limit.** It is a task, so the editor is in
  use while it runs, and `C-g` in `*search*` stops it. A worker thread ends
  at the next file after the search is stopped.
- **The reason in a `Bad pattern` label** is what `re` says, without the
  position and cut at 40 characters. The Electron box cuts a label that is
  still too long, and shows it in full when the pointer is on it.
- **A longer regular expression starts again from where the search began.**
  Literal text that grows goes on from the match that it is on. A regular
  expression that grows may match somewhere else, so it does not.
- **`C-w` in a regular expression** adds the rest of the word with its
  special characters escaped.
- **In a project a word character is a letter, a digit or `_`**, because
  the files have no syntax table until they are opened.
- **An unsaved buffer is matched to a listed file by the real path** of
  each, so a link in the project to the file is searched as the buffer is.
- **`replace` counts by how much the buffer grew**, not by the length of
  the replacement, because a buffer changes `\r\n` to one line end.
- **A buffer that has never been saved is not searched** by
  `project_search`, because git does not list its file.
- **`find_all(buffer, pattern)`** in `rig/std/search.py` takes `regexp`,
  `case` and `whole_word`, and searches at once with no time limit. It is
  for code that has a pattern of its own, not one from the user.
- **`replace` asks with messages, not with a prompt.** The question is in
  the message strip and the answer is one key. A key that is no answer
  shows what the answers are.
- **A link followed with Return counts as a visit**, so `next_result` goes
  on from the result that was followed. The result last visited has the
  face `list-selected` in the list.
- **The Electron search box** draws the three switches as buttons at its
  right end. A click runs the switch's command and the keyboard stays in
  the box. The box has the colour of an error for `No match`, `Bad pattern`
  and `Pattern too slow`. The logic is in `searchbox.ts`.
- **A frontend that draws text** (the terminal frontend, `HeadlessUI`) names
  the switches that are on before the label. `label_text` in
  `rig/frontends/session.py` does this.
- **Verified:** 18 tests with no engine in `tests/test_search.py` (each
  switch, the line anchors, a bad pattern, empty matches, a part of a text,
  the replacement template, the lines of a result and their cutting, the
  grouping, files that are binary, large or unsaved, the label). 14 against
  a running engine: the switches and their keys, a pattern too slow, a
  search that answers late, `replace` with each answer, `replace_all`, a
  selection of several lines, one undo step, what is refused, a project
  search in a git repository with an unsaved buffer, the links and their
  columns, `next_result` and `previous_result`, the limit, a search that is
  stopped, and searching again. 3 unit tests of `searchbox.ts`. In
  `npm run smoke`: the three buttons, a click that turns one on and off, and
  the label of a bad pattern.
- **Not verified:** a project of tens of thousands of files, for speed; the
  terminal frontend by hand; a build of Python with the global interpreter
  lock.
- **Not built:** what section 10.9 lists; a time limit inside a worker
  thread; a way to search only some of a project's files (a directory, a
  glob); showing the lines around a result.

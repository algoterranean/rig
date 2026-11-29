# Search everything: one field for finding and doing

Status: built (ALG-19). Section 9 says what was built and what was not.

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
| command | Every command, with its key and its summary. | Runs it. |
| mode | The commands and the options that the buffer's modes define: its major mode's, its minor modes', the global ones'. | A command is run. An option is shown as a setting is. |
| setting | Every option, with its value here. | Opens the settings view with that setting found, in a frontend that has the view; shows the option's help in one that has not. |
| local | What is this buffer's own: each option whose value here comes from the buffer, its mode or its project, and each of the buffer's local variables that is not private (a name with no `_` before it). The line says the value, and where it comes from. | An option is shown as a setting is. A variable is shown in the help buffer, with its value. |
| help | The documentation of every command and option. | Shows it in the help buffer. |
| key | Every key sequence bound where the cursor is, with the command it runs. | Runs the command. |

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

Without one, every kind is searched but help and keys. A key binding is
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
- **Not built:** fuzzy matching (letters in order, not together); searching
  the text of files; a kind for the lines of the current buffer; showing a
  kind's icon in the list, which is text; a way for an extension to say
  what choosing its kind does.

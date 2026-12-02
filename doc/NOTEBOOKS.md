# Jupyter notebooks: shown, edited and run

Status: all five stages are built (ALG-44): a notebook is shown as cells
with their outputs, its cells can be changed and saved, there are commands
for cells, a kernel runs them, and the kernel completes names and says
what it knows of them. Section 13 says what was built and what was not.

The ticket: a Jupyter notebook (`*.ipynb`) opens as cells with their
outputs, the cells can be edited, and a kernel runs them. VS Code's notebook
editor is the model.

## 1. What is there already

- A notebook opens as raw JSON, because `rig/modes/data.py` gives the ending
  `ipynb` to the JSON mode.
- A buffer's text is the text of its file. `BufferList.visit` decodes the
  file's bytes, and `Buffer.save` encodes the text. Only a media buffer
  (`doc/MEDIA.md`) differs, and it is never saved.
- A line is sent to a frontend as `[attrs, runs]` (ENGINE 4.3). A span can
  put virtual text inside a line or an image in place of text. Nothing can
  be drawn on rows of its own between two lines.
- The Markdown preview sends a tree of blocks that the frontend draws
  (`doc/PREVIEW.md`). No HTML is made, sent or parsed, and the page's policy
  allows no script.
- A buffer has one language. Injections colour one language inside another,
  but only below a host grammar (`rig/syntax/tree.py`).
- `ed.spawn` runs a child process with pipes. The extensions environment has
  its own Python (`doc/EXTENSIONS.md` section 4).
- The engine has no required dependency with a C extension (ENGINE 15).
  Kernels speak over ZeroMQ, and `pyzmq` is a C extension.

## 2. Decisions

| # | Decision | Reason |
|---|---|---|
| N1 | A notebook is **one buffer**. Its text is the sources of the cells, in order, with one **marker line** before each cell. | Every command, search, several cursors and undo then work across the whole notebook with no change. A terminal frontend shows the same text. |
| N2 | The text decides which cells there are. A marker line is `# %% [code] k7q.3`: the kind of the cell, then a **handle**. Whatever is not text is kept in a **record** that is found by the handle: the metadata, the outputs and the JSON object that the cell was read from. | A cell command is then an ordinary change of text, so undo and redo need nothing new. A cell that is deleted and brought back by undo, or killed and yanked, finds its record again and has its outputs and metadata. A span could not do this, because a span is not restored by undo. |
| N3 | A handle is a tag for the notebook, a dot, and a number: `k7q.3`. The tag is three characters made from the path of the file. The number is the position of the cell when the file was read, and a new cell gets the next number that is free. | The same file gives the same handles in every session, so the text that the recovery journal kept still matches the records. The tag keeps a cell that is yanked into another notebook from taking a record there. |
| N4 | A marker whose handle has no record, or whose handle is already used higher in the buffer, starts a new cell with an empty record. | A cell that is yanked twice is two cells, and the second has no outputs. Nothing rewrites the text behind the user. |
| N5 | A buffer may have a **format** (`Buffer.format`): an object that turns the bytes of a file into the buffer's text and back. Reading, saving, reverting, comparing with the file and the git marks all go through it. | One hook, in the two places where bytes become text. Without it each of those features needs its own test for a notebook. |
| N6 | A cell that was not changed is written back as the JSON object that it was read from. The writer is the engine's own, and it keeps the indentation, the order of keys, the form of each number and the line ending of the file. | A notebook that is opened and saved is the same file, byte for byte, and a change to one cell changes only that cell's lines in git. Python's `json` module would write `1e-07` where the file has `1e-7`. |
| N7 | Outputs are drawn **below a line** and are not text. A line's `attrs` may have `below`: a list of blocks, each rows of text or one image. The engine puts a cell's outputs below the last line of the cell. | The ticket. The blocks belong to the view, so no command, search or cursor can enter them. The filler rows that a comparison needs (WORKSPACE W11) can be one more kind of block. |
| N8 | A cursor steps over the blocks. A click on a block puts the cursor at the end of the line that the block is below. Text in a block cannot be selected. `notebook.show_output` opens the outputs of a cell in a buffer, where they can be searched and copied. | Blocks are not text (N7). The buffer gives everything that a selection would, at the cost of one command. |
| N9 | For each output the engine draws the richest form that it can: an image (PNG, JPEG, SVG), then plain text. An error is drawn as its traceback, and stream text and tracebacks keep their ANSI colours. HTML, JavaScript and widgets are not drawn. An output that has only such a form is drawn as a one-line note that names the form. | The page allows no script and parses no HTML (FRONTEND 9). A kernel sends a plain text form beside nearly every HTML form. Drawing HTML waits for the decision on embedded content (ENGINE 16). |
| N10 | An image output reaches the page as a resource made from data, drawn by an `<img>`. | An SVG drawn by an `<img>` runs no script and fetches nothing (MEDIA 5). |
| N11 | At most `notebook_output_rows` rows of one output are drawn (40 by default), and a note says how many more there are. While a cell runs, at most `notebook_output_limit` characters of each stream are kept (1,000,000 by default), and the oldest are dropped. | A cell that prints in a loop must not make a line that is a hundred thousand rows high, or fill memory. `process_output_limit` does the same for a program. |
| N12 | A code cell is coloured in the notebook's language and a Markdown cell as Markdown. Each cell has a **shadow buffer** in that language's mode, which holds the cell's source and is never shown. The notebook's highlighter asks the shadow for faces and moves them to the cell's place. | A string that is left open in one cell must not colour the next cell. Each shadow uses the scanner, the grammar and the injections of its mode unchanged. |
| N13 | A Markdown cell is shown as its source, coloured. It is not drawn as a document in place. | Drawing it in place needs lines that are hidden while the cursor is elsewhere, and a block that is a document. Both can be added later on N7 without a change to this design. |
| N14 | The engine talks to a kernel through a **helper**: a small Python program that the engine starts as a child. The helper uses `jupyter_client` to start the kernel and to speak ZeroMQ to it. The helper and the engine exchange JSON lines over pipes. | The engine's own process never imports `pyzmq`, so it keeps no dependency with a C extension. `jupyter_client` already handles kernel specifications, signing and interrupts correctly. |
| N15 | The helper is run by the first of these that can import `jupyter_client`: the option `notebook_python`, the Python that the kernel specification names, and the Python of the extensions environment. | Every environment that has `ipykernel` also has `jupyter_client`, so a Python kernel runs with nothing to install. The extensions environment covers a kernel that is not Python. |
| N16 | Notebooks are part of the **core** (`rig/notebook/`, `rig/std/notebook.py`), not an extension. This differs from what the ticket proposed. | The reason for an extension was the dependencies. With N14 and N15 the engine has none: only the helper needs them, and it runs in another Python. A notebook then opens as cells in every installation. |
| N17 | A notebook's code never runs in the engine's process. | The ticket. `repl` evaluates in the engine, and a notebook must not. |
| N18 | Keys follow the mode convention: `C-c C-c` runs the cell, and the other cell commands are `C-c` and a control key. `S-<return>` and `C-<return>` run as they do in Jupyter. Section 7 has the table. | `C-c C-c` is the main action of a mode everywhere else in the editor. |
| N19 | `notebook.as_json` shows the file as JSON, and `notebook.view` shows the cells again. | The ticket. `media.as_text` does the same for an SVG. |
| N20 | Only format 4 is opened as cells. Any other notebook, and a file that is not valid JSON, opens as JSON with a message that says why. | Format 3 has worksheets and other names for the same things. Jupyter itself converts it to 4 when it is opened. |

## 3. The text of a notebook

A notebook with a Markdown cell and two code cells is this text:

```
# %% [markdown] k7q.1
# A title

Some words.
# %% [code] k7q.2
x = 6 * 7
print(x)
# %% [code] k7q.3

```

- A marker line matches `# %% [KIND] HANDLE`, where `KIND` is `code`,
  `markdown` or `raw`. The handle may be left out, and then N4 applies.
- The source of a cell is the lines between its marker and the next marker,
  joined by newlines. A cell with no source has one empty line, so that the
  cursor has a line to be on.
- Text above the first marker is a code cell of its own.
- A source in the file that has a line of this form would be cut in two. A
  notebook that has such a line opens as JSON (N20).
- The marker line is drawn as the head of the cell: a row in the face
  `notebook-cell`, with the count of the last run after it as virtual text
  (`[3]`, or `[*]` while the cell runs).

`rig/notebook/cells.py` turns text into cells and back. It is a pure
function of the text: `parse(text)` returns for each cell its kind, its
handle, the line of its marker and the lines of its source. The result is
kept for each state of the buffer's text.

## 4. Reading and writing the file

`rig/notebook/format.py` reads and writes the JSON. It has no dependency.

**Reading.** The bytes are decoded as UTF-8 and parsed with every number
kept in the form that the file has. The style of the file is then found:
the indentation, the separators, whether characters outside ASCII are
escaped, the line ending and whether the file ends with a newline. The
writer is run on what was parsed, and the result is compared with the file.
A file for which they are equal is called **faithful**. Jupyter and VS Code
both write faithful files.

**Writing.** For each cell of the text:

- When the kind and the source are those of its record, the record's JSON
  object is written as it is.
- Otherwise the object is the record's with `source` replaced, in the form
  that it had (a list of lines, or one string). A change of kind adds or
  removes `outputs` and `execution_count`.
- A new cell is a new object with its keys in order. It has an `id` when the
  notebook's format is 4.5 or later, which is when the format requires one.

Everything else in the file is written as it was read: the notebook's
metadata, metadata of a cell that the editor has no use for, and keys that
no version of the format names.

A file that is not faithful is still opened as cells. Saving it writes the
whole file in the style that was found, so the first save may change lines
that the user did not edit. A message says so when the file is opened.

**The format hook (N5).** `Buffer.format` is None for an ordinary buffer.
For a notebook it is the `Notebook` object, with two methods:

| Method | Meaning |
|---|---|
| `encode(text) -> bytes` | The file for this text. `Buffer.encoded()` calls it, so saving, the unasked save and the undo store are right without a change of their own. |
| `decode(data) -> str` | The text for a file's bytes. A cell that the notebook already has gets the handle that it has: it is found by its `id`, or by its kind and source in a file without ids. Nothing of the notebook's is changed. |
| `planner()` | A function from bytes to a **plan**: the text, and the handle and JSON object of each cell. The function is pure, so the disk can be read in a worker thread. |
| `adopt(plan)` | Take the records of a plan, when the buffer's text has been made the plan's. |

These places read a file and compare or load it. Each now goes through the
format when the buffer has one, most of them by `buffer.text_of(data)`:

| Place | Without the hook |
|---|---|
| `rig/disk.py`, when the file changed on disk | The buffer would be replaced by raw JSON. After a revert the records are also taken from the new file. |
| `rig/std/git.py`, after a checkout or a discarded hunk | The same. |
| `rig/std/diff.py`, `diff.with_file` and the comparison that a save offers | JSON would be compared with cells. |
| `rig/std/files.py`, `files.restore_backup` | The same. |
| `rig/gitmarks.py` | Every line would be marked as changed. |

The recovery journal and the session need no change. Both open the file
with `visit` and then put text or cursors into the buffer, and N3 makes that
text fit the records.

Outputs are not text, so a change to them is not a change that undo
reverses. The buffer is still marked as modified by such a change, and
saving writes it.

## 5. Outputs below a line

### Protocol (additions; no version change)

A line's `attrs` may have `below`, a list of blocks that are drawn under the
line's own rows, in order:

| Block | Fields |
|---|---|
| `{"t": "text", "rows": [...]}` | Each row is a list of `[text, face_id]`. `face`, if given, is a face for the whole of each row. A row is never wrapped by the engine: the frontend wraps or cuts it. |
| `{"t": "image", "image": id}` | A resource, as for an image inside a line, with `width`, `height` and `alt` when the engine has them. |

- A block has no place in the text. `selections`, `reveal`, `layout.move`
  and `layout.scroll` deal in lines and offsets as before, and a frontend
  steps over the blocks.
- `reveal` shows the rows of the line's text. It does not have to show the
  blocks below them.
- A frontend that does not draw blocks ignores `below`. No capability is
  needed, because no key or command depends on the drawing.
- A hidden line (a closed fold) has no blocks.

### The engine

- A span's `line` property may have `below`, as it may have `face`. The
  blocks there name faces by name, and `build_line` turns the names into
  ids. `View._lines` has the frame define each face and resource.
- `rig/notebook/render.py` turns the outputs of a cell into blocks. It is a
  pure function of the outputs and the two limits, and it is where N9 and
  N11 are applied.
- `rig/notebook/ansi.py` turns text with ANSI colour codes into runs. The
  faces are the terminal's (`term:FG:BG:FLAGS`, `doc/TERMINAL.md`), so a
  traceback has the colours of the theme.
- The notebook keeps one layer of spans, `notebook`, which is made again
  when the cells or an output changed: one span for each marker line and one
  for the last line of each cell that has outputs. Only the lines whose
  spans differ are sent again.

### The Electron frontend

- A block is drawn inside the line's element and outside its text
  (`.rig-below`, after `.rig-content`). The height of the line then includes
  its blocks, and nothing that measures text finds them.
- Rows are elements whose text is set with `textContent`. An image is an
  `<img>` of a resource.
- `frontend/src/renderer/below.ts` has what needs no page: the types, and
  the reading of an `attrs` that may be malformed.

### The terminal frontend

`MonoView` gives a line one more row for each row of a text block, and one
row that names an image (`[image/png 83×63]`). These rows are drawn, are
counted in scrolling, and are never where a cursor is.

## 6. The engine

- `rig/notebook/format.py`: the JSON reader and writer of section 4.
- `rig/notebook/cells.py`: text to cells and back (section 3).
- `rig/notebook/notebook.py`: `Notebook`, the format of a buffer. It holds
  the records, the style of the file, the language and the shadow buffers.
- `rig/notebook/render.py` and `rig/notebook/ansi.py`: section 5.
- `rig/notebook/kernel.py`, `kernelspec.py`, `outputs.py` and `helper.py`:
  section 8.
- `rig/modes/notebook.py`: `NotebookMode`. A file gets it by its ending,
  which the JSON mode gives up. The mode takes its syntax table from the
  mode of the notebook's language, so brackets, comments and words are that
  language's. The table has a **barrier**: a marker line ends any string or
  comment that was left open, so that one cell cannot change what the
  scanner makes of the next.
- `BufferList.visit` makes a notebook buffer for a file with the ending
  `ipynb`, unless it was asked for the file `as_text`.
- `rig/std/notebook.py`: the commands.

The language is `metadata.language_info.name`, or `metadata.kernelspec.language`,
or Python. The mode for it is found by name and then by the file ending
that `language_info` gives.

## 7. Commands and keys

| Command | Key | Does |
|---|---|---|
| `notebook.as_json`, `notebook.view` | `C-c C-v` | Show the file as JSON, and as cells again. |
| `notebook.show_output` | `C-c C-e` | Open the outputs of the cell in a buffer. |
| `notebook.next_cell`, `notebook.previous_cell` | `C-c C-n`, `C-c C-p` | Go to the first line of the next or previous cell. |
| `notebook.add_above`, `notebook.add_below` | `C-c C-a`, `C-c C-b` | Add an empty cell of the same kind and go to it. |
| `notebook.delete_cell` | `C-c C-d` | Delete the cell. The text goes to the kill ring. |
| `notebook.move_up`, `notebook.move_down` | `C-c C-<up>`, `C-c C-<down>` | Exchange the cell with the one above or below. |
| `notebook.split_cell` | `C-c C-s` | Start a new cell at the line of the cursor. |
| `notebook.join_cell` | `C-c C-j` | Join the cell with the next one. |
| `notebook.set_kind` | `C-c C-t` | Ask for the kind: code, Markdown or raw. |
| `notebook.clear_output`, `notebook.clear_all_outputs` | `C-c C-o`, `C-c M-o` | Remove the outputs of the cell, or of every cell. |
| `notebook.run_cell` | `C-c C-c`, `C-<return>` | Run the cell. |
| `notebook.run_and_advance` | `S-<return>` | Run the cell and go to the next, adding one after the last. |
| `notebook.run_all`, `notebook.run_above` | `C-c C-r`, `C-c C-u` | Run every cell, or every cell above this one. |
| `notebook.interrupt`, `notebook.restart` | `C-c C-k`, `C-c C-z` | Interrupt the kernel, or stop it and start it again. |
| `notebook.select_kernel` | | Ask which kernel runs this notebook. |
| `notebook.complete` | `C-M-i` | List the kernel's completions of the name at the cursor. |
| `notebook.help` | `C-c C-h` | Show what the kernel knows of the name at the cursor. |

With several cursors, a cell command acts on the cell of the primary
cursor. Each cell command is one change for undo.

## 8. Running

**Kernels that are installed.** `rig/notebook/kernelspec.py` reads the
`kernel.json` files in the directories that Jupyter uses: those of
`JUPYTER_PATH`, the user's (`~/Library/Jupyter` or `~/.local/share/jupyter`),
and `share/jupyter` under each environment that it can find. The
environments are `.venv` and `venv` in the project and in the notebook's
directory, `VIRTUAL_ENV`, `CONDA_PREFIX`, the environment of the Python that
runs the editor, and the system's. It needs no package to do this.

**The choice.** The first run asks which kernel, with the one that the
notebook's `metadata.kernelspec` names offered first. The answer is written
to that metadata, as Jupyter writes it, and the path of the specification is
remembered for the file in the engine's data directory. `notebook.select_kernel`
asks again.

**The helper** (`rig/notebook/helper.py`) is one file with no import from
`rig`. The engine starts it as a child process, in the notebook's directory,
with the specification as JSON in its one argument. It starts the kernel
with `jupyter_client`, and then exchanges one JSON object for each line:

| To the helper | Meaning |
|---|---|
| `{"op": "execute", "id", "code"}` | Run this code. The `id` comes back with everything that the run produces. |
| `{"op": "interrupt"}`, `{"op": "restart"}`, `{"op": "shutdown"}` | Act on the kernel. |
| `{"op": "input", "value"}` | The answer to a request for input. |
| `{"op": "complete", "id", "code", "pos"}`, `{"op": "inspect", "id", "code", "pos"}` | Ask for the completions at the place `pos` of `code`, or for what is known of the name there. |

| From the helper | Meaning |
|---|---|
| `{"ev": "started", "pid"}` | The kernel's process was started, or started again. It has not answered yet. |
| `{"ev": "ready", "info", "pid"}` | The kernel answered. `info` is its language and version, and `pid` is its process. |
| `{"ev": "status", "state"}` | `busy`, `idle`, `starting` or `dead`. |
| `{"ev": "output", "id", "type", "content"}` | A message of the kernel for the run `id`: `stream`, `execute_result`, `display_data`, `update_display_data`, `error` or `clear_output`. `content` is the kernel's own, which is nearly the form that the file keeps. |
| `{"ev": "done", "id", "status", "count"}` | The run ended: `ok`, `error` or `aborted`, with its count. |
| `{"ev": "input_request", "prompt", "password"}` | The kernel asks for a line of input. |
| `{"ev": "died", "reason"}` | The kernel stopped by itself, or could not be started. |
| `{"ev": "completions", "id", "status", "matches", "start", "end", "types"}` | The answer to `complete`: the texts that can go in place of `code[start:end]`, and for each what the kernel says that it is. |
| `{"ev": "inspection", "id", "status", "found", "text"}` | The answer to `inspect`: the kernel's text about the name, with its colours. |
| `{"ev": "log", "text"}` | What the kernel wrote to its own standard output, which is not an output of a cell. |

**A run.** The cell's outputs are cleared when its first output arrives, or
when the run ends with none. Each message changes the record and the blocks
below the cell, so outputs appear as they arrive. Cells that are asked for
while one runs wait in order. An error stops the cells that wait, as it does
in Jupyter. A cell whose marker has no handle of its own is given one before
it runs.

**The status bar** shows the kernel's name and `busy`, `idle` or `starting`
for the focused notebook. `describe_status` gets a list of sources for this,
which a mode adds to. A request for input opens a prompt in the minibuffer,
masked when the kernel asks for a password.

**The end of a kernel.** The helper is asked to shut the kernel down when
the buffer is killed and when the engine stops, and is then killed if it has
not ended. The helper ends the kernel when its own input closes, which
covers an engine that was killed.

## 9. Safety

- A notebook's outputs are data. A text output is set with `textContent`,
  and an image is drawn by an `<img>`. Opening a hostile notebook runs
  nothing in the page (N9, N10).
- Opening a notebook starts no process. A kernel is started by a run
  command and by nothing else.
- Running a cell runs code with the user's rights, which is what a notebook
  is for. The code runs in the kernel, never in the engine (N17).

## 10. Stages

Each stage can be merged alone.

1. **Showing.** This document. The reader of the format, the text of
   section 3, `NotebookMode`, the colour of cells, `below` in the engine and
   in both frontends, outputs as blocks, `notebook.as_json` and
   `notebook.show_output`. The buffer is read-only, as a media buffer is.
2. **Saving.** The writer, `Buffer.format`, and the places of section 4 that
   compare a file with a buffer. The buffer can be changed and saved.
3. **Editing cells.** The cell commands and their keys, and clearing
   outputs.
4. **Running.** Kernel specifications, the helper, the run commands, the
   status bar, input, and the end of a kernel.
5. **Completion and help from the kernel**, in the popup of ALG-42. This
   stage waits for that ticket.

## 11. Verification

- Unit tests of the format (`tests/test_notebook_format.py`), with a
  notebook that Jupyter wrote and one in the form that VS Code writes, kept
  in `tests/data/notebooks`. They include the test that an unchanged
  notebook is written back byte for byte, and that a change to one cell
  changes only that cell's lines.
- Unit tests of cells and text, of outputs and blocks, and of ANSI text
  (`tests/test_notebook_cells.py`, `tests/test_notebook_render.py`).
- Engine tests through `HeadlessUI` (`tests/test_notebook.py`): what a frame
  is sent for a notebook, the colour of each kind of cell, saving, a revert,
  and each cell command with its undo.
- Tests of a run (`tests/test_notebook_kernel.py`) with a fake helper that
  replays messages recorded from a real kernel: a run, a stream of output,
  an error, an interrupt and a kernel that dies. One test uses a real
  `ipykernel` and is skipped where it is not installed.
- Frontend unit tests (`frontend/test/below.test.ts`), and tests of
  `MonoView` in `tests/test_frontends.py`.
- `npm run smoke`: a notebook with an image output is opened and looked at,
  the cursor is moved past the outputs, and one cell is run.

## 12. Not part of this

Widgets and JavaScript output, HTML output (N9), a view of the kernel's
variables, kernels on another machine, a comparison view for two notebooks,
export to other formats, cells in plain Python files (`# %%`), and Markdown
cells drawn as documents (N13).

## 13. As built

### Stage 1: showing

Built as sections 3 to 7 describe, for what stage 1 lists. These points add
to them.

- **The buffer is read-only**, and `notebook.as_json` is how the file is
  changed until stage 2. The writer and `encode` are there already, because
  the reader uses the writer to find out whether a file is faithful.
- **A file that changes on disk is read again as cells.** `rig/disk.py`
  reads through the format's `planner`, and the notebook adopts the plan
  after the changes are made. The cells that were there keep their markers,
  so the cursor and the lines on screen stay where they were.
- **A file that cannot be shown as cells** opens as JSON, and a message says
  why. This covers a format other than 4, text that is not JSON, and a
  source that has a line of the form of a marker.
- **A row of output is at most 2,000 characters**, and the rest of it is
  left out with a mark. Tabs are expanded to columns of eight.
- **A carriage return starts the row again**, so a progress bar that was
  saved in a notebook is one row and not hundreds.
- **An image is drawn at the size that the kernel gave** in the output's
  metadata, which is how a figure for a dense screen has the right size.
  Without one it is drawn at its own size, and never wider than the window.
- **The height of a line's text is kept with the line** in the Electron
  frontend, apart from the height of the whole line. A jump to a line that
  has scrolled out of the page then shows its text, and not the end of an
  output that is taller than the window.
- **Every view of the file changes** between cells and JSON: the windows and
  the tabs of panels. A file that is looked at (`doc/MEDIA.md`) changes in
  the same way, by the same function.
- **A file that is read again and names another language** is coloured in
  that language, and the buffer's syntax table is that language's.
- **`ruff` leaves `tests/data/notebooks` alone.** It formats the code in the
  cells of any notebook that it finds, which changed the files that the
  tests compare byte for byte.

Verified:

- `tests/test_notebook_format.py` (30): both notebooks of `tests/data/notebooks`
  written back byte for byte; a change to one cell changing only that cell's
  lines; numbers kept as written; seven layouts found and kept; the order of
  keys; what is refused and why; the form of a source; new cells and their
  ids; a change of kind; a handle used twice; a file read again.
- `tests/test_notebook_cells.py` (14) and `tests/test_notebook_render.py`
  (15): text to cells and back; ANSI colour, other escapes left out, a
  carriage return, the limits; each kind of output; the outputs of the
  notebook that Jupyter wrote.
- `tests/test_notebook.py` (18), through `HeadlessUI`: what a frame is sent
  for a notebook; the colour of each kind of cell, and that an open string
  does not reach the next cell; outputs, an error's colours, an image as a
  resource; the limit of rows and `notebook.show_output`; the cursor
  stepping over output; JSON and back; files that are not notebooks; a file
  that changes on disk.
- `tests/test_frontends.py` (3 more) and `tests/test_display.py` (1 more):
  the rows of a block in the terminal layout, motion and scrolling over
  them, and what `build_line` sends.
- `frontend/test/below.test.ts` (4): the blocks read from a line's `attrs`.
- `npm run smoke`, five checks under `notebook.`: outputs drawn below their
  cells and under the text; an image output, and hostile output that stays
  text; the cursor stepping over an output with real keys; a press on an
  output; a jump to a line whose output is taller than the window. A picture
  was saved and looked at.
- The whole Python suite was run, because the change reaches the buffer,
  the window and the line builder.

Not built in stage 1:

- **The barrier in the syntax table** (section 6) was left for stage 3,
  which built it.
- **`vscode.ipynb` was not saved by VS Code.** It was written by hand in the
  form that VS Code's serializer writes.
- **Text in an output cannot be selected** (N8).
- **An image resource is never freed.** The same image is registered once
  for a notebook, however often it is drawn. Stage 4 replaces outputs at
  each run and needs a way to forget a resource.
- **JPEG and SVG outputs were tested for what is sent, not looked at** in
  the window. Only a PNG was.

### Stage 2: saving

Built as section 4 describes. These points add to it.

- **The buffer can be changed and saved.** Cells are changed, made and
  removed as text in this stage: a marker line that is typed starts a cell,
  and one that is deleted joins two cells. The cell commands are stage 3.
- **`Buffer.text_of(data, learn=False)`** is the one place that turns the
  bytes of a file into the text that a buffer would show. `diff.with_file`,
  the comparison that a save offers, `files.restore_backup` and the git
  marks call it. With `learn` the notebook keeps a record for each cell that
  it did not have, so that a cell taken from a backup has its outputs.
- **A comparison with git is of cells** (`git.diff` of what is not staged).
  A hunk cannot be chosen by the cursor in such a buffer, because git counts
  the lines of the file. The command says so, and the hunks in the git panel
  still work.
- **After `git.discard` or a checkout** the buffer is made the file again as
  cells, with the records of the file (`Notebook.reload`).
- **Spaces at the ends of lines are never trimmed at a save**, whatever
  `trim_trailing_whitespace` is for the buffer, the project or the mode.
  Two of them break a line in Markdown, and trimming would change cells
  that nobody edited. The format says so (`Notebook.trims`), and the hook
  that trims at a save asks it.
- **A comparison remembers the cells that only the other side has.**
  `diff.with_file` and the comparisons with git call `text_of` with
  `learn`, so a cell that is taken into the buffer from one of them comes
  with its outputs, its metadata and its `id`.
- **A buffer that was saved is the text of its file.** A cell that was
  typed has no record, and its marker has no handle of its own. A save
  gives it an `id` made from its place and its text. When the file is read
  for a comparison, a cell with that `id` gets the marker that the buffer
  has. A file that is read to be put in the buffer (a revert,
  `git.discard`) gives every cell a handle and a record, as before.
- **A cell without an `id` is matched by what the file last had.** The
  notebook keeps the cells of the file in the file's order, each with its
  kind and its text: as they were read, and after a save as they were
  written (`Notebook.saved`, from an `after_save` hook). A cell of a file
  is matched to these first. The text that the buffer has now is not
  used, because two cells whose texts were exchanged would each be given
  the other's outputs. A record that is kept for a deleted cell is used
  only when no cell of the file matches.
- **A file that is not faithful** gives a warning when it is opened: the
  first save writes the whole file in the layout that was found.
- **The recovery journal needed no change**, as designed. A test kills the
  engine with a cell unsaved, recovers it in another engine, and saves: only
  the typed line differs in the file.

Verified:

- `tests/test_notebook_saving.py` (21), through `HeadlessUI`: a change to a
  cell saved, with only that line of the file changed; a save with no change
  leaving the same bytes; cells typed in and deleted as text, and undo
  bringing a cell back with its record; trailing spaces kept; a file that is
  not faithful; JSON refused while there are unsaved changes; a revert of a
  changed notebook; `diff.with_file`; the journal; the git marks; `git.diff`
  and a hunk at the cursor; `git.discard`. Five were added for the review
  of this stage: trimming when the buffer itself is set to trim; a cell
  that only the file has, and one that only git has, taken from a
  comparison with its outputs; a typed cell and a changed cell of a
  notebook without ids that are no difference once saved. Two more are of
  cells without ids whose texts were exchanged, before and after a save,
  and two of cells with the same text: one deleted, and two that changed
  places.
- `tests/test_notebook_format.py` (1 more): records kept from a backup.
- The whole Python suite was run.

Not built in stage 2:

- **`files.restore_backup` was not driven through its prompt** for a
  notebook. What it calls is tested (`text_of` with `learn`).
- **Project search reads files**, so a match in a notebook that is not open
  is a line of JSON, and one in an open buffer with unsaved changes is a
  line of a cell.
- **The diff of what is staged** (`git.diff` with `staged`) is of JSON,
  because neither side is the buffer.
- **Saving a notebook under another name** writes a notebook, whatever the
  name ends with.
- **A typed cell has an `id` that depends on its place.** A cell that has
  no record is saved with an `id` made from its place and its text. When
  a cell is put in above it, its `id` is another at the next save, and
  until then a comparison with the file shows its marker as changed. A
  cell command or a run gives such a cell a record and an `id` that stays.

### Stage 3: editing cells

Built as section 7 describes. These points add to it.

- **Every cell command is one change of text**, so one undo takes it back.
  The exception is the clearing of outputs, which changes no text: the
  buffer becomes modified (`Buffer.touch`), and undo does not bring the
  outputs back.
- **A deleted cell goes to the kill ring** with its marker line. A yank
  puts it back with its outputs, because the handle in the marker still has
  its record. What is killed is whole lines, to be yanked at the start of
  the line that another cell begins on. The only cell of a notebook is
  killed as the text that it is, with no line break after it, so that a
  yank into the empty buffer gives the cell as it was.
- **A new cell has the kind of the cell that the cursor is in**, and an
  `id` of its own in a notebook of format 4.5 or later.
- **A cell that changes kind keeps its record.** The outputs of a code cell
  that is made Markdown are not drawn and not written. They are drawn again
  if the cell is made code again before the buffer is killed.
- **A cell command puts the markers in order first.** Text above the first
  marker gets a marker. A cell whose marker has the handle of a cell before
  it, which is what a cell copied as text has, gets a handle of its own.
  Without this, a command that moved or deleted the first of the two gave
  its outputs, its metadata and its `id` to the copy.
- **Outputs are not cleared in a buffer that is read-only.** The check is
  made before any record is changed.
- **The mode of a notebook is made for its language** (`for_language`): one
  class for each language, with that language's syntax table and options. A
  new line in a code cell is indented as the language's mode indents it. In
  a Markdown or raw cell it gets the indentation of the line before.
- **The syntax table has a barrier** (`Syntax.barrier`): the scanner starts
  again as code at a line that begins with the marker prefix. A string or a
  comment that is left open in one cell does not reach the next, for
  bracket matching and for the commands that ask what a position is in.
- **The outline of a notebook is the headings of its Markdown cells.**
- **Search, several cursors and undo needed no change**, because the
  notebook is one buffer.

Verified:

- `tests/test_notebook_editing.py` (21), through `HeadlessUI`: each command
  by its effect on the text and on the saved file; undo and yank of a cell;
  the last and the only cell; the prompt for a kind; clearing; text with no
  marker; indentation in each kind of cell; an open string; the outline; a
  search that selects a word in three cells, typing at the three cursors,
  and one undo. Four were added for the review of this stage: a read-only
  notebook; a copy that is moved above its original, and one whose
  original is deleted; the only cell deleted and yanked.
- `tests/test_highlighting.py` (1 more): the barrier in the scanner.
- The whole Python suite was run, and the benchmark of key latency, because
  the scanner is on that path.

Not built in stage 3:

- **Undo does not bring back outputs that were cleared.**
- **A cell that is yanked at the end of the buffer** needs a new line to be
  yanked on, and its text then ends with a line break that it did not have.
  The killed text is right for the start of a line, not for the end of one.
- **A cell command acts on the cell of the primary cursor only**, whatever
  number of cursors there is.
- **No command copies a cell** or moves one by more than one place. The
  text commands of a buffer do both.
- **The Electron frontend was not changed**, so the smoke test was not run
  for this stage.

### Stage 4: running

Built as section 8 describes. These points add to it or differ from it.

- **The helper is given the specification, not its path.** The engine reads
  `kernel.json` and sends what it read. A specification in an environment
  that names its program `python` is given that environment's Python,
  because the engine's own path may lead to another.
- **The kernel is ready when both of its channels answer.** The helper asks
  the kernel who it is four times a second. It says `ready` when the answer
  has come and a message about one of those requests has come on the
  channel that carries outputs. That channel drops what is sent before it
  is connected. A run started on the answer alone lost its outputs and was
  never seen to end, which a first version did against a real kernel.
- **A wait for a message of the kernel has a limit**, a tenth of a second,
  and is then begun again. `jupyter_client` sends a request through another
  handle on the channel's socket, and a send can take the wake-up for a
  reply that has just arrived. A wait with no limit then never ended: about
  one time in four, under load, a run that was started the moment the
  kernel was ready was not seen to end. A trace of the helper's messages
  showed the outputs arriving and the reply missing.
- **Nothing but the helper writes to the engine's pipe.** The helper keeps
  the pipe for itself and gives the kernel another, whose text arrives as
  `log` events. A kernel that prints to its own output cannot break a line
  of JSON. The last line of the log is the reason that is shown when a
  kernel stops.
- **Which Python runs the helper** (N15) is found by trying: the option
  `notebook_python`, the Python that the specification names, the Python of
  the extensions environment, and the engine's own. A Python that has no
  `jupyter_client` ends with status 3, and the next one is tried.
- **The choice of kernel** is kept in `notebook-kernels.json` in the data
  directory, by the path of the notebook. `metadata.kernelspec` is written
  when a kernel is chosen, and `metadata.language_info` when the kernel
  answers, as Jupyter writes them. Both make the buffer modified.
- **No cell is run in a buffer that is read-only**, and no kernel is chosen
  for one. A run replaces outputs, which undo does not bring back.
- **One cell runs at a time.** The engine sends the next cell when the one
  before has ended, so an error or an interrupt empties the list of cells
  that wait. A cell that waits or runs shows `[*]`. The source that is run
  is the cell's text when its turn comes.
- **The outputs of the last run stay until the new run has one**, or ends
  with none. While a cell runs, the text of a stream is one string. When
  the run ends the outputs are put in the form that Jupyter writes: lists
  of lines for streams and for `text/*`, SVG and JavaScript data, keys in
  order. A cell that was run here and saved has the JSON that Jupyter would
  have written for it.
- **A cell that was made code is run as code.** Its record is the one that
  the file's Markdown or raw cell had, and it is given the outputs and the
  count of the run. They are drawn and written while the text says that the
  cell is code. If the change of kind is undone, the file gets the cell
  that it had, with its attachments and with no outputs.
- **A file that is read again while cells run** gives every cell a new
  record. A run goes on in the new record of its cell, with what it has
  shown so far, and a cell that waits still runs. A cell that the file no
  longer has is not run.
- **Outputs that are removed while their cell runs stay removed.** What the
  kernel sends after that is shown, and the run ends with those outputs
  only.
- **A display that is updated** (`update_display_data`) changes every output
  that was made with its name, in any cell. The names are forgotten when
  the kernel is started again, stops or is replaced: another kernel may use
  a name again, and must not change what the old one drew.
- **A stream over `notebook_output_limit`** loses its oldest text, and
  begins with a line that says so. That line is saved with the output.
- **A request for input** opens a prompt in a frame that shows the
  notebook. A prompt that is closed leaves the kernel waiting, and
  `notebook.answer_input` opens it again. The prompt is masked when the
  kernel asks for a password. The prompt that a request opens is told
  which notebook asks, so two notebooks that ask at once each get a prompt.
- **The end of a kernel.** A buffer that is killed asks the helper to shut
  the kernel down, and kills the helper after ten seconds. When the helper
  ends with any status but 0, the engine kills the kernel's process group
  itself, by the number that the helper gave. This covers an engine that
  stops, which kills its child processes without asking. A kernel is in a
  session of its own and would otherwise go on. The helper says the number
  in `started`, as soon as the kernel's process is there and again after a
  restart, because the engine may stop before the kernel has answered.
- **The status bar** has an item for the kernel of the focused notebook:
  its name and `starting`, `idle`, `busy` or `dead`. A click chooses another
  kernel. `Mode.status(buffer)` is how a mode adds items; no list of sources
  was needed. The helper is not listed with the running tasks.
- **A picture that no cell draws any more is forgotten** when a run ends and
  when outputs are cleared: `Resources.forget`, and `["resource_forget", id]`
  to each frame that was sent it (ENGINE 4.3). Both frontends let go of
  what they kept.
- **`rig/notebook/helper.py` is written for Python 3.9**, and ruff is told
  so, because the Python that has `jupyter_client` may be old.

Verified:

- `tests/test_notebook_kernel.py` (34). Unit tests of the outputs, from the
  recorded messages of a real kernel and from messages written by hand: the
  form that Jupyter writes, streams, an error, a clear that waits, which
  data is split into lines, and the limit. A unit test of where kernels are
  found. Engine tests with a fake helper that replays the recording: a run
  drawn and saved; the prompt for a kernel and the choice kept; outputs as
  they arrive and an interrupt; cells in order and an error; run and
  advance; a cell that was typed, and text above the first marker; input,
  and a prompt closed and opened again; a read-only notebook; a restart; a
  kernel that dies and
  is started again; a Python without the client; the kernel stopped when
  the buffer is killed and when
  the engine stops, with a real process standing for the kernel. Two more
  use a helper that answers from a script, for messages that the recording
  lacks: a display that a later run changes, and a prompt for a password.
  Five were added for the review of this stage: the environment of the
  editor's own Python; a run that the helper forgets; a display that is not
  changed after a restart; two notebooks that ask for input at once; and a
  kernel that has not answered yet when the engine stops.
- The tests of this file were run 24 times in a row with the real kernel
  after the wait was given its limit, with no failure. Before it, the test
  with the real kernel failed in 4 of 14 such runs.
- **One test with a real `ipykernel`**, skipped where there is none. It was
  run here with `ipykernel` 7.4 and `jupyter_client` 8.10 on Python 3.12: a
  cell ran in the notebook's directory, in a process that is not the
  engine's; a sleeping cell was interrupted; the kernel ended when the
  buffer was killed.
- `tests/test_notebook.py` (1 more): pictures forgotten when outputs are
  cleared.
- `npm run smoke`: one check more under `notebook.`. A cell is run with
  `C-<return>` against a stand-in for the helper, and its text, its picture,
  its count and the status bar's item are looked for in the page.

Not built in stage 4, and not verified:

- **Windows was not tried.** The helper uses only what Windows has, and the
  engine ends a kernel there by its process and not by its group.
- **A kernel that is not Python was not tried.** Its helper runs in the
  Python of `notebook_python`, of the extensions environment or of the
  engine, and one of them needs `jupyter_client`.
- **A kernel that interrupts by message** (`interrupt_mode`) is passed to
  `jupyter_client` as the specification says, and was not tried.
- **Outputs of a cell that arrive after its run has ended** (from a thread
  that the cell started) are dropped. The helper forgets a run when it has
  ended.
- **A prompt for input stays open when its cell is interrupted.** What is
  then typed in it is not sent.
- **No busy mark in the terminal frontend** beyond `[*]` and the status
  bar's item, and no progress of a run.
- **The smoke test does not start a real kernel**, because CI has none.

### Stage 5: completion and help from the kernel

Built in the popup of ALG-42 (doc/LSP.md 7), which that ticket merged first.

- **`notebook.complete`** asks the kernel for the completions at the cursor,
  with the text of the cell and the cursor's place in it. The list is in
  the frame's popup, at the start of the part of the name that the kernel
  says is replaced. Beside each candidate is what the kernel says that it
  is, where it says. Typing narrows the list to the candidates that begin
  with what is typed. `<down>`, `<up>`, `C-n` and `C-p` choose, `<return>`
  and `<tab>` take the chosen one, and `<escape>`, `C-g` and any other
  command close the list. Taking a candidate is one change for undo. The
  candidate replaces the whole part that the kernel named, which may go on
  after the cursor, to the end of the line at most.
- **`notebook.help`** asks the kernel what it knows of the name at the
  cursor and shows its text in a popup there, without the colours. Any
  other command closes it. At most 40 lines are shown.
- **A kernel that runs a cell is not asked.** It answers such a question
  when the cell has run, so the command says that the kernel is busy. The
  kernel counts as busy from the moment that a cell is sent to it, which is
  a moment before it reports that it is. A question that is not answered
  in five seconds is given up.
- **No kernel is started by these commands.** A notebook that has none is
  told that a run starts one.
- **The answer is dropped if the text or the cursor changed** while the
  kernel was asked.
- A language server is not asked for a notebook. The notebook's mode is
  not a mode that a server is listed for.

Verified:

- `tests/test_notebook_kernel.py` (8 more, 42 in all), with the fake helper
  and answers recorded from a real kernel: a list narrowed and taken; a
  completion that replaces part of a name, and the part after the cursor
  too; the list closed by leaving the
  name, by another command and by text that nothing matches; the help
  text; a notebook with no kernel, the marker of a cell, a place that the
  kernel has no answer for, and a busy kernel; a kernel that was sent a
  cell and has not reported it yet; a question that is not answered.
- The test with a real `ipykernel` also completes `os.getp` to `os.getpid`
  and asks for its help. It was run here.

Not built in stage 5, and not verified:

- **No completion while typing.** The list opens when it is asked for.
- **With several cursors** the candidate goes in at the primary cursor only.
- **The popup was not looked at in a window for a notebook.** The smoke
  test draws the same popup for a language server (ALG-42), and this stage
  changes neither the frontend nor the protocol.
- **A kernel that is not IPython** may answer with other places or no
  kinds. The commands use only what the Jupyter protocol requires.

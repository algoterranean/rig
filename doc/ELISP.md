# Elisp interpreter: a report on feasibility and payoff

Status: report, 2026-11-29 (ALG-18). Nothing was added to the engine. The
measurements in sections 3, 4 and 5 were made for this report, and section
10 says how to repeat them.

The ticket asks whether Rig should include an interpreter for Emacs Lisp, so
that code written for Emacs runs in Rig in a way that keeps the intent of
the original code. It asks three things: whether the idea is reasonable,
whether it is technically feasible, and whether the payoff is worth the
cost.

## 1. The recommendation is not to build it

An interpreter for the Elisp *language* is feasible and small, but it runs
nothing that a user wants. Running a package that was written for Emacs
needs a second Emacs inside Rig: 1,426 primitives, 708 variables that the C
code consults, and 189,380 lines of GPL Lisp that are loaded before any
package is. It also needs an emulation of the display and command model
that Rig left out on purpose. The packages that people would most want are
the ones that need all of it.

| Question | Answer | Why |
|---|---|---|
| Is it reasonable? | No, as a part of the core. | It reverses two decisions: "Running Elisp, or API compatibility with Emacs" is a non-goal of `ENGINE.md` section 1, and "Extensions in other languages" is a non-goal of `EXTENSIONS.md` section 1. It also brings GPL code into an MIT project (section 6). |
| Is it technically feasible? | The language is, in weeks. Running real packages is not, at a cost that this project can pay. | Sections 2 to 5. Four other projects have tried it with more freedom than Rig has. The two that started from nothing do not yet claim to run mainstream packages (section 7). |
| Is it worth the payoff? | No. | The work that a partial interpreter saves is the work that is cheapest to do by hand. The valuable packages need the complete emulation (section 8). |

Section 9 lists three cheaper ways to get most of the benefit: port packages
to Python, call a real Emacs for batch work, and import data such as themes
and key bindings.

## 2. Running a package needs four layers, and only the first is small

"An Elisp interpreter" is the first row of this table. A package needs all
four rows.

| Layer | What it is | Size, measured on Emacs 30.2 | Estimate of the work |
|---|---|---|---|
| 1. The language | The reader, 22 special forms, macros, lexical and dynamic binding, buffer-local variables, conditions, and the data types: conses, symbols, strings, vectors, hash tables, char-tables, records, markers. | 336 primitives in `data.c`, `fns.c`, `eval.c`, `alloc.c`, `lread.c`, `print.c` and `floatfns.c`. | Three to six weeks. |
| 2. The standard library in Lisp | `subr.el`, `simple.el`, `files.el`, `cl-lib`, `pcase`, `seq`, `macroexp`, `backquote` and the rest of what Emacs loads before the user's first key. | 136 files, 189,380 lines, 7,020 functions and 273 macros. | Not to be rewritten: it is too large, and it is GPL. It has to be loaded from a copy of Emacs (section 6). |
| 3. The primitives | The functions that Emacs implements in C. | 1,426 functions and 708 variables (section 3). | Many months. The work cannot be reduced to a small subset (section 4). |
| 4. The editor model | What the primitives assume: one current buffer with a point, text properties, windows that the engine can measure, a command loop that can block. | Not countable. Section 3 lists the differences. | Never complete. Each difference is a place where a package behaves wrongly. |

The second layer decides the size of the third. The source of the 136
preloaded files refers to 1,031 of the 1,426 primitives, which is 72%. That
is a count of references, and not of calls that are made while the files
load. An interpreter can load a file whose functions call primitives that
do not exist yet, and each such function then fails when it is first
called. So the standard library can be loaded early, but it works only as
far as the primitives under it exist. Juicemacs is at that stage (section
7).

## 3. Emacs's primitives assume an editor that Rig decided not to be

The 1,426 primitives of Emacs 30.2 on macOS divide by area as follows. The
areas are a grouping of the C source files that was made for this report.

| Area | Primitives | Source files | What Rig has for it |
|---|---|---|---|
| Language and data | 515 | `data.c`, `fns.c`, `eval.c`, `alloc.c`, `charset.c`, `floatfns.c`, `lread.c` and 21 more | Nothing. It would all be new, but it does not touch the editor. |
| Buffer text | 309 | `editfns.c`, `buffer.c`, `search.c`, `syntax.c`, `textprop.c`, `treesit.c`, `coding.c` and 7 more | Buffers, markers, spans and syntax tables with a different shape. |
| Display, windows and frames | 353 | `window.c`, `frame.c`, `xfaces.c`, `xdisp.c`, `font.c`, `nsfns.m` and 9 more | A frontend in another process. The engine has no pixels and no columns. |
| Keys, commands and minibuffer | 94 | `keyboard.c`, `keymap.c`, `minibuf.c`, `callint.c`, `macros.c` | Keymaps that are close to Emacs's. A command system that is not. |
| Files and processes | 155 | `fileio.c`, `process.c`, `gnutls.c`, `dired.c` and 3 more | `ed.run`, `ed.spawn` and Python's standard library. |

The table below gives the differences in the editor model that matter most.
A shim is the code that would stand between the Elisp primitive and Rig.

| Emacs assumes that | Rig decided that | What a shim can do |
|---|---|---|
| There is a current buffer with a point, and every text function acts on it. | There is no implicit buffer or point; edits take positions or a `Cursor` (D7). | Keep its own current buffer and point. This difference is cheap. |
| Positions are 1-based. | Positions are 0-based code points (D6). | Add one. This difference is cheap. |
| There is one point, a mark and a region that may be inactive. | A window has a list of selections, and there is no mark (D16). | Show the Elisp code the first selection only. A command from Emacs then ignores the other cursors. |
| Text carries properties, in buffers and in strings, and they are copied with the text. | "There are no Emacs-style text properties that travel with copied text" (`ENGINE.md` 5.4). | Implement properties on Lisp strings, and keep a layer of spans in step with them. Faces, invisible text, clickable text and `font-lock` all depend on this. |
| A function can stop in the middle and wait for the user: `read-string`, `completing-read`, `y-or-n-p`, `sit-for`, `recursive-edit`. | There is no nested event loop, and a prompt is an `await` (D2, D3). | Run Elisp on a thread of its own and pass the ownership of editor state back and forth, as the debugger does (D18). `ENGINE.md` section 15 already lists that hand-over as a risk, and this would be a second one. |
| The engine can measure the display: `window-width`, `current-column`, `vertical-motion`, `pos-visible-in-window-p`, `posn-at-point`. | The frontend owns layout, and the engine asks it for geometry (D5). Fonts may be proportional. | Make each call a round trip to the frontend. A package that draws a popup or a table in columns of characters is wrong with a proportional font. |
| A package decides where its buffer is shown: `display-buffer`, `pop-to-buffer`, `split-window`, window configurations. | A command names a role, and a table maps roles to places (D26). | Map the calls to roles. The saving and restoring of window configurations has no equivalent. |
| The command loop is visible: `this-command`, `last-command`, `unread-command-events`, `post-command-hook`, `interactive` codes. | Commands are coroutines with declared parameters, and foreground commands run in a lane (D2). | Emulate the variables around each Elisp command. Modal editing packages depend on the details. |
| Highlighting is `font-lock`: regular expressions and a syntax table, applied as text properties. | Highlighting is a small table and tree-sitter, applied by a decoration provider (D21). | Run `font-lock.el` itself on the emulated text properties. It is the slowest path (section 5). |
| Regular expressions have Emacs's syntax, and `\s-` and `\sw` depend on the buffer's syntax table. | Search uses Python's `re` (`Buffer.search`). | Translate each expression, and write a matcher for the constructs that `re` lacks. Match data and `case-fold-search` come too. |
| Behaviour is set by binding variables: `inhibit-read-only`, `default-directory`, `case-fold-search`, `deactivate-mark`. | Behaviour is set by options and arguments. | Honour each variable in the shim. There are 708 that C code consults, and one package uses between 6 and 110 of them (section 4). |
| A string may hold raw bytes, and a coding system converts it. | Text is `str`, and bytes are `bytes`. | Carry a flag on each Lisp string. `coding.c` has 32 primitives. |
| A buffer can be narrowed to a part of itself. | `ENGINE.md` describes no narrowing. | Keep the limits in the shim, and apply them in every text primitive. |

Some parts are close. Keymaps with prefix keys, major and minor modes,
hooks, buffer-local settings and overlays all have a near equivalent in Rig,
because `ENGINE.md` kept the Emacs data model "where it is proven". Those
parts would be mapped in days. They are not where the cost is.

## 4. Real packages use the whole surface, so no small subset is enough

Fourteen packages were measured: nine from GNU ELPA and NonGNU ELPA, and
five that are part of Emacs 30.2. For each, the table counts the distinct
Emacs primitives that the source calls directly, by area, then the distinct
functions and macros of the preloaded Lisp that it calls, and the distinct C
variables that it mentions. Lines include comments.

| Package | Lines | Primitives | Language | Buffer text | Display | Keys | Files | Preloaded Lisp | C variables |
|---|---|---|---|---|---|---|---|---|---|
| dash 2.20.0 | 4,229 | 91 | 89 | 2 | 0 | 0 | 0 | 43 | 6 |
| vertico 2.15 | 2,577 | 169 | 88 | 42 | 19 | 17 | 3 | 119 | 34 |
| corfu 2.16 | 2,749 | 165 | 88 | 41 | 29 | 7 | 0 | 137 | 51 |
| transient 0.13.9 | 5,852 | 168 | 97 | 27 | 18 | 19 | 7 | 161 | 36 |
| eglot, with jsonrpc | 5,372 | 218 | 110 | 71 | 5 | 10 | 22 | 143 | 28 |
| consult 3.10 | 7,151 | 262 | 130 | 77 | 21 | 22 | 12 | 219 | 50 |
| python.el | 7,256 | 223 | 94 | 89 | 2 | 10 | 28 | 146 | 31 |
| company 1.3.1 | 9,385 | 281 | 120 | 85 | 37 | 22 | 17 | 158 | 57 |
| dired, with dired-aux and dired-x | 10,509 | 262 | 108 | 95 | 16 | 12 | 31 | 217 | 34 |
| markdown-mode 2.8 | 10,693 | 220 | 90 | 99 | 12 | 9 | 10 | 198 | 33 |
| evil 1.15.0 | 22,005 | 344 | 131 | 117 | 44 | 43 | 9 | 293 | 69 |
| magit 4.7.2, with magit-section, with-editor and transient | 44,066 | 394 | 151 | 114 | 51 | 31 | 47 | 360 | 91 |
| calc | 55,512 | 290 | 148 | 75 | 21 | 33 | 13 | 168 | 50 |
| org | 146,548 | 456 | 186 | 153 | 44 | 31 | 42 | 444 | 110 |

Four results follow from the table.

- **The smallest useful package already needs every area.** Vertico is 2,577
  lines, and it calls 169 primitives directly: 42 for buffer text, 19 for
  display and 17 for keys and the minibuffer.
- **The packages do not share one small core.** Together the fourteen call
  680 of the 1,448 primitives and special forms, which is 47%. Each new
  package adds primitives that the others did not need.
- **The direct count is the smaller part.** A package also calls between 43
  and 444 functions of the preloaded Lisp, and that Lisp refers to 1,031
  primitives.
- **Only a pure library stays inside the language.** Dash needs 89 language
  primitives and 2 others. A library such as dash has no use by itself: it
  exists to be called by the packages in the other rows.

A package also loads more of Emacs's Lisp when it starts. `(require 'org)`
in a fresh Emacs loads 51 more files with 89,086 lines, and
`(require 'eglot)` loads 47 files with 64,035 lines, both on top of the
189,380 preloaded lines.

## 5. A Python interpreter is 60 times slower than Emacs's bytecode

Two small functions were timed in Emacs 30.2 and in three evaluators written
in Python for this report. `fib` is a recursive Fibonacci function, called
with 30, and it measures function calls and arithmetic. `lst` builds a list
of 3,000,000 conses in a loop and then sums it. The machine is an Apple M3
Max, and Python is free-threaded 3.15, the build that Rig runs on.

| Evaluator | `fib` 30 | `lst` 3,000,000 |
|---|---|---|
| Emacs, interpreting the source | 0.77 s | 0.63 s |
| Emacs, bytecode | 0.06 s | 0.15 s |
| Python, walking the tree of conses | 3.6 s | 8.6 s |
| Python, each form compiled once to a closure | 0.95 s | 2.3 s |
| Python, the Elisp translated to Python source | 0.06 s | 0.48 s |

Packages run in Emacs as bytecode or as native code, so bytecode is the
speed that users are used to. A tree-walking interpreter in Python is about
60 times slower than that on both functions, and compiling to closures is
about 16 times slower. Only a translation to Python source, which CPython
then compiles, is close: equal on calls and 3.2 times slower on the loop
with conses.

So the interpreter would have to be a compiler from Elisp to Python, with
macro expansion before it. That is feasible with the `ast` module. The
translated code in the table is the best case, because it leaves out what a
correct translation must add: dynamic binding, the check for a quit, type
errors raised as Elisp conditions, and arithmetic on markers. Native code in
Emacs is faster again than bytecode. It could not be measured, because
`libgccjit` cannot link in the shell that this work ran in.

The primitives are a separate cost that was not measured. `re-search-forward`
would run at the speed of C, because Python's `re` is written in C. A loop in
Lisp over `char-after`, `forward-char` and `looking-at` would not: each call
is a few nanoseconds in Emacs, and it would be a Python function call into a
text store that is pure Python (D10). `font-lock` and indentation are loops
of that kind.

## 6. The licence puts the interpreter outside the core

This section is a reading of the licences by the author of the report, who
is not a lawyer. It follows the position of `THEMES.md` section 9.

Emacs is GPL-3.0-or-later. Rig is MIT (D15), and its standing rule is that
nothing is copied from Emacs, code or documentation (`IMPLEMENTATION.md`
1.2). Three consequences follow.

- **The standard library cannot be in the wheel.** The 189,380 preloaded
  lines are GPL, and no package runs without them. They would be read from
  an Emacs that the user has installed, or shipped in a separate GPL
  package. Juicemacs needs a built GNU Emacs for the same reason.
- **The primitives are hard to write without deriving from Emacs.** A
  package depends on the exact behaviour of each primitive, and the
  reference for exact behaviour is the C source. Translating that source
  into Python makes a derived work. Rune, Juicemacs and NEO Emacs are all
  GPL-3.0.
- **The result would be a GPL extension.** Almost every Emacs package is
  GPL. MIT is compatible with the GPL, so a GPL interpreter can be loaded
  into the MIT engine, and the combination is then distributed under the
  GPL's terms. The interpreter would be a package of its own, such as
  `rig-elisp`, which is the arrangement that `THEMES.md` section 9 names as
  the alternative for GPL themes.

The FSF's FAQ on the GPL has two entries on interpreters, "If a programming
language interpreter is released under the GPL" and "If a programming
language interpreter has a license that is incompatible with the GPL". Their
wording was not read again for this report, because `gnu.org` refused
connections on the day. They should be read before any decision that depends
on this section.

## 7. Others have tried, and the ones that run packages kept Emacs

The table gives four projects as their own pages described them on
2026-11-29. No Elisp interpreter in Python was found: the search found
parsers for Elisp data, and bridges that send code to a running Emacs.

| Project | Approach | State, in its own words |
|---|---|---|
| Guile-Emacs | Emacs itself, with its Lisp engine replaced by Guile. The C core, the display and the Lisp tree stay. A prototype was reported in 2014, and the project was relaunched in 2024. | The EmacsConf 2024 talk says that "Guile Elisp is usually about half as fast as ordinary Elisp", and that the rebase onto Emacs 30 "boots correctly and can be used for interactive debugging". |
| NEO Emacs (`eval-exec/neomacs`) | It calls itself "a hard fork of GNU Emacs". The C core is replaced by Rust, and the Lisp tree is kept and synced to Emacs 31.1. 29,956 commits. | The Elisp runtime is "refactoring, testing, improving", and compatibility with its oracle test suite is "~95%, closing the last gaps". |
| Rune (`CeleritasCelery/rune`) | A new core in Rust. It loads the Lisp files of Emacs 29.1 and runs Emacs's own bytecode compiler. 1,650 commits. | "The project is still at a very early phase." The goal is "basic editing functionality in a minimal GUI". |
| Juicemacs (`gudzpoz/Juicemacs`) | A new core in Java on GraalVM Truffle, with a JIT compiler. It needs a built GNU Emacs for the Lisp files. 347 commits. | "A work-in-progress Emacs implementation." It has an "experimental slowish pdump", and a run "usually stops when `top-level` tries to use unimplemented UI subroutines". |

Three things in the table bear on Rig.

- **Every one of them is Emacs with another engine.** Each keeps Emacs's
  Lisp tree and Emacs's editor model, with its point, its text properties
  and its display. None is a different editor that also runs Elisp, which
  is what the ticket describes. Rig would have the differences of section 3
  to bridge as well.
- **The two that run packages kept the most.** Guile-Emacs kept the C core,
  and NEO Emacs is a fork that replaced the core in place, with tests
  against the original as an oracle. The two that began from an empty
  repository do not yet claim to run a mainstream package.
- **All of them compile to something fast.** Their targets are Guile's
  compiler, Rust, and a JIT on the JVM. Rig's target would be CPython.

## 8. The payoff is in the packages that need the most emulation

The table takes the kinds of Elisp code that a user might want to bring to
Rig, and gives what each needs and what serves the same purpose at a lower
cost.

| What a user wants to run | What it needs | What costs less |
|---|---|---|
| Themes | Data only. | Done: `THEMES.md` ports fourteen theme packages as data. |
| Magit | All four layers, with text properties, sections that fold, `transient` and processes. 44,066 lines. | The git status in the details sidebar, extended in Python. |
| Org | All four layers, with `font-lock`, invisible text and its own parser. 146,548 lines. | A real Emacs in batch mode for export and tangling (section 9), and a native mode for editing. |
| Vertico, Corfu, Company, Consult | The internals of the minibuffer, overlays, `post-command-hook`, and popups measured in columns. | Rig's own minibuffer, chooser and search field (`SEARCH.md`). |
| Evil | The command loop in detail: 43 primitives for keys, and 69 C variables. | A modal editing extension written for Rig's selections. |
| Language modes | `font-lock`, syntax tables and indentation code. | Tree-sitter grammars, which highlight forty-four languages (`GRAMMARS.md`), and highlighting from tables for the others. |
| Eglot | Processes and JSON, which are the easy part, and then Flymake, ElDoc, Xref and completion, which are not. | A language server client in Python on the engine's JSON-RPC code (D4). |
| Small commands from an init file | The language and a few text primitives. | Porting each by hand. A command of twenty lines takes minutes. |
| An init file's settings and key bindings | A reader for Elisp data. | An importer (section 9). |

The rows in which an interpreter would save the most work are the rows that
need the complete emulation. The rows that a partial interpreter could run
are the rows that are cheap to port.

The costs continue after the first version.

- **Emacs adds primitives and Lisp functions in each major release.**
  Packages start to use them soon after, and the emulation would have to
  follow.
- **Users would expect whole packages to work.** A package that loads and
  then fails in one command in ten is worse than no package, and each such
  failure would be reported to Rig.
- **Rig's own tools do not reach Elisp.** Live evaluation, the debugger, the
  ownership record of `EXTENSIONS.md` X5 and the API manifest all work on
  Python. Each would need a second implementation, or Elisp code would be
  opaque to them.
- **Two extension languages divide a small community.** `ENGINE.md` section
  1 has "no private core" as a goal: users extend the editor in the language
  that it is written in. A package that runs through the shim uses neither
  multiple cursors nor `await`, so it is a second-class extension.

## 9. Three cheaper routes give most of the benefit

1. **Port packages to Python** and write down how. Section 3 is the start
   of a porting guide: for each Emacs idiom, the Rig equivalent. A port uses
   multiple cursors, `await` and proportional fonts, which an interpreted
   package cannot. A coding agent can do most of a port from the Elisp
   source, and Rig already highlights Elisp. The licence still applies: a
   port that is made from the source of a GPL package is probably a derived
   work, so it is published as a GPL extension.
2. **Call a real Emacs for batch work.** `emacs --batch` under `ed.run`
   gives exact behaviour for work that takes text in and gives text out: Org
   export and tangling, Calc, a formatter that only exists as an Emacs mode.
   It needs no interpreter. It needs Emacs on the user's machine, and it
   belongs in an extension.
3. **Import data, not code.** Themes are done. Key bindings, abbreviations
   and snippets in an init file are data that a small reader can extract.
   An importer would turn `global-set-key` and `setq` forms into lines for
   `init.py`, and list what it could not convert.

If Elisp is wanted later in spite of this report, the form with the least
risk has four properties. It is an extension under the GPL and not a part
of the core. It compiles to Python and does not interpret (section 5). It
reads the standard library from an installed Emacs (section 6). It promises
only the language and the primitives that do not touch the display. That
form would run libraries and batch code, and it would not run any package
in the table of section 8 except the small commands.

The decision should be looked at again if one of these becomes true: users
ask for one particular package that cannot be ported, or one of the
projects in section 7 publishes a test suite for the primitives that a
shim could be checked against.

## 10. How the numbers were measured

Emacs is GNU Emacs 30.2 from Homebrew on macOS, started with
`emacs -Q --batch`. The scripts are in the description of the pull request
for ALG-18, and they are not in the repository.

- **Primitives and variables** were counted with `mapatoms` in a fresh
  Emacs. A primitive is a symbol whose function satisfies
  `subr-primitive-p`, and its source file comes from `help-C-file-name`. A
  build for another window system has a few more or fewer.
- **Preloaded Lisp** is the files of `preloaded-file-list`, with their lines
  counted in the installed `lisp/` directory.
- **The package census** reads each source file with `read` and evaluates
  nothing. It collects the symbols in the first position of a list or
  inside `quote` or `function`, and it keeps those that Emacs defines. The
  count is too high where a package uses a function's name as a variable.
  It is too low where a macro expands into a call that the source does not
  show. Test files were left out.
- **The load of a package** is the difference in `load-history` before and
  after `require`.
- **Speed** was measured with `benchmark-run` in Emacs and
  `time.perf_counter` in Python, as the best of two or three runs. The
  three Python evaluators implement only the forms that the two functions
  use, so they are faster than a complete evaluator would be.

# Implementation plan

Status: plan written 2026-11-27. Steps 1 to 11 and Gates A to D done; step 12
is in hand. Steps 13, 14 and 15 are deferred (decided 2026-11-27): they are not
to be started until the user says so. See the progress log (section 9).

This is the working checklist for building Rig. It puts the stages of the
five design documents into one order and says, for each step, what to read,
what to build, how to tell it is done, and what must be checked before going
on. The design documents remain the specification:

| Document | Covers | Stage prefix |
|---|---|---|
| ENGINE.md | Engine core and the RPC protocol | Stage 0 to 7 |
| FRONTEND.md | Electron frontend | F0 to F5 |
| EXTENSIONS.md | Extensions and packaging | X0 to X4 |
| DISTRIBUTION.md | Packaging, signing, updates | P0 to P5 |
| STABILITY.md | API and protocol stability | T0 to T5 |

## 1. How to use this document

- Work one step at a time, in order. Do not start a step until the previous
  step's "Done when" holds and any gate after it has been passed.
- Before starting a step, read the sections listed under "Read first". They
  are the specification; the checklist here is an index into them, not a
  replacement.
- Tick a box when the item is built and tested, not when it is started.
- When what was built differs from the design, change the design document in
  the same commit and add a line to the progress log (section 9). A design
  document that no longer describes the code is a bug.
- Make one commit at the end of each step, containing the code, the ticked
  boxes and the progress log row.
- If something in a design document turns out to be wrong or missing, stop
  and fix the document first. Section 8 records the cases found so far.

### 1.1 Done, for every step

- [ ] Tests for the step pass on the free-threaded 3.15 build.
- [ ] The whole existing suite still passes.
- [ ] The GIL is still disabled after engine startup with no optional
      packages (ENGINE 12).
- [ ] Type checking is clean in strict mode.
- [ ] From step 2 on: the API manifest is regenerated and committed
      (STABILITY 3.4).
- [ ] The step's "Runnable" scenario has actually been run by hand once.
- [ ] Progress log updated.

### 1.2 Standing rules

- Python is free-threaded CPython 3.15 or newer (ENGINE D13). The engine has
  no required dependency with compiled code.
- MIT licence. Nothing is copied from Emacs, code or documentation
  (ENGINE D15).
- Editor state is touched only by the owner thread (ENGINE D1). Every buffer
  mutator asserts this in tests.
- Text mutation never awaits (ENGINE D2).
- Standard commands in `std/` use only the public API (ENGINE 12).
- Every new public name gets a stability marker, provisional until 1.0
  (STABILITY S4).
- Anything on the deferred lists (section 7) is not built, however close at
  hand it seems.

### 1.3 Repository layout

```
doc/                 the design documents and this plan
rig/             the Python package (ENGINE 12)
  frontends/         monolayout.py and tui.py
tests/
frontend/            the Electron application (FRONTEND.md), from step 4
packaging/           build and signing scripts (DISTRIBUTION.md), from step 13
pyproject.toml
```

Tooling (ENGINE 12): `uv` for
environments and locking, `pytest` and `hypothesis` for tests, `pyright` in
strict mode for types, `ruff` for linting and formatting.

## 2. Order at a glance

| Step | Stages | What exists afterwards |
|---|---|---|
| 1 | Stage 0, P0 | An engine process you can connect to and evaluate Python in; an installable wheel; CI |
| 2 | Stage 1, T0 | Buffers, markers, undo, files; the API manifest |
| 3 | Stage 2, T1 | A terminal editor you can view and type in; the protocol version check |
| 4 | F0, F1 | An Electron window showing and scrolling a file in proportional fonts |
| — | Gate A | The protocol's layout model is confirmed or corrected |
| 5 | Stage 3, T2 | A usable minimal editor: commands, keys, multiple cursors, prompts |
| — | Gate B | Typing latency is within budget |
| 6 | F2 | Typing and cursor motion in Electron |
| — | Gate C | Geometry requests work in wrapped proportional text |
| 7 | Stage 4 | Live evaluation |
| — | Gate D | The editor survives re-evaluating its own modules |
| 8 | Stage 5 | The debugger |
| 9 | Stage 6 | Modes, syntax, highlighting, splits, panels |
| 10 | F3, F4 | The full Electron interface |
| 11 | Stage 7, X0 | Processes, timers, the init file, project settings |
| 12 | X1 to X3, F5 | Installable extensions; frontend performance and themes |
| 13 | P1 to P3 | **Deferred.** A signed desktop app |
| 14 | X4, T4, T3, P4 | **Deferred.** Extension developer tools, release checks, updates |
| 15 | T5, P5 | **Deferred.** 1.0, then Windows |

## 3. Steps

### Step 1: engine skeleton and the wheel (Stage 0, P0)

**Read first:** ENGINE 3, 4.1, 4.2 (the `engine.*` rows), 4.8 ("Writing never
blocks"), 12, 13 (Stage 0). DISTRIBUTION 3.1, 5, 13 (P0).

**Build:**

- [x] `pyproject.toml`: name `rig`, `requires-python >= 3.15`, MIT, the
      `rig` console entry point; `LICENSE`; a short `README`.
- [x] Package skeleton following ENGINE 12, empty modules where needed.
- [x] `Editor`, and `ed` as a proxy to the current editor through a context
      variable, so tests can make their own.
- [x] Transport: listen on a Unix socket (directory 0700, socket 0600) and on
      stdio; newline-delimited JSON; a reader thread that posts to the loop;
      a writer queue so the main loop never blocks on the socket.
- [x] Socket path length check with the `/tmp/rig-<uid>/` fallback
      (DISTRIBUTION 5).
- [x] JSON-RPC layer: requests, responses and notifications in both
      directions, each side numbering its own ids; errors carry the Python
      exception type and traceback.
- [x] `engine.api_info`, generated from signatures and docstrings.
- [x] `engine.eval` into a scratch module. A plain `compile` and `exec` is
      enough here; the real pipeline is step 7.
- [x] `engine.call`, returning "no such command" until step 5.
- [x] The error wrapper (ENGINE 3): nothing evaluated can kill the engine.
- [x] `RIG_RPC_LOG`.
- [x] A Python client for tests: connect, call, collect notifications. This
      is the seed of `rig.testing`.
- [ ] CI: Linux and macOS on free-threaded 3.15, plus Windows as a
      non-blocking job; tests, type check, lint, the GIL check; build the
      wheel and install it into a clean environment. *Workflow written
      (`.github/workflows/ci.yml`) but never run: the repository has no
      remote. The same checks were run locally.*

**Done when:** start the engine on a socket, connect from a script, evaluate
`1 + 1`, and see an exception come back as an error with the engine still
running. A wheel built by CI installs into a clean environment and starts.

**Needs the user:** a distribution name that is free on PyPI, since `rig`
is taken there (EXTENSIONS 13), and a remote for the repository if CI is to
run.

### Step 2: text core and the API manifest (Stage 1, T0)

**Read first:** ENGINE 5.1, 5.2, 5.3, 5.4 (spans only), 5.5, 5.6, 5.8, 13
(Stage 1), 14 (unit, property and grapheme tests). STABILITY 3.1, 3.4, 10
(T0).

**Build:**

- [x] `TextStore` protocol and the chunked implementation, including the
      per-chunk UTF-8 byte lengths and `byte_of` / `pos_of_byte` (needed in
      step 9, cheap to do now).
- [x] `Buffer`, with every mutation going through `replace` in the order
      ENGINE 5.2 gives.
- [x] `Marker` with insertion gravity, weakly held; `Cursor`.
- [x] Grapheme boundary functions on `Buffer`, built on
      `unicodedata.iter_graphemes`, with the ASCII fast path and the
      one-line cache.
- [x] `buf.search`, on the cached snapshot.
- [x] Undo log with groups tagged by an invocation id (a counter for now;
      the dispatcher supplies real ids in step 5), linear undo and redo.
- [x] A minimal `Hook`, enough for `before_change` and `after_change`.
- [x] File read and write: decoding, line endings, write to temporary and
      rename, `before_save` and `after_save`.
- [x] Span layers: storage, tracking through edits, the property dict.
      Decoration providers wait for step 9.
- [x] The owner-thread assertion in every mutator, on in tests.
- [x] T0: `@stable` and `@provisional` markers; the manifest generator; the
      committed `api/manifest.json`; the CI check that regenerating it
      changes nothing.

**Tests:** property tests of the store, markers and undo against a plain
`str` model; `GraphemeBreakTest.txt` for the library's Unicode version; the
grapheme corpus of ENGINE 14.

**Done when:** over `engine.eval`, open a file, edit it, undo, save.
Changing a marked signature fails CI until the manifest is regenerated.

### Step 3: display and the terminal frontend (Stage 2, T1)

**Read first:** ENGINE 4.2, 4.3, 4.4, 4.6, 4.8, 5.4 (decoration providers),
8.2, 8.3, 8.4, 13 (Stage 2), 14 (view, pacing, reattach, frame tests).
STABILITY 5, 10 (T1).

**Build:**

- [x] `View` and `Window`; one window per frame for now.
- [x] Face registry and `face_define`.
- [x] The view builder: text, providers and spans merged into lines of runs.
- [x] Per-view tracking of which lines the frontend holds and their
      revisions; `lines` splices, including count-only splices outside the
      held range.
- [x] `win_info` with line count, wrap, gutter columns, margins, tab width;
      gutter marks in line attributes.
- [x] `selections` (one selection for now, sent as a list), `modeline`,
      `reveal`.
- [x] `view.viewport` handling, with the margin of extra lines.
- [x] `flush` with a sequence number, `view.ack`, one batch in flight per
      frame, the stalled-frontend rule.
- [x] Engine-to-client requests, with replies routed back to the awaiting
      coroutine; the `layout.*` calls as awaitable methods.
- [x] Frames: `ui.attach`, `ui.detach`, detach on connection loss, the
      reattach token, expiry, `FrontendGone`; `reset` and the full state
      sync; `ui.resync`.
- [x] `monolayout`: wrapping, wide characters, tab stops, scrolling, and
      answers to every `layout.*` request, in character cells.
- [x] The terminal frontend on top of `monolayout`.
- [x] The headless test client, with a screen model built on `monolayout`.
- [x] Hard-wired self-insert and cursor movement, to be replaced in step 5.
- [x] T1: the protocol integer and capability list in `api_info` and
      `ui.attach`; refusal on mismatch.

**Tests:** view tests; pacing tests; reattach tests; two clients on one
buffer. Start recording sessions for protocol conformance (ENGINE 14).

**Done when:** view and type into a file in a terminal; kill the client,
reattach, and find the same state.

### Step 4: Electron shell and one view (F0, F1)

**Read first:** FRONTEND 2, 3, 4, 5.1 to 5.4, 9, 12, 13 (F0, F1).
DISTRIBUTION 7 (the app starts its own engine).

**Build:**

- [x] `frontend/`: TypeScript project, pinned Electron, build and test
      scripts, lock file.
- [x] Main process: choose a socket path, start the engine as a child,
      connect, relay lines to the renderer over a `MessagePort`.
- [x] Preload with the minimal exposed surface; sandbox, context isolation
      and content security policy as in FRONTEND 9.
- [x] Renderer protocol client and the per-frame, per-view model.
- [x] Line rendering from runs; faces as generated CSS rules; `tab-size`;
      wrap modes.
- [x] Height index, virtual scrolling, scroll anchoring, placeholders for
      lines not held.
- [x] `view.viewport` reports; `reveal`.
- [x] Render on `flush`, acknowledge after paint, immediately when hidden.
- [x] `reset` and `ui.resync` on reload.
- [x] The security corpus test: hostile buffer text renders inert.

**Done when:** the app starts with no terminal involved, opens a large file,
scrolls it smoothly in a proportional font with a second face at a larger
size, and shows the same thing after the page is reloaded.

### Gate A: the layout model

The protocol's central bet is that the frontend owns layout (ENGINE D5). The
terminal frontend cannot test it. Before building the command system on top:

- [x] Scrolling a 100,000-line file never shows a placeholder for more than
      a frame or two at ordinary scrolling speed.
- [x] Editing near the top of a long wrapped file does not make the viewport
      jump.
- [x] The line-based `lines` splice was sufficient; note any event that had
      to be added or changed.
- [x] Any protocol change is made in ENGINE 4 and in both frontends now.

Record the outcome in the progress log, including "no changes needed".

### Step 5: the command system (Stage 3, T2)

This is the largest step. The sub-headings are a suggested order within it.

**Read first:** ENGINE 4.5, 5.7, 5.9 (table and scanner), 6, 7.1 to 7.7,
8.1, 8.5 (roles), 8.6, 11, 13 (Stage 3), 14 (selection, concurrency,
minibuffer, prefix, clipboard, context tests). STABILITY 3.5, 4, 10 (T2).

**Registries:**

- [x] `@command` with parameter annotations; the flat registry.
- [x] Every registry records the registering module (ENGINE D30), from the
      start.
- [x] `Option`, the lookup chain, `on_change`, pending values for
      undeclared options.
- [x] `Hook`, global and per-buffer, idempotent add, coroutine functions
      awaited; the standard hooks.
- [x] Key notation parser; `Keymap`; the lookup order of ENGINE 7.2.

**Dispatch:**

- [x] Command tasks; the lane; release and re-take of the lane around
      waiting for input.
- [x] Argument resolution, including `KeyText`.
- [x] Context variables: pinned in commands, looked up elsewhere, `NoFrame`,
      `ed.using` (ENGINE 7.7).
- [x] Cancellation: task cancel, and the 200 ms fallback interrupt from the
      reader thread.
- [x] Background commands, `ed.start_task`, `ed.tasks`.
- [x] Prefix arguments (ENGINE 7.6) and `last_command`.
- [x] Undo groups keyed by real invocation ids.

**Selections:**

- [x] `Selection`, `SelectionSet`, extending, normalisation with snapping to
      cluster boundaries, last selection.
- [x] Once-per-selection dispatch.
- [x] Jump list.
- [x] Kill ring; `clipboard.set` and `clipboard.get`; yank's rules.

**Minibuffers and messages:**

- [x] `Minibuffer` as a view; the prompt area and inline hosts; single-line
      and multi-line; `MinibufferMode`.
- [x] `ed.minibuffer.read`; the `Ask.*` annotations.
- [x] `Completer`, cancellation of a stale call, `popup_show`.
- [x] Named history lists.
- [x] `ed.message`, the `message` event, `*messages*`.

**Syntax, first layer:**

- [x] `Syntax` table and defaults; the scanner with its line-state cache;
      `BufferSyntax` answering from the scanner.
- [x] Word motion over clusters.

**Remaining protocol and commands:**

- [x] `input.text`, `input.paste`, `input.mouse` with click counts and
      areas, `input.drop`.
- [x] `ed.show` with roles, every role placed in the main area.
- [x] Menu registry and the `menu` event.
- [x] `new_frame` and `ui.open_frame`.
- [x] Standard commands: movement, selecting, adding and removing cursors,
      editing, kill and yank, undo and redo, files, buffers, run a command by
      name, `keyboard_quit`.
- [x] T2: `@deprecated`, one warning per calling module, command and option
      aliases with value migration.

**Done when:** a usable minimal editor in the terminal. A deliberately slow
command leaves the display live, keeps typed-ahead keys in order, and is
cancelled by `C-g`. Typing with three cursors edits three places and undoes
in one step.

### Gate B: latency

- [x] The benchmark of ENGINE 14 exists and runs in CI: `input.key` received
      to `flush` sent, for self-insert in a 10,000-line file.
- [x] 99th percentile under 5 ms on the reference machine.

If it fails: profile first. If the cost is in the text store or the view
builder, this is the point to consider the native replacement that ENGINE 16
defers, before more is built on the slow path. Re-run with highlighting on
at the end of step 9.

### Step 6: input and geometry in Electron (F2)

**Read first:** FRONTEND 5.5, 5.6 (prompt area, popup, messages), 6, 7, 8.1,
8.2, 13 (F2).

**Build:**

- [x] Key translation to the engine's notation; Option as Meta by default;
      `input.interrupt` with `C-g`.
- [x] `EditContext`: composition drawn locally, `input.text` on commit,
      cursor rectangle reported back.
- [x] Code point and UTF-16 conversion per line.
- [x] Position to pixels and pixels to position.
- [x] Selection and cursor layers for many selections; cursor animation
      with its cut-offs (FRONTEND F12).
- [x] Every `layout.*` request, including waiting for lines that are not
      held and the 250 ms error fallback.
- [x] The prompt palette, popup, and message strip.

**Done when:** edit with several cursors, move by visual line in wrapped
proportional text, and answer a prompt with completion, all in the Electron
window.

### Gate C: geometry

- [x] With a monospaced face and ASCII text, every `layout.*` answer equals
      `monolayout`'s (FRONTEND 12).
- [x] Vertical motion keeps its horizontal goal across lines of different
      heights and fonts.
- [x] One `layout.move` round trip, engine to engine, fits inside the
      keystroke budget.

### Step 7: live evaluation (Stage 4)

**Read first:** ENGINE 9 (all of it), 13 (Stage 4), 14 (live-patch tests).

**Build:**

- [x] The pipeline of ENGINE 9.1: parse, shift line numbers, split a trailing
      expression, compile with top-level `await`, execute, await if needed.
- [x] The namespace rule: a file's module, or the scratch module.
- [x] In-place patching of functions, decorated functions and classes, with
      a visible warning on every fallback to rebinding.
- [x] After evaluating a whole module, remove registrations it made before
      and did not make this time, using the ownership record.
- [x] `linecache` registration, so tracebacks and `inspect` see buffer text.
- [x] `keep` and `forget`.
- [x] Loading a module from disk goes through the same pipeline.
- [x] Commands: `eval_last_expression`, `eval_definition`, `eval_selection`,
      `eval_buffer`, `eval_expression`, `repl`.
- [x] The scratch buffer; the `*traceback*` buffer with a span per frame.
- [x] `describe_command`, `describe_key`, `describe_option`, `find_source`,
      `apropos`.

**Done when:** from the scratch buffer, redefine a built-in command and
rebind a key, and see both take effect on the next keystroke; jump to the
source of any command.

From here on, develop inside the editor where practical.

### Gate D: patching on real code

- [x] A script evaluates every module under `std/` and `modes/` with
      `eval_buffer` in a running engine, then runs the test suite inside
      that engine. It passes, with no fallback warnings that are not
      understood and noted.

### Step 8: the debugger (Stage 5)

**Read first:** ENGINE D1, D18, 7.7 (`C-g` while paused), 10 (all of it), 13
(Stage 5), 14 (debugger tests), 15 (the `sys.monitoring` and hand-over
rows).

**First:** confirm on the chosen Python build that `sys.monitoring` delivers
line events to a callback that blocks, that raising from a callback
propagates into the monitored frame, and that assignment through
`frame.f_locals` takes effect. Record the result.

**Build:**

- [x] The debug loop on its own thread; the single hand-over point for
      ownership of editor state; reply routing to the loop that asked.
- [x] Input routed to the debug loop while paused, including `C-g`.
- [x] Breakpoints as spans in a `debug` layer, with gutter marks; resolution
      to code objects; re-application after re-evaluation.
- [x] `sys.breakpointhook`.
- [x] Step, next, out, continue, including across `await`; abort.
- [x] The `*debug*` buffer; stack navigation; evaluation in the selected
      frame.
- [x] Post-mortem inspection from `*traceback*`; `debug_on_raise`.
- [x] The paused state shown in every frame's modeline.

**Done when:** set a breakpoint in a built-in command, press its key, step
through it while scrolling other buffers, change a local, continue.

### Step 9: modes, syntax, panels (Stage 6)

**Read first:** ENGINE 4.3 (panels, paragraph attributes, resources), 5.4,
5.9, 7.3, 8.2, 8.5, 13 (Stage 6), 14 (syntax and placement tests), 15 (the
tree-sitter row).

**First:** recheck tree-sitter on the free-threaded build (last checked
2026-11-24: no wheel, re-enables the GIL, the Python grammar failed to
import). Update the risk row in ENGINE 15 with the result.

**Build:**

- [x] `Mode`: major and minor, per-buffer instances, inheritance of keymaps,
      defaults and syntax tables, selection by pattern and interpreter line,
      generated toggle commands.
- [x] Fundamental, text and Python modes.
- [x] Decoration providers with per-line caching; the scanner as a provider.
- [x] The tree-sitter layer, optional: adapter with byte offsets,
      incremental reparse, first parse in a worker thread, error-node
      fallback to the scanner.
- [x] Python query files with the fixed capture vocabulary.
- [x] Commands: expression motion, expand and shrink selection, matching
      bracket, toggle comment, definition start and end, indent line; the
      auto-pair minor mode; the matching-bracket highlight.
- [x] Incremental search with a transient keymap; `add_next_match`,
      `select_all_matches`.
- [x] Window splits.
- [x] Panels: docked and floating, tabs, the default placement table,
      `ui.panel`; the terminal frontend draws them.
- [x] Paragraph attributes on lines; resources and inline images.

**Done when:** highlighted Python with structural selection and search, a
cursor on every match of a word, and the same session with tree-sitter
uninstalled. Then re-run Gate B with highlighting on.

### Step 10: the full Electron interface (F3, F4)

**Read first:** FRONTEND 5.3, 5.6, 8.3, 8.4, 9 (resource protocol), 10, 13
(F3, F4).

**Build:**

- [x] Window tree with draggable dividers; modelines.
- [x] Gutter columns, margins, maximum width.
- [x] Panels docked and floating, tab strips, drag between sides; nothing
      changes until the engine's `layout` arrives.
- [x] Inline minibuffers as nested views.
- [x] Images through the private resource protocol.
- [x] Clipboard through the main process; `input.paste` for menu paste and
      middle click.
- [x] Mouse with click counts and areas; file drop.
- [x] The application menu built from the `menu` event.
- [x] Several windows; reconnect with reattach; the "engine gone" dialog.

**Done when:** the debugger's layout works in Electron, with source, a
bottom panel and breakpoints in the gutter; an image shows in a buffer; a
second window shows the same buffer; killing the socket is recovered from.

### Step 11: processes, startup and local configuration (Stage 7, X0)

**Read first:** ENGINE 6 (project layer), 11, 13 (Stage 7). EXTENSIONS 3.2,
3.3, 6.1, 8.1, 11 (X0). DISTRIBUTION 5.

**Build:**

- [x] Timers; `ed.run` and `ed.spawn`; `ed.in_thread`.
- [x] One module that knows the configuration, data, cache and runtime
      directories for each platform.
- [x] `init.py`, loaded last, with an ownership record.
- [x] Single-file extensions as `rig_user.<name>`.
- [x] `--safe`.
- [x] Project settings: `.rig/settings.toml`, `project=True` options
      only, precedence, reload, the skipped-keys message.
- [x] The crash-recovery journal for unsaved buffers.

**Done when:** a shell command's output streams into a buffer;
configuration survives a restart; killing the engine and starting it again
offers the unsaved text back.

### Step 12: extensions, and finishing the frontend (X1 to X3, F5)

**Read first:** EXTENSIONS 3.1, 4, 5, 6.2, 7, 8, 10, 11, 12. FRONTEND 11, 13
(F5).

**Build, X1:**

- [x] Disable an extension by ownership; reload with removal of stale
      registrations; `requires_restart`.

**Build, X2:**

- [x] Entry point discovery in the group `rig.extensions`.
- [x] `extensions.toml` and `extensions.lock`.
- [x] The extensions environment, on `sys.path` after the engine's own
      packages, with the engine's versions passed to the resolver as
      constraints.
- [x] `uv`, pinned; add, remove, upgrade, sync, list, in the editor and as
      `rig ext`, running as background tasks.
- [x] Before installing: show every distribution to be added or changed, and
      which have no free-threaded wheel.
- [x] After each import: record which extension re-enabled the GIL.
- [x] The warning for global key bindings made on load.

**Build, X3:**

- [x] The autoload index, compiled at install time; command and mode stubs.

**Build, F5:**

- [x] The performance budgets of FRONTEND 11, enforced in CI.
- [x] Themes.
- [x] Labels on views and regions; messages announced.

**Done when:** two extensions with a shared dependency install; a third
that conflicts is refused with both requirements named; fifty installed
extensions add no measurable startup time.

### Step 13: the desktop app (P1 to P3)

**Deferred** (2026-11-27, by the user). Not to be started until the user
says so. What follows is kept as the plan for when it is taken up.

**Read first:** DISTRIBUTION 3.2, 4, 7, 8.1, 8.2, 9, 10, 13, 14.

**First:** settle the facts in section 5 marked for this step.

**Build:**

- [ ] The build pipeline of DISTRIBUTION 10, steps 1 to 6, 8 and 9.
- [ ] Bundled Python, precompiled bytecode, pinned `uv`, fonts, licence
      bundle.
- [ ] The packaged smoke test.
- [ ] macOS signing, entitlements and notarisation; Linux signatures.
- [ ] A real compiled extension loads in the signed macOS build.
- [ ] Single-instance behaviour and `--new-instance`.
- [ ] The `rig` command installer; `rig FILE`; `--tui` and
      `--tui --attach`; file associations.

**Done when:** a downloaded build starts on a clean machine with no Python
and no security warnings.

**Needs the user:** an Apple Developer ID, signing certificates, CI secrets.

### Step 14: developer tools, release checks, updates (X4, T4, T3, P4)

**Deferred** (2026-11-27, by the user). Not to be started until the user
says so. What follows is kept as the plan for when it is taken up.

**Read first:** EXTENSIONS 9. STABILITY 3.4, 4, 7, 9, 10. DISTRIBUTION 8.3.

**Build:**

- [ ] `rig.testing` as a pytest plugin.
- [ ] `rig ext check` and `rig ext new`.
- [ ] The manifest difference classifier and the version bump check.
- [ ] The registry dump for the user contract.
- [ ] Changelog generation.
- [ ] Updates from GitHub Releases: background download, signature check,
      apply on next start; the nightly channel; package-manager recipes.
- [ ] The first-start check of extensions against a new engine version.

**Done when:** a nightly build updates itself to the next nightly; a pull
request that removes a provisional name without a version bump fails CI.

### Step 15: 1.0, then Windows (T5, P5)

**Deferred** (2026-11-27, by the user). Not to be started until the user
says so. What follows is kept as the plan for when it is taken up.

**Read first:** STABILITY 3.2, 6, 11. DISTRIBUTION 6, 13 (P5).

- [ ] Agree the stable list with the user; change the markers; enable the
      major-version and deprecation rules.
- [ ] Release 1.0.
- [ ] Windows: transport (named pipe, unless Unix sockets prove usable),
      the fallback interrupt, subprocesses, file replacement; installer and
      signing.

## 4. Gates

| Gate | After step | Question | If it fails |
|---|---|---|---|
| A | 4 | Does frontend-owned layout work in a real proportional-font frontend? | Change ENGINE 4 and both frontends before step 5. |
| B | 5, again after 9 | Is typing within the 5 ms engine budget? | Profile; consider the native text store or view builder. |
| C | 6 | Are geometry requests correct and fast enough? | Revisit which motions the engine can do without asking. |
| D | 7 | Does in-place patching survive the editor's own code? | Fix the patcher, or record the limitation and its warning. |

## 5. Facts to verify, and when

| Fact | Where it is assumed | Verify at |
|---|---|---|
| `sys.monitoring` callbacks may block, may raise into the monitored frame, and work under free threading | ENGINE 10.3 | Confirmed 2026-11-27 on CPython 3.15.2 free-threaded (ENGINE 10.7) |
| Assignment through `frame.f_locals` changes the paused frame's locals | ENGINE 10.4 | Confirmed 2026-11-27 on CPython 3.15.2 free-threaded (ENGINE 10.7) |
| `tree-sitter` loads on the free-threaded build without re-enabling the GIL | ENGINE 15 | Checked 2026-11-27: **no**. It still re-enables the GIL, and the published Python grammar still fails to import. See ENGINE 15. |
| `EditContext` behaves as needed in the pinned Electron's Chromium | FRONTEND F3 | Step 6 |
| Standalone free-threaded 3.15 builds exist for every target | DISTRIBUTION 3.2 | Start of step 13 |
| macOS accepts disabling library validation on the Python executable only | DISTRIBUTION 8.1 | Step 13 |
| JetBrains Mono and Inter are under the SIL Open Font License at the bundled versions | DISTRIBUTION 9 | Step 13 |
| Minimum OS versions match what Electron and the Python build support | DISTRIBUTION 4 | Step 13 |
| Whether Python's Unix sockets on Windows work under asyncio | DISTRIBUTION 6 | Step 15 |
| A distribution name that is free on PyPI has been chosen, since `rig` is taken there | EXTENSIONS 13 | Before anything is published |

## 6. What needs the user

- Choosing a distribution name that is free on PyPI, and registering it (EXTENSIONS 13).
- A remote repository, for CI (step 1).
- Signing identities and CI secrets (step 13).
- The 1.0 stable list (step 15).
- Any change of direction a gate calls for.

## 7. Not to be built

Deferred by decision. Each is described where it is listed.

- ENGINE 16: embedded frontend content; undo tree; native text store, unless
  Gate B demands it; what happens to unsaved buffers at exit; external file
  changes; embedded languages; word segmentation for scripts without
  spaces; normalisation in search; repeat and keyboard macros; persistent
  history; very long lines; length-header framing.
- FRONTEND 1: full screen reader support.
- EXTENSIONS 8.1: running code from a project directory.
- DISTRIBUTION 2: Windows before step 15.
- STABILITY S9: maintenance of older major versions.
- Steps 13, 14 and 15 of this plan, deferred by the user on 2026-11-27: the
  desktop app and signing (P1 to P3), extension developer tools, release
  checks and updates (X4, T4, T3, P4), and 1.0 and Windows (T5, P5). With
  them go the facts in section 5 marked for steps 13 and 15, and the items
  in section 6 that those steps need from the user.

## 8. Corrections made to the design documents

Found while writing this plan, and fixed in the design documents on
2026-11-27. Listed so the reasoning is not lost.

1. **Spans moved to Stage 1.** They were under Stage 6, but key lookup
   (Stage 3), the traceback buffer (Stage 4) and breakpoints (Stage 5) all
   use them. Only decoration providers remain in Stage 6.
2. **The terminal frontend moved inside the package**, to
   `rig/frontends/`. It was under `tools/`, but the wheel ships it.
3. **The ownership record moved to Stage 3.** It was introduced in X1, but
   live evaluation in Stage 4 uses it to drop stale registrations. X1 now
   covers only disabling and reloading.
4. **Project settings were given a stage:** engine Stage 7 and X0.
5. **Development tooling and the top-level directories were named** in
   ENGINE 12, FRONTEND 13 and DISTRIBUTION 10.
6. **An extension's declarations moved out of `pyproject.toml`** (found in
   step 12). EXTENSIONS 3.1 put the autoload table and `requires_restart` in
   `[tool.rig]`, but a wheel does not carry `pyproject.toml`, so an
   installed extension would have had none of it. They are in
   `rig_extension.toml` inside the package, and the summary is the
   distribution's own.

## 9. Progress log

Add a row when a step or gate is finished, or when the design changed.

| Date | Step or gate | Commit | Notes: what differed from the design, what was verified |
|---|---|---|---|
| 2026-11-27 | Planning | | Plan written. Five corrections made to the design documents (section 8). |
| 2026-11-27 | Step 1 | this commit | Done except CI, which is written but has never run (no remote). PyPI name not registered (needs the user). Differences from the design: `wcwidth` dropped in favour of `unicodedata`, since its current release ships compiled wheels (ENGINE 12, DISTRIBUTION 3.1 updated); `engine.exit` notification, the `RIG-LISTENING` readiness line and `--exit-with-parent` added (ENGINE 4.1, 4.2). Verified by hand: `1 + 1` over a socket and over stdio; an exception returns an error and the engine keeps running; a built wheel installs into a clean free-threaded 3.15 environment and starts with the GIL disabled. |
| 2026-11-27 | Step 2 | this commit | Done. No differences from the design. `GraphemeBreakTest.txt` for Unicode 17.0 is vendored under `tests/data/` (Unicode licence) so the test needs no network; it is skipped if the library's Unicode version has no matching file. The type checker's stubs do not know `unicodedata.iter_graphemes` yet, so that one call is typed as `Any`. Verified by hand over `engine.eval`: open a file, edit, undo, save. |
| 2026-11-27 | Step 3 | this commit | Done. Protocol additions, all now in ENGINE 4: the `held` event and the three rules for what a frontend holds (the design said only "the held range"); `ui_faces`, so a frontend knows which face ids to draw selections, cursors and the gutter with; `engine.idle` for tests; `<space>` as the name of the space key. Other differences: the engine keeps an estimate of the viewport when a view shows another buffer or lines change above it, because a frontend reports its viewport only when it changes; frames are checked for updates after every RPC call, so a cursor moved by evaluated code is shown. A window's cursor advances when text is inserted exactly at it. The first conformance recording is `tests/data/sessions/basic.json`, made by `python -m rig.tools.record`. Verified by hand: none beyond the tests, which drive the terminal frontend in a pseudo-terminal (open a file, move, type, undo, quit) and reattach after a dropped connection. |
| 2026-11-27 | Step 4 | this commit | Done: Electron 45.5.0, TypeScript, no framework. Differences from the design, now in FRONTEND.md: lines are relayed over Electron IPC, not a `MessagePort`; the page is served from a private `rig-app://` scheme; a face `size` that is a number is a multiple and a string like `"12pt"` is absolute. Verified by `npm run smoke`, which runs the real app off screen against a real engine: every check passes. **Not verified:** the app with a visible window, by a person. Run `cd frontend && npm start -- FILE` to see it. There is no cursor or keyboard input yet; those are step 6. The frontend's CI job is written but has not run. |
| 2026-11-27 | Gate A, first check | `db13bd7` | Recorded as passed. **That was premature.** The scroll test counted lines missing from the model, not blank space on screen, and its round trips between steps gave the engine extra time; the edit test changed only lines far above the viewport, whose heights were estimates anyway. |
| 2026-11-27 | Gate A, re-verified | this commit | The user asked for verification, and a stricter test found three faults, all fixed. (1) Renderer: a redraw arriving between a scroll and its scroll event put the old scroll position back. Every render now first adopts the scroller's position if it has moved (FRONTEND 5.4, item 6). (2) Engine: a line inserted directly above the first visible line, alongside nearby edits, moved the screen by a line, because the engine reported one bounding range and counted the line after a whole-line insertion as changed. It now reports whole-line edits exactly and sends separate ranges bottom-up (ENGINE 4.3, 8.3). **This is a protocol change in meaning, not in shape:** `lines` events are unchanged, but a batch may carry several per view and frontends rely on their being exact. (3) Both frontend models: a viewport at the very top of the buffer now stays at the top. Results, the same in three consecutive runs of `npm run smoke`: scrolling inside the page, one step per frame, at 1,190, 3,570, 7,140 and 14,290 px per second left no blank pixel and no missing line in any of 120 frames each; at 88,600 px per second every frame was partly blank, filling in when scrolling stopped. Scrolling back over lines whose heights were only estimates moved the text by exactly the scrolled distance, worst error 0.48 px. Growing and shrinking measured lines just above the viewport and inserting a line directly above it left the first visible line within 0.44 px; typing that re-wrapped a line in view left the top unmoved. **Limits of this verification:** it runs off screen at 60 frames per second with software rendering and scrolls by setting the scroll offset; it has not been checked with a real window, a trackpad or a person. |
| 2026-11-27 | Step 5 | this commit | Done: 74 new tests, 184 in all. Verified in the terminal frontend under a pseudo-terminal: open a file, type, undo, `M-x` with completion, `C-u 3 x`, `C-x C-s`. Differences from the design, now in ENGINE.md: (1) the fallback interrupt goes through a SIGINT handler that raises only if the foreground command is what is running, so it cannot land in the event loop; (2) a command resuming after a prompt takes the lane ahead of keys typed after the answer, which the first implementation got wrong (`<return>` then `M-p` applied `M-p` to the old prompt); (3) input typed ahead of a cancel is discarded by a cancel counter, since a queue drain missed the event the dispatcher had already taken; (4) both ends of a selection advance past text inserted at them; (5) views remember their selections per buffer; (6) the gutter is line numbers only by default; (7) undo groups record the primary selection as well as the ranges; (8) `Buffer` is always truthy, after an empty buffer being falsy caused two bugs. Additions the design did not name: `KeyName` annotation, `insert_text`, `paste` and `drop` commands, `<up-mouse-N>` and `<modeline-mouse-N>` keys, message kind `log`, `Minibuffer.submit_selects`, `typing_undo_limit` and `key_hint_delay` options. Modes exist only as the minimum the command system needs (a keymap, a syntax table, defaults); the rest is step 9. The Electron frontend accepts the new events but does not draw prompts, messages or popups yet (step 6). |
| 2026-11-27 | Gate B | this commit | Passed. `python -m rig.tools.bench --keys 2000 --check` on an Apple M3 Max, free-threaded 3.15.2, GIL off, four runs after the fixes below: engine time from `input.key` arriving to the batch being handed to the writer, 99th percentile between 0.6 and 2.0 ms in every scenario (plain typing, with line breaks, three cursors, a highlighted code line, top of file, a 3,000-character line), median 0.4 to 0.55 ms, against a 5 ms limit. The worst single sample in each scenario was usually 1 to 5 ms, with isolated spikes of 8, 9, 12, 15 and 17 ms across the runs, roughly one key in ten thousand; their cause was not investigated. As the client sees it, including the socket and the test client's own parsing and layout: median 0.9 to 2.9 ms. Two faults were found on the way. (1) The first long run showed latency growing by about 1 ms per 1,000 characters on the line being typed on, 99th percentile up to 4 ms: the modeline's column count walked the line cluster by cluster. It is now a binary search, and the 3,000-character case costs the same as any other. A 400-key run had hidden this. (2) The highlighting scenario was first typing on a line of plain letters with a broken keyword pattern, so it measured nothing; the benchmark now types on a code line and reports the runs per line as evidence (3.9 on average, 4 on the typed line). **Limits:** the highlighting is a simple regular-expression provider standing in for step 9's; the measurement stops at the writer queue and does not include the socket write or any frontend; vertical motion, which needs a geometry round trip, is not measured yet; CI has not run it. To be re-run with real highlighting at the end of step 9. |
| 2026-11-27 | Step 6 | this commit | Done. In the Electron window, driven by real key events in `npm run smoke`: typing, Meta and Shift keys, three cursors editing three places, a drawn selection, a prompt with completion and the prompt of the command it ran, text committed through the EditContext, the message strip. 50 smoke checks pass in three consecutive runs; 21 frontend unit tests. Differences from the design, now in FRONTEND 7: geometry is answered from text rectangles and binary search, not by hit-testing points, which fails for rows that are laid out but off screen; views re-measure the default face when faces change. **Not done or not verified:** nothing was checked in a visible window or with a real input method (composition is implemented but only a committed insert was exercised); the mouse, and so pixels-to-position, is step 10; the block cursor is drawn translucent over its character as a stopgap; the 250 ms give-up is tested only in the reference frontend; bidirectional text is not handled. |
| 2026-11-27 | Gate C | this commit | Passed, three consecutive runs of `npm run smoke`. (1) Agreement with the reference layout, monospaced face, 80 lines of ASCII of which 20 wrap: 4,629 answers compared, none different (4,008 `layout.move` over eight distances, a 155-step walk carrying the goal, 334 `layout.line_edge`, 125 `layout.rect`, the viewport, four page moves). The first run of this check failed with 2,691 differences, which is what showed that a view's character width and page size went stale after a face change; that it failed then is also the evidence that it can. (2) Goal column in proportional text with rows of 16 and 27 pixels: over 24 rows down through six lines the cursor stayed within 15.5 px of the goal, the limit being one character's width (24 px allowed), and 25 rows up returned it to the exact starting offset. (3) A vertical motion, timed in the engine from the key arriving to the redraw leaving and including the round trip to Electron: 99th percentile 1.8 to 2.5 ms against the 5 ms budget; the round trip alone 0.9 to 1.6 ms. With ten cursors in one request: 2.7 to 5.1 ms at the 99th percentile over 60 keys, reported and not part of the gate. Found on the way: the Python reference frontend answered questions about lines it did not hold with a guess; it now fetches them first, as FRONTEND 7 requires, and the comparison tool is itself tested against it, including that a layout one column narrower is caught. **Limits:** off-screen rendering at 60 frames per second; wrapped lines with spaces are excluded from (1) because the browser wraps at words and the reference at the column; rectangles are compared in whole cells, since a row of text sits a pixel or two inside its line box. |
| 2026-11-27 | Step 7 | this commit | Done. The pipeline, in-place patching, `keep`/`forget`, the six evaluation commands, the REPL, the `*traceback*` buffer with a link per frame, `describe_command`, `describe_key`, `describe_option`, `find_source`, `apropos`. The "done when" is tested through the reference frontend and again in Electron with real keys: a built-in command redefined and a key bound from the scratch buffer both act on the next keystroke, and `find_source` goes to the scratch buffer for the new definition and to the file for an untouched one. 28 new tests (213 in all); 52 Electron smoke checks. Differences from the design are listed in ENGINE 9.7. **Not done:** the traceback buffer is not shown automatically, because without panels it would replace the buffer being edited; startup still imports the standard modules with Python's import, and `load_file` (the pipeline's entry for files) is tested but has no caller yet; "develop inside the editor" has not started, since nobody has used the editor by hand. |
| 2026-11-27 | Gate D | this commit | Passed. `python -m rig.tools.reevaluate` makes every engine evaluate all 11 modules (the ten under `std/`, and `modes.py`; there is no `modes/` directory yet) twice through the buffer pipeline before it serves, then runs the whole suite against such engines: 213 pass, and the Electron smoke test passes the same way. No fallback warnings at all, so none to explain. Evidence that the evaluation really happens: a re-evaluated engine reports 22 evaluations, the module still holds its original function object while the registry holds a newer one, and both run the same code object, compiled from the buffer. A separate test runs the real `eval_buffer` command on every module twice and then edits with several cursors, kill and yank, undo and a prompt. **The gate failed twice before passing, both real faults:** a subclass defined in the same module as its base fell back to rebinding (the new base was not recognised as the kept one), and re-evaluating `rig.std` emptied the menu (registrations made by a function at startup were treated as made by loading). **Limits:** the startup path calls the function behind `eval_buffer`, not the command; the command itself is covered by the separate test. Only these 11 modules are covered: the core (`dispatch`, `window`, `minibuffer`, `editor`) is not re-evaluated and is not expected to survive it. The standard modules hold four classes, so class patching is exercised lightly here and mostly by unit tests. |
| 2026-11-27 | Step 8 | this commit | Done. The three facts were confirmed first (ENGINE 10.7). The "done when" is a test through the reference frontend: a breakpoint set with the real key in `forward_char`, its key pressed, then while paused switching buffers, moving by visual line (a geometry request answered to the debug loop), editing and undoing, assigning to a local, and continuing, after which the cursor has moved by the new amount. The Electron smoke test does a shorter version with real keys. 21 debugger tests, run three times in a row after the last change without a failure; 234 Python tests in all; 54 Electron checks, three runs; Gate D and the latency benchmark still pass. Covered: step, next, out, across `await`, into and out of an awaited coroutine; breakpoints following edits and re-evaluation, on module-level code, on a line without code, with a condition; `breakpoint()`; abort; quit and `input.interrupt` while paused; a prompt open across a pause; two frames; post-mortem inspection; `debug_on_raise`; ownership changing hands with the owner check on; exit and SIGTERM while paused. **Faults found on the way, outside the debugger:** a prefix argument was applied again to the keys that answered a prompt the command opened; showing another buffer in a view destroyed the selections of the first; the Electron smoke test did not wait for the keys it pressed to reach the page and passed by timing. **Not done:** see the last list in ENGINE 10.7. The `*debug*` buffer replaces the source in the window until panels exist. Nobody has used the debugger by hand. |
| 2026-11-27 | Step 9 | this commit | Done, with the limits below. **Built:** modes as a package with Fundamental, Text, Prog and Python, chosen by file name or interpreter line, each with a generated command; highlighting from the syntax table, cached per line; the optional tree-sitter layer with Python queries; expression motion, expand and shrink selection, matching bracket and its highlight, toggle comment, definition start, end and select, indentation, auto-pairing; incremental search, `add_next_match`, `select_all_matches`; window splits; panels docked and floating with tabs, the placement table and `ui.panel`; paragraph attributes; resources and inline images. The terminal frontend draws splits and panels. **Done when:** the mode tests (highlighting, structural selection, search, a cursor on every match of a word) run twice, once with the syntax table alone and once with a parse tree, and the whole suite was also run with tree-sitter uninstalled from the environment: 260 pass and 22 skip without it, 277 pass and 5 skip with it. **Gate B again, highlighting on:** engine key-to-flush 99th percentile 1.6 to 3.2 ms in the ordinary scenarios and 4.6 ms typing in a 3,000-character line of 600 numbers, against the 5 ms limit; measured with the table highlighter, not with a tree. Before a fix made on the way that last figure was 70 ms: building a line was quadratic in its decorations. **Gate D again:** 15 modules now; it failed twice first, on the mode registry being emptied when its module was evaluated again and on mode lookups returning the class that patching had discarded. Electron smoke test: 54 checks pass. **Limits:** tree-sitter is not loaded by default on the free-threaded build (it turns the GIL back on) and the Python grammar as published does not import, so the tree tests ran against a grammar built locally with its missing source file added, and skip elsewhere, including in CI. The Electron frontend does not draw splits or panels yet (step 10); it does not claim the `panels` capability, so there everything still appears in one window. `ui.panel` and the floating panel are tested through the reference frontend only. Nobody has looked at the terminal frontend's drawing of panels in a real terminal: it is tested as text. No `indents.scm`; Python indentation is a rule in the mode. |
| 2026-11-27 | Step 10 | this commit | Done, with the limits below. The Electron frontend now draws the whole interface: window splits with draggable dividers, panels docked and floating with tab strips, embedded minibuffers, margins and a maximum width, images, and it has the mouse, the clipboard, the application menu, several windows, reconnection and restarting a dead engine. **Done when,** all in `npm run smoke` with real key and mouse events: the debugger's layout (source with the current-line and breakpoint marks in the gutter, the stack in a bottom panel that follows each step); an image from a file and one from bytes both load; a second window shows the same buffer and sees an edit typed in the first; the socket is destroyed and the window reattaches to the same frame; and the engine is killed, a new one started, and the window attaches afresh. 78 smoke checks pass in four consecutive runs; 25 frontend unit tests; 291 Python tests. Pictures of the page at six points were saved and looked at, which is how a white scroll bar and a misplaced line number beside an image were found and fixed. The resource scheme refuses an undefined id, a path chosen by the page, another frame's id and a `file:` URL. **Limits:** everything ran off screen; nobody has used the window by hand. Dropping files is written but cannot be exercised from the smoke test. The engine-gone dialog is answered in code there, so the native dialog itself was never shown. The clipboard check uses the real system clipboard and puts back what was on it. The Linux primary selection is untested. A popup anchored in a buffer, `bell`, `busy` and named minibuffer places are not drawn. Details in FRONTEND 13.1. |
| 2026-11-27 | Step 11 | this commit | Done. **Built:** timers (`ed.after`, `ed.every`, `ed.when_idle`), `ed.run`, `ed.spawn`, `ed.in_thread`, and the command `shell_command` (`M-!`); directory overrides and helpers in `paths.py`; `init.py` as the module `rig_init` and single-file extensions as `rig_user.<name>`, both through the evaluation pipeline, with `--safe`; project settings; the recovery journal with `recover`. **Done when,** each a test through the reference frontend: a shell command's first line is on show while the program is still waiting to be told to go on; an init file's option, command and key binding work in two engines started one after the other with nothing shared but the file; an engine killed with SIGKILL leaves the typed text, and the next engine tells its first frame, lists it, and puts it back in the file's buffer unsaved. The last is also checked in Electron by `npm run smoke`, and all three were run by hand in the terminal frontend under a pseudo-terminal. 60 new tests; the suite, strict type checking, Gate D over 17 modules and the latency benchmark pass (engine 99th percentile 1.5 to 2.2 ms with the journal on, limit 5). **Differences from the design, now in the documents:** `Editor.run`, which started the engine, is `Editor.serve_forever`, because ENGINE 11 gives `ed.run` to processes; the journal's design was not written down before and is ENGINE 11.1; unsaved text is kept at a clean exit too and offered back, which answers part of what ENGINE 16 left open; an idle timer counts from when it is set; a repeating timer set again for the same function replaces the earlier one; project mode sections follow the mode's ancestry, and an undeclared option in a project file is skipped (EXTENSIONS 8.1); environment variables can move each directory (DISTRIBUTION 5); a failure in the user's code is shown to the first frame (EXTENSIONS 6.1); the placement table has an `output` role. **Limits:** a buffer does not become unmodified by undoing back to its saved text (that was so before), so its journal entry stays until it is saved or killed; timers, processes and the journal wait while the debugger has a command paused; a process cannot be given a terminal, so programs that need one do not work in `shell_command`; the terminal frontend does not know the keys F5 and above, found while running this by hand. **Not verified:** anything on Windows; the Electron app with a visible window, by a person. |
| 2026-11-27 | Step 11, review | this commit | Four faults found in review, fixed with a test each. (1) Journal: a write on its way in the worker thread could land after a newer write or a removal; steps are now numbered and locked (ENGINE 11.1). (2) `process_output_limit` did nothing for output with no line breaks. (3) Signals stopped at a shell that had exited and left a background program holding the output. (4) The listener and the stdio connection were opened before the user's code was loaded, so a stdio client could be served by an engine half configured; they are opened after. Also: every engine the tests start, not only those from `running_engine`, now has directories of its own. One CI run on macOS failed `test_an_engine_that_is_paused_still_exits_when_told` (the engine took 5 s to exit); it passed in the other run of the same commit and 30 times out of 30 locally, six at a time, so the cause is not known. |
| 2026-11-27 | Step 12 | this commit | Done, with the limits below. **X2:** `extensions.toml` and `extensions.lock`; the extensions environment, resolved and installed by `uv` with the engine standing in the resolution as a pinned distribution; add, remove, upgrade, sync and list as commands and as `rig ext`; what would be installed is shown, with what has no free-threaded wheel, and a yes asked for. **X1:** disable, enable and reload by ownership, `requires_restart`. **X3:** the autoload index, command stand-ins and mode patterns; the GIL culprit; the global-key message. **F5:** `dark` and `light` themes with the `theme` option, the chrome following the theme; labels and announced messages; the budgets of FRONTEND 11 measured by the renderer and failed on in `npm run smoke`, with a CI job that runs it. **Done when,** each a test with real `uv`, offline, from wheels written by hand: two extensions sharing a dependency install; a third that conflicts is refused, the message naming `rig-b==0.1 depends on shared>=2` and `rig-c==0.1 depends on shared<2`, with nothing changed; fifty extensions that each take 50 ms to import leave startup within 50 ms of none (medians of nine starts), none of them imported, and one is usable on first call. The same through `rig ext`, and through the commands in a running editor without a restart. 39 new Python tests, 6 new frontend tests, 4 new smoke checks; the suite, strict type checking, Gate D over 19 modules and the latency benchmark pass (engine 99th percentile 1.6 to 2.2 ms). Renderer, off screen on an Apple M3 Max, 90th percentiles against budgets: apply 0.1 of 1 ms, layout 2.7 of 6, a keystroke's total 2.9 of 8, `layout.move` 0.5 of 2, scroll frame 2.1 of 8. **Differences from the design, now in the documents:** correction 6 in section 8; `[resolver]` in `extensions.toml`; what "renderer total" and "layout and paint" measure (FRONTEND 11); a disabled extension stays disabled only until restart; `ui_faces` names nine more faces; tasks and processes record their owner. **Limits and not verified:** only wheels from a local directory were installed; git, path and editable sources are covered by tests of the files written for `uv`, not by an install; nothing was fetched from PyPI; an extension with a compiled module could not be made, so "restart to finish upgrading" for one is untested; the CI smoke job is new and had not run when this was written; themes and labels were checked by reading computed styles and attributes off screen, not by eye or with a screen reader. X4 (`ext check`, `ext new`) is step 14, deferred. |
| 2026-11-27 | Step 12, review | this commit | Ten faults found in review, fixed with tests. Operations on the environment could overlap and each install without the other's change (now one at a time, by a lock); an entry of `extensions.toml` written as a table of its own or with dotted keys was not removed or was defined twice (now found however written, and the result checked before the file is replaced); `sync` installed a lock resolved for another engine (refused); an install did not reload a distribution replaced at the same version, or notice a replaced library; an extension that failed while loading left its commands registered; a reload could evaluate new source and then stop at a compiled module; `NAME @ ./path` ignored where the command was run; the lock file's heading advised a workflow that did not work (`sync` now resolves when `extensions.toml` has changed); text on popup surfaces did not take the popup face's foreground; the package example declared `[project]` twice. **From CI:** the runners' newer `uv` words its explanations differently, which four tests that quoted them exactly did not survive; the tests now accept either and the message is cut to start at its explanation. The smoke job timed out at the test's own five-minute limit on the runner; the limit is now settable and the job prints how far a run got. |
| 2026-11-27 | Steps 13 to 15 | | Deferred by the user. Marked in the status line, section 2, each step's heading and section 7. Nothing in them has been built. |
| | | | |

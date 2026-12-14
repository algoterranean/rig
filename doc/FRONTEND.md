# Electron frontend design

Status: draft 9, 2026-11-27. Stages F0 to F4 are implemented in `frontend/`. The decisions in
section 2 are confirmed.

This describes the Electron frontend of `rig`. It is the client side of the
protocol in ENGINE.md section 4 and assumes that document throughout:
"the engine" is the Python process, a "view" is a window, panel tab or
minibuffer, and positions are 1-based lines with 0-based code point offsets.

## 1. Goals and non-goals

Goals:

- Rich text: proportional fonts, mixed sizes, inline images, embedded
  minibuffers, correct shaping, bidirectional text and font fallback.
- The frontend holds no editor logic. It lays out, draws, scrolls, translates
  input and answers geometry questions. Every command runs in the engine.
- Typing feels immediate: the frontend's share of a keystroke fits in one
  display frame.
- A renderer reload or a dropped connection loses nothing (ENGINE 4.6).
- Content from files is never treated as markup or code.

Non-goals:

- Working without the engine, or offline editing of any kind.
- A plugin system of its own. Extensions are Python (EXTENSIONS.md).
- Mobile or browser-hosted versions.
- Full screen reader support. Views and regions are labelled and messages
  are announced (stage F5); making a virtualised editor properly usable with
  a screen reader is a separate project.

## 2. Decisions taken

| # | Decision | Reason |
|---|---|---|
| F1 | One `BrowserWindow` is one frame and has one engine connection. The main process owns the socket and relays lines of JSON between it and the renderer, unparsed, over Electron's IPC. | Matches ENGINE D11. Keeping the socket in the main process lets a renderer reload without dropping the connection. |
| F2 | Text is rendered with the DOM, one element per logical line, not on a canvas. | The browser already does shaping, wrapping, bidi, font fallback, images and hit testing. Rich text on a canvas means rebuilding all of it. |
| F3 | The document is not `contenteditable`. Text input comes through the EditContext API. | The engine is the only thing that edits text. EditContext gives input-method support without letting the browser mutate the DOM. |
| F4 | Selections and cursors are drawn by the frontend as overlay elements, not with the browser's native selection. | Multiple cursors and several selections (ENGINE D16) are not expressible as a native selection. |
| F5 | Only lines near the viewport exist in the DOM. Heights of other lines are estimated and corrected as they are measured. | Keeps layout cost proportional to what is visible. |
| F6 | TypeScript, no UI framework anywhere: not for views, and not for the chrome around them (tab strips, palette, toasts). Direct DOM manipulation, keyed by line in the views. | The update path is a stream of splices; a virtual DOM adds a diff the engine has already done. The chrome is small and driven entirely by engine events, so it has little state of its own. |
| F7 | The renderer is sandboxed with context isolation, no Node integration and a strict content security policy. Buffer text is inserted only as text nodes. | A file being viewed must not be able to run script or reach the file system. |
| F8 | Faces become generated CSS rules; sizes are relative to the view's default face. | One rule per face id; restyling on a theme change touches the stylesheet, not the lines. |
| F9 | The application menu is supplied by the engine. | Extensions can add items, and the menu shows the key actually bound to each command. |
| F10 | On macOS the Option key is Meta by default. | The editor's bindings assume a Meta key. A setting restores Option for typing characters. |
| F11 | The main process starts its own engine as a child and passes it a fresh socket path. It does not look for one already running. | One engine per app instance (DISTRIBUTION.md P8). |
| F12 | The cursor animates between positions. Scrolling caused by the keyboard does not. | Makes it easy to follow where the cursor went. Kept strictly local to the frontend and cut short under load so it never delays typing. |

## 3. Processes

```
 Engine (Python)            Electron main (Node)              Renderer (sandboxed)
┌───────────────┐  socket  ┌─────────────────────┐     IPC     ┌────────────────────┐
│ one connection│◄────────►│ one socket per       │◄──────────►│ protocol client     │
│ per frame     │  JSON    │ window; clipboard;   │  lines of  │ model, layout, DOM  │
└───────────────┘  lines   │ resources; menus     │  JSON      │ input, geometry     │
                           └─────────────────────┘            └────────────────────┘
```

- **Main process.** Starts the engine, opens one connection per
  window, and forwards each line of JSON to that window's renderer over IPC
  without parsing it. It also holds what a sandboxed renderer
  may not: the system clipboard, native menus and dialogs, and the resource
  protocol (section 9).
- **Renderer.** Parses messages, keeps the frame's model, renders, and sends
  input. It never touches the file system or the network.
- **Preload script.** Exposes exactly one object to the page, `rigHost`:
  send a line, receive lines, learn how to attach (fresh, resync, or
  reattach with a frame id and token), and report the frame once attached.
  Clipboard, beep and similar calls are added to it as later stages need
  them.
- **The page itself** is served from a private scheme, `rig-app://`,
  that maps only onto the bundled renderer files, so the content security
  policy's `'self'` means exactly those files.

**Starting the engine.** On launch the main process picks a socket path in
the runtime directory (DISTRIBUTION.md section 5), starts the bundled engine
as a child process with `--listen` on that path, and connects when it is
ready. The line that says the engine is ready carries the socket's token
(ENGINE.md section 4.1). The main process keeps the token and writes it as
the first line of each connection that it opens. A renderer is never given
the token, because the main process owns the connections (F1). Every window
of this app instance connects to that engine. When the app quits, the main
process asks the engine to exit.

**The application's icon.** The icon is `frontend/assets/icon.png`, a square
PNG that is transparent wherever the picture is not drawn. The build copies
it beside the main bundle. On Windows and Linux each window is given it. On
macOS the main process sets it as the Dock's icon at launch, drawn smaller
on the same canvas: the picture is 824 parts in 1024 of the width, which is
the margin of Apple's template, so that it is the size of the icons beside
it. The file
that is run here is Electron's own, so its name and the icon that Finder
shows for it stay Electron's until the app is packaged
(DISTRIBUTION.md).

**Reload and reconnect.**

- Renderer reload (development, or a crash of the page): the socket stays
  open in the main process. The new page calls `ui.resync` and rebuilds from
  the full state sync.
- Socket lost: the main process reconnects with backoff and the renderer
  calls `ui.attach` with the frame id and token, which the main process keeps
  for each window. If the frame has expired, it attaches fresh.
- Engine process gone: the main process shows the tail of the engine's log
  and offers to start a new one. That is a new engine with none of the old
  state; unsaved work comes back only through the recovery journal.

## 4. The renderer's model

Per frame: the layout (window tree and panels), the face table, the resource
table, the focused view, and the views.

Per view:

- `lineCount`, wrap mode, gutter columns, margins, tab width (from
  `win_info`).
- **Held lines:** a contiguous range of logical lines with, for each, its
  attributes, its runs, and a cached UTF-16 conversion table (section 6).
- **Height index:** measured pixel height for each laid-out line, an
  estimate for the rest, in a structure that answers "y of line n" and "line
  at y" in logarithmic time.
- Selections, primary index, cursor shape.
- Modeline runs.

**Applying a batch.** Events mutate the model in order. Nothing is drawn
until `flush`. On `flush` the renderer schedules one render in the next
animation frame, and after that frame has painted it sends
`view.ack(seq)`. If `document.visibilityState` is `hidden`, it acknowledges
immediately after applying (ENGINE 4.8).

`lines` is a splice on the held range, and maps to inserting, removing or
replacing line elements. A splice outside the held range adjusts `lineCount`
and the height index only. `reset` clears the frame's model entirely.

## 5. Layout and drawing

### 5.1 Structure of a view

```
view (scroll container)
├── spacer above        height = estimated height of lines before the DOM range
├── line …              one per logical line in the DOM range
│   ├── gutter cells    one per gutter column
│   └── content         runs as spans, inline objects as elements
├── spacer below
├── selection layer     absolutely positioned rectangles
└── cursor layer        one element per visible selection head
```

- A text run is `<span class="f12">…</span>` with the run's code point
  offset kept on the element. Its text is set with `textContent`.
- An image object is an `<img>` whose source is a resource URL (section 9).
- An embedded minibuffer is a nested view element. A field of several
  lines that says its width is drawn that many columns wide at most and
  never wider than 86% of its line, in the middle of it. A field that has a
  row of information has it inside its border, under what is typed
  (`frontend/src/renderer/field.ts`). A press on the border or on the row
  is the field's.
- A line's content uses `white-space: pre-wrap` when the view wraps and
  `pre` when it does not.
- Gutter content appears on the first visual row of a wrapped line. Number
  columns are drawn from the line's index and the primary selection, with no
  data from the engine.

**Blocks below a line** (ENGINE 4.3) are drawn inside the line's element,
after `.rig-content`, in an element `.rig-below`. The height that is measured
for the line then includes them, and the code that measures text does not
find them, because it looks only inside `.rig-content`. Vertical motion
therefore steps over a block. A row of a text block is an element whose text
is set with `textContent`, and an image is an `<img>` of a resource.
`reveal` and `wholeLines` go by the height of the line's text, so a line is
in view when its text is. `frontend/src/renderer/below.ts` reads the blocks
from a line's `attrs` and leaves out what is not a block of a known kind.

### 5.2 Faces

`face_define(id, attrs)` generates one CSS rule, `.f<id> { … }`. Face 0 is
applied to the frame's root element, so everything else inherits from it. A
`size` that is a number is a multiple and becomes `em`; a string such as
`"12pt"` is an absolute size. Every value is checked before it is written
into the sheet, so a face cannot inject CSS; `line_height`, weight, slant, colours,
underline, strike and box map to the corresponding CSS properties. A theme
change arrives as new `face_define` events and rewrites rules in place.

### 5.3 Tabs, margins, gutter widths

- **Tabs.** The line element sets `tab-size` to the view's `tab_width`. CSS
  measures tab stops in multiples of the space advance of the block's own
  font, from the block's content edge, which is the rule ENGINE 4.3 states.
- **Margins and `max_width`** are padding and a maximum width on the content
  column, in `em` of face 0.
- **Mark columns** have their `width` in `em`.

### 5.4 Virtual scrolling

The frontend owns scroll position.

1. The scroll container's total height is the sum of the height index.
2. On scroll, the renderer finds the visible line range from the height
   index, and reports it with `view.viewport(view, first, last, page_lines,
   at_end)`, at most once per animation frame. `at_end` is whether the last
   line of the text that the view has is in view. It stays true of a view at
   its end while new lines are on their way, which `last` alone does not.
3. Lines in the visible range plus one page either side are in the DOM. The
   engine keeps about two pages either side held (ENGINE 8.3), so the DOM
   range is normally a subset of what is held.
4. A visible line that is not held is drawn as an empty placeholder of
   estimated height until its `lines` event arrives.
5. When a line is laid out, its measured height replaces the estimate. If it
   lies above the viewport, the scroll offset is adjusted by the difference
   so that what the user is looking at does not move.
6. The view's position is "this line, this many pixels into it", not a
   scroll offset; the scroll offset is derived from it on every render.
   A render can run after the user has scrolled but before the scroll event
   for it has been delivered, so every render first checks whether the
   scroller is still where the view last put it, and if not, takes the
   scroller's position as the user's.

`reveal(view, line, offset, align)` scrolls so the position is visible, using
the same machinery; if the target line is not held, the renderer scrolls to
its estimated position, reports the viewport, and corrects once it arrives.

### 5.5 Selections and cursors

For each selection that intersects the DOM range, the renderer computes
client rectangles with a `Range` over the affected runs and places highlight
rectangles in the selection layer. A cursor element is placed at each head,
in the shape the engine asked for. The primary cursor is distinguished by a
class. These layers are recomputed on `selections`, on any `lines` change in
the DOM range, and on resize.

**Cursor animation (F12).** When a selection head moves, its cursor element
glides from the old rectangle to the new one in 40 ms (`GLIDE_MS` in
`glide.ts`), by an animation of its CSS transform, so no layout is involved.
The animation is purely cosmetic: the engine's position is already the new
one, and geometry requests are answered from it. To keep it from feeling
like lag:

- If the next batch arrives before an animation finishes, the cursor jumps
  to its current target and animates from there. The cursor is therefore
  never more than one glide behind the engine.
- No animation while a key is auto-repeating, when the move is larger than
  the viewport, or when the view has more than a handful of cursors.
- The blink starts again on every move, so the cursor shows at once in its
  new place and is not hidden for the rest of a blink that began in the old
  one.
- The setting `cursor_animation` turns it off.

Scrolling that the engine asks for with `reveal` is not animated. Wheel and
trackpad scrolling is already continuous, because the frontend owns it.

### 5.6 Frame chrome

- **Main area.** The window tree is nested flex containers. Dragging a
  divider updates ratios locally and sends `view.split_resized`.
- **Panels.** A docked panel is a region on its side with a tab strip. A
  floating panel is positioned over the main area at its anchor; an anchor
  that names a text position is resolved with the same rectangle lookup as a
  cursor. Tab clicks, drags to another side, float and close send
  `ui.panel`, and the renderer waits for the engine's `layout` before
  changing anything.
- **Prompt area.** A centred palette over the main area that hosts whichever
  minibuffer is on top of the prompt stack.
- **Popup.** `popup_show` items in a list anchored below the given position,
  flipping above when there is no room. The list of a prompt is drawn under
  the prompt. (A list at a position in a view's text has been drawn since
  ALG-39: `doc/TYPING.md` 4.3.)
- **Messages.** A status strip along the bottom shows the latest `info`
  message and, at its right end, any `keys` message. `warning` and `error`
  also appear as a dismissible toast.
- **Modeline.** One strip per window, drawn from runs like a line, with a
  second list of runs, when the engine sends one, held at its right-hand end.
- **Title, bell, busy.** Window title; a brief visual flash and the system
  beep; a progress indicator in the status strip.

### 5.7 Sticky scroll

A window that is scrolled into the middle of a long function pins the line
that opens each enclosing scope to the top of the view: the class, then the
method. VS Code is the model. The decisions are these.

- **The engine sends the scopes, and the frontend chooses the rows.** The
  frontend scrolls without a round trip (5.4), so a choice that the engine
  made after each `view.viewport` would lag behind a fast scroll. The engine
  sends `scopes` (ENGINE 4.3) for the lines that the frontend holds, and
  sends them again when an edit changes them.
- **The line that holds the name stands for a scope.** A decorated function,
  or one with a long signature, opens over several lines. Its scope is sent
  as starting on the line of its name, and the lines above that are outside
  it.
- **A scope is a symbol** (ENGINE 5.9): a function, a class, a type, a
  heading of a document. A block that has no name, such as a loop, pins
  nothing. Every mode that has symbols has sticky scroll.
- **It is on by default**, as it is in VS Code. The option `sticky_scroll`
  turns it off, and `sticky_scroll_lines` is the largest number of rows (5).
  A frontend pins at most a quarter of the rows of a view, so a small window
  keeps its text.
- **It is off in three kinds of window:** one that shows a preview, one that
  shows a media file, and each side of a comparison. The two sides of a
  comparison are kept on matching lines by their first lines (`rig/diff.py`),
  and rows that are pinned on one side only would put them a few rows apart.
- **A closed fold pins nothing.** A scope that starts on a hidden line is
  not sent. A scope that is closed ends, on the screen, where its first line
  ends. Its row would never be anywhere but over its own line, so it gets
  none.
- **The terminal frontend draws it too.** The reference layout must count the
  pinned rows to answer `reveal` and a page, and drawing them is then a few
  lines of `rig/frontends/session.py`.

**The choice of rows.** `win_info.sticky` is the largest number of rows, and
is absent when sticky scroll is off. The scopes come in the order of their
first lines, an outer scope before the ones inside it. Row *i*, counted from
0, has the slot that starts *i* rows of the default face below the top of
the view. The frontend takes the scopes in order, and pins the next one in
the next free slot when both of these hold:

- the top of the scope's first line is above the top of the slot, so that
  the line has begun to go under the pinned rows;
- the bottom of the scope's last line is below the top of the slot.

A pinned row sits in its slot, or higher when the bottom of its scope's last
line is less than a row below the top of the slot: the row then ends where
the scope ends, so the text below the scope pushes it up and out. A row that
is pushed is the last one, and it slides under the rows above it. The choice
stops at the largest number of rows.

`frontend/src/renderer/sticky.ts` holds the choice as functions of the
scopes and of where the lines are, with no page, and
`rig/frontends/monolayout.py` has the same rule in whole rows.

**Drawing.** A pinned row is one row high. It is cut at the edge and never
wrapped, shows its line's number and marks in the gutter, and has the runs
that the engine sent, so it is highlighted as the buffer is. The rows have
the ground of the face `sticky`, and the last has a line and a shadow under
it. In the Electron frontend they are in one element inside the scroll
container that stays at its top (`position: sticky`), so the wheel over them
scrolls the view.

**Geometry.** The pinned rows cover text, so every answer that depends on
what can be seen counts them (section 7).

- `reveal` puts a line below the rows that would be pinned with it there. A
  cursor that moves up a line at a time therefore scrolls a row at a time
  and never goes under them. `top` means directly below the pinned rows.
- A page, for `layout.move`, is shorter by the rows that are pinned when it
  is asked for.
- `layout.viewport` and `view.viewport` report as `first` the first line
  that is not covered. `page_lines` is the rows of the view, as before.
- `layout.scroll` treats a line under the pinned rows as out of view.

**The mouse.** A press on a pinned row is reported with the area `sticky`
and the row's line, and is never a press on the text underneath. The engine
goes to the name on that line and leaves an entry in the jump list
(`mouse.sticky`). The frontend sends the press and the release together and
starts no drag.

## 6. Positions

The engine speaks code points; the DOM and JavaScript strings speak UTF-16.

- Each held line records whether all its text is in the Basic Multilingual
  Plane. If so, the two indices are equal and no conversion happens.
- Otherwise the line builds, on first use, a table of the UTF-16 index of
  each code point, and converts through it.

**Position to pixels.** Find the run containing the offset, convert to a
UTF-16 index within its text node, and take `Range.getClientRects()`.

**Pixels to position.** `document.caretPositionFromPoint(x, y)` gives a text
node and index; the run's stored offset plus the converted index is the
position. A point in virtual text maps to the nearest real offset. A point in
the gutter reports `area: "gutter:<column>"` and the line only. A point on
a row that sticky scroll has pinned reports `area: "sticky"` and the line
that the row shows (5.7).

The engine snaps whatever is reported to a grapheme cluster boundary
(ENGINE 5.8), so the frontend does no cluster arithmetic of its own.

## 7. Geometry requests

| Request | How it is answered |
|---|---|
| `layout.move(view, positions, "visual_line", count)` | For each position: take its caret rectangle; step `count` visual rows using the rows' own rectangles, crossing into neighbouring logical lines as needed; hit-test at the goal x on the destination row. Returns position and goal x. |
| `layout.move(…, "page", count)` | A page is the number of whole rows of the default face that fit in the view, less one, and less the rows that sticky scroll has pinned (5.7). Scroll by `count` pages, then move each position that many visual rows, as for `visual_line`. |
| `layout.scroll(view, position, count)` | Scroll by `count` rows of the default face. If the position's line is still wholly in view, return it unchanged. Otherwise hit-test at the goal x on the nearest row of the nearest line that is wholly in view. |
| `layout.line_edge(view, line, offset, which)` | First or last position on the visual row containing the caret rectangle. |
| `layout.viewport(view)` | From the height index and scroll offset. The first line is the first that the pinned rows do not cover (5.7). |
| `layout.rect(view, line, offset)` | In view coordinates: the character's left edge and width, and the top and height of the visual row it is on. |

If answering needs a line that is not held, the renderer reports a viewport
that covers it, waits for the `lines` event, and then answers. The engine
can send lines while a command is awaiting the reply, because view updates
do not depend on the command lane. If the line has not arrived within 250 ms
the renderer replies with an error and the engine falls back to motion by
logical line. The reference terminal frontend does the same.

**As built.**

- Answers come from the rectangles of laid-out text (`Range.getClientRects`),
  never from hit-testing a point. Hit-testing only works for points that are
  on screen, and a cursor moving down from the last visible row is asking
  about a row that is laid out but out of sight. A visual row is found by
  grouping a line's rectangles by vertical overlap, so text of several sizes
  on one row is one row. The position at an x-coordinate is found by binary
  search over offsets, first for the row and then within it.
- That search assumes a larger offset is further right along a row. It is
  wrong for bidirectional text, which is not handled yet.
- The goal x is in pixels from the left edge of the line's text. It means
  "the character that contains this x", so a cursor can sit up to one
  character's width left of the goal.
- A view measures a row and a character of the default face when it is
  created and again whenever a face is defined, and discards its measured
  line heights then. Without that, a theme change left the page size and
  column count stale.
- Asking about a line far from the viewport makes the engine drop the lines
  it had sent and send those; the next render reports the real viewport and
  gets the first lot back. Correct, but two round trips of churn. A request
  for specific lines that does not move the held range would avoid it.
- `layout.scroll` judges by whole logical lines, because `reveal` does: a
  cursor on a wrapped line is moved as soon as the first row of that line is
  cut off. The reference layout judges by rows.
- `layout.scroll` moves the top of the view from the positions of the lines,
  and not from the scroller's offset. The browser rounds that offset to
  device pixels and a row is often a fraction of a pixel tall, so adding
  rows to the rounded offset was 0.4 pixels further out at each press on a
  display with one device pixel to a pixel. For the same reason, a line that
  is cut off by less than a pixel counts as in view.
- A reveal at `center` or `bottom` is placed from the heights that are
  known. For a line far from the viewport they are estimates, so the line
  can come out some rows from where it was asked for. `recenter` is exact
  when the cursor is in view, which it is after any command.
- Not tested in Electron: the 250 ms give-up. It is tested in the reference
  frontend.
- Compared with the reference monospace layout, all answers agree when the
  face is monospaced and the wrapped lines have no break opportunities
  (`python -m rig.tools.geometry_check`, run by `npm run smoke`). With
  spaces in a wrapped line they differ by design: the browser wraps at
  words, the reference at the column.

## 8. Input

### 8.1 Keys

A `keydown` becomes one `input.key` in ENGINE's notation (4.7).

- Modifiers map to `C-` (Control), `M-` (Alt, or Option on macOS), `s-`
  (Command or Super), and `S-` (Shift).
- For a printable key, `S-` is dropped and the shifted character is sent:
  Shift with `a` is `A`, not `S-a`. For named keys it is kept: `S-<left>`.
- With Control or Meta held, the base key is taken from the physical key
  (`KeyboardEvent.code`) mapped through the current layout, so that Option on
  macOS yields `M-f` and not the character Option-f types. This is the
  default (F10). The setting `option_is_meta` turns it off for users who
  need Option to type characters.
- Named keys use Emacs names: `<return>`, `<tab>`, `<backspace>`,
  `<delete>`, `<escape>`, arrows, `<home>`, `<end>`, `<prior>`, `<next>`,
  `<f1>` and so on.
- Every `keydown` handled this way has its default action prevented. No
  browser or Electron shortcut is left active.
- `C-g` also sends `input.interrupt`.

### 8.2 Text and input methods

The focused view owns an `EditContext`.

- While a composition is in progress, the renderer draws the pre-edit text
  itself at the primary cursor, as a local decoration. The engine is told
  nothing.
- When text is committed, the renderer sends `input.text`.
- After each render the renderer reports the primary cursor's rectangle to
  the `EditContext`, so the system's candidate window appears in the right
  place.

A plain printable key with no composition is sent as `input.key`, so it goes
through keymaps like everything else.

### 8.3 Mouse, wheel, drop

- **Mouse.** Press, release and drag are hit-tested and sent as
  `input.mouse`, with a click count for double and triple clicks, since the
  operating system's double-click interval is known here. Drags are sent at
  most once per animation frame.
- **Wheel and scroll bar** scroll locally and result in a viewport report.
- **Dropping files** onto a view sends `input.drop(paths, view, line,
  offset)`.
- **Right click** is `<mouse-3>`. A context menu, if a command wants one, is
  a `popup_show`.

### 8.4 Clipboard and menus

- `clipboard.set` and `clipboard.get` are passed to the main process, which
  uses Electron's clipboard module, including the primary selection on
  Linux.
- Paste typed as a key (`s-v`, `C-y`) is just a key; the engine's `yank`
  asks for the clipboard. The native menu's Paste item and a middle click
  send `input.paste`.
- The application menu is built from the engine's `menu` event (ENGINE
  8.6). Each item has a label, a command name and the key bound to it;
  choosing one sends `engine.call` with that command. The main process
  rebuilds the native menu whenever the event arrives. On macOS the
  system-required items (About, Hide, Quit) are added by the frontend.
  On Windows and Linux the frontend adds "About Rig" as the last item
  of the Help menu.

### 8.5 The About window

"About Rig" opens a small window that belongs to the frontend (ALG-22).
The item does not use Electron's own About panel, because that panel shows
the name and version of Electron.

- The window shows the icon, the name, the version of Rig with the short
  hash of its commit, and the copyright line. A smaller line lists the
  versions of Python, Electron, Chromium and Node.js.
- Below that is one scrolling field that holds every licence and notice.
  The page itself does not scroll.
- The version, the commit, the copyright line and most of the notices come
  from the engine, which is asked with `engine.about` each time the window
  opens (`rig/about.py`). The engine returns its own licence, the
  projects that the themes were ported from, the text of each of their
  licences, and the list of tree-sitter grammars, which are fetched and not
  shipped.
- The commit is the one that a build recorded in `rig/_commit.txt`
  (`hatch_build.py`). In a checkout, which has no such file, it is the
  commit that the checkout is at.
- The frontend adds the notices of what it is built on. Electron's licence
  is read from the `LICENSE` file that comes with Electron. The notices of
  Chromium and Node.js are several megabytes long, so the window links to
  the file `LICENSES.chromium.html` and the system's browser opens it.
- If the engine does not return an answer within five seconds, the window
  opens with the version of the frontend and a notice that names the files
  where the licences are.
- The page contains no script and has no bridge to the main process. The
  main process writes it as text (`src/main/aboutpage.ts`), escapes every
  value, and serves it at `rig-app://about/`. Escape and Cmd-W or
  Ctrl-W close the window, and the keys for copying and selecting all work.
- On macOS the application menu is replaced while the About window has the
  focus. The replacement holds Hide, Quit, Copy, Select All and Close, and
  each acts on the About window. The editor's menu would act on the editor
  behind it: Cut would remove text from a buffer. An editor window installs
  its own menu again when it regains the focus.
- The window uses the colours of the system, light or dark, and not the
  editor's theme.
- A component that the application ships later (CPython, `uv`, fonts:
  DISTRIBUTION.md section 9) needs its notice added to this window.

### 8.5 The scale of everything

The option `interface_scale` is the size at which a frontend draws
everything, as a percentage. The default is 100, the least is 50 and the
most is 300.

- The capability `scale` is claimed at attach by a frontend that can draw at
  a scale. The Electron frontend claims it. The terminal frontend does not,
  because the size of its text belongs to the terminal.
- The engine sends the notification `ui.scale(percent)` to each such
  frontend when it attaches and whenever the option changes. Every window
  therefore has the same scale.
- The renderer passes the number to the main process, which sets the zoom
  factor of the window's page to a hundredth of it
  (`webContents.setZoomFactor`). Zooming the page multiplies every length on
  it by the same factor: the text, the bars, the sidebars, the borders and
  the spaces between them. Changing the font size instead would leave the
  lengths that are written in pixels as they were.
- Lengths in the page's own units do not change, so the renderer's layout
  code is the same at every scale. The page becomes fewer or more of those
  units wide, which the renderer handles as it handles a resized window.
  Views measure a character and a line again, because text is drawn to
  whole device pixels and the measurements can differ by a fraction.
- On macOS the window's own buttons are drawn over the left end of the meta
  bar, and they are the same size at every scale. The renderer therefore
  also sets the factor as the CSS variable `--rig-scale`, and the room that
  the bar leaves for the buttons is divided by it. That room is then the
  same in the window's pixels at every scale: 80 wide, and no shorter than
  the bar is at 100. Above 100 the bar is taller than the buttons need, and
  the buttons stay near its top.
- Three commands change the option by a step and write it to the user's
  settings file, so that the next start has the same scale. The steps are
  50, 67, 75, 80, 90, 100, 110, 125, 150, 175, 200, 250 and 300.

| Command            | Keys         | Effect                              |
|--------------------|--------------|-------------------------------------|
| `view.scale_up`    | `C-=`, `s-=` | The next step larger.               |
| `view.scale_down`  | `C--`, `s--` | The next step smaller.              |
| `view.scale_reset` | `C-0`, `s-0` | 100 again.                          |

`C-=` was `expand_selection` before, which keeps `M-<up>`.

## 9. Resources and security

- **Resource protocol.** The main process registers a private URL scheme.
  `resource_define(id, kind, {"path": …})` registers that path under the id,
  and the renderer refers to it as `rig-resource://<frame>/<id>`. The main
  process serves only ids the engine has defined, so the page cannot read
  arbitrary files. `{"data": …}` resources become blob URLs.
  A resource may also be a file that is looked at whole (`kind` `pdf`,
  `audio` or `video`, or an `image`, each with its `mime`: `doc/MEDIA.md`).
  It is served as the type the engine gave it, with the browser told not to
  guess another, and a request for a range of it is answered with that part.
- **Sandbox.** `sandbox: true`, `contextIsolation: true`,
  `nodeIntegration: false`, no `webview`, navigation and new windows denied.
  `plugins: true`, which is what lets the browser's own PDF viewer be used.
- **Content security policy.** No inline or remote script, no remote
  connections; images only from the resource scheme and blobs; audio, video
  and frames only from the resource scheme; styles from the bundled sheet
  and the generated face sheet.
- **Text is text.** Runs, labels, titles, popup items and messages are set
  with `textContent`. Nothing received from the engine is parsed as HTML.
  The preview of a Markdown file keeps to this: the engine sends a tree of
  blocks, and the page makes each element itself (`doc/PREVIEW.md`).

The engine evaluates arbitrary Python by design. The point of these rules is
narrower: opening a hostile file must not let its contents execute in the
renderer.

## 10. Several windows

Each window is a frame with its own connection. A command that wants another
window sends `ui.open_frame(options)`; the main process creates a
`BrowserWindow`, which attaches as a new frame. Closing a window sends
`ui.detach`. The main process keeps each window's frame id and token for
reattaching.

## 11. Performance

Budgets, measured with marks around each phase and checked in CI on a
reference machine:

| Phase | Budget |
|---|---|
| Parse and apply a typical keystroke batch | 1 ms |
| Layout and paint for that batch | 6 ms |
| Renderer total, input event to acknowledgement | under one frame at 120 Hz (8 ms) |
| Answer `layout.move` for one position | 2 ms |
| Scroll frame with all lines held | 8 ms |

Together with the engine's 5 ms (ENGINE 14), a keystroke is on screen within
one 60 Hz frame.

**What is measured.** The renderer times its own work on the main thread
(`perf.ts`). "Layout and paint" is the time to bring the page up to date for
a batch, with style and layout forced before the clock stops; painting
itself happens in the compositor, where a page cannot time it. "Renderer
total" is the work for one keystroke added up: handling the key event,
applying the batch that answers it, and that render. It is not the time
from the key to the acknowledgement on the wall clock, which includes
waiting for the next frame and so cannot be under a frame. A scroll frame
is a render that follows the user scrolling.

**How it is enforced.** `npm run smoke` types a line of code one key at a
time into a highlighted buffer, moves by visual line forty times, and
scrolls, then fails if the 90th percentile of any phase is over its budget.
CI runs it under a virtual display on every push, with the budgets
multiplied by `RIG_BUDGET_SCALE` (4 there), since a shared runner
without a graphics card is not the reference machine. For the same reason
Gate C's check of the engine's 5 ms for a vertical motion, which is held to
the 99th percentile on a developer's machine, is held to the median there:
the runner stalls for tens of milliseconds now and then, whatever is
running. On an Apple M3 Max,
off screen: apply 0.1 ms, layout 2.7 ms, total 2.9 ms, `layout.move`
0.5 ms, scroll frame 2.1 ms.

Means: line elements are reused across splices; face changes touch the
stylesheet, not elements; reads of layout (rectangles) are batched before
writes within a frame; selection and cursor layers are separate from text so
moving the cursor does not re-lay-out lines.

## 12. Testing

- **Protocol conformance.** The recorded sessions that drive the terminal
  frontend and headless client (ENGINE 14) are replayed against the renderer
  by a fake engine; the resulting model must match.
- **Geometry agreement.** With a monospaced face and ASCII text, every
  `layout.*` answer must equal the reference monospace layout module's.
- **Position round trips** between code points, UTF-16 and pixels on a corpus
  with astral characters, combining sequences and bidirectional text.
- **Security.** A corpus of hostile buffer contents (markup, script URLs,
  resource ids not defined) must render as inert text.
- **End to end.** `npm run smoke` starts the real app, off screen, against a
  real engine and runs a script in the main process: open a 100,000-line
  file in a proportional font, scroll, edit above and inside the viewport,
  reload the page, show hostile text. It prints one line of JSON results and
  exits 0 or 1. Scenarios are added to it as stages land (type, split,
  prompt, reconnect).
- **Performance.** The budgets in section 11.

## 13. Implementation stages

Each depends on the engine stage named and ends with something runnable.
The frontend is a track parallel to the engine's stages, not a stage after
them (ENGINE.md 13.1): a frontend stage can start as soon as its engine
stage is done.

**F0: shell and connection** (engine stage 0). The project lives in
`frontend/` at the top of the repository. Main process, engine
discovery, relay, preload, sandbox and policy; the renderer shows a log of
messages. *Runnable:* the app starts, connects and prints `api_info`.

**F1: one view** (engine stage 2). Model, `lines` splices, faces, line
rendering, virtual scrolling, viewport reports, `reveal`, `flush` and
acknowledgement, `reset` and `ui.resync`. *Runnable:* open a large file and
scroll it; reload the page and get the same display back.

**F2: input and geometry** (engine stage 3). Key translation, EditContext,
selection and cursor layers, position conversion, the `layout.*` requests,
messages, the prompt area and popup. *Runnable:* edit with several cursors,
move by visual line in wrapped proportional text, answer a prompt with
completion.

**F3: frame chrome** (engine stage 6). Window tree with dividers, modelines,
gutter, margins and tab stops, panels docked and floating with tabs, inline
minibuffers. *Runnable:* the debugger's layout, with source, a bottom panel
and breakpoints in the gutter.

**F4: the rest of the protocol** (engine stages 3 and 6). Images and the
resource protocol, clipboard, mouse with click counts, file drop, the
application menu, several windows, reconnect with reattach. *Runnable:* an image in a buffer; a second window on the same
buffer; kill the socket and recover.

**F5: finish** (engine stage 7). Performance budgets enforced, themes, basic accessibility
(section 1), packaging hooks for DISTRIBUTION.md.

### 13.2 As built: F5

- **Budgets:** section 11.
- **Themes.** A theme is the engine's (ENGINE 8.3): the text changes colour
  because `face_define` rewrites rules. What the frontend draws around the
  text follows the same way. The engine names a face for each part
  (`ui_faces`), and the page sets a custom property from each on the root
  element (`--rig-bg`, `--rig-sidebar`, `--rig-hover`, `--rig-git-modified`,
  `--rig-button`): the table is in `theme.ts`, and the faces are those of
  `doc/THEMES.md` 5. The stylesheet has no colour of its own, not even as
  a fallback: the engine sends every face. What is left to an opacity is a
  state and not a colour (a button that cannot be pressed, a tab being
  dragged, the icons of the meta bar that are off). `color-scheme` is
  set to light or dark by how bright the background is, for what the
  browser draws itself. A change of theme touches no element and rebuilds
  nothing.
- **Labels.** The root is an `application`. Each view is a `group` labelled
  with its buffer's name; its modeline is labelled "Status line". Panels are
  regions labelled with their names, tab strips are tab lists, dividers are
  separators, and the buttons on a tab strip say what they do. The prompt is
  a dialog labelled with its prompt, its candidates a list box of options
  with the chosen one marked.
- **Messages** are announced: the message strip is a polite live region,
  and an error's toast is an alert.
- **Not done:** the text of a buffer is not exposed as a text field, so a
  screen reader cannot read or follow it (section 1 puts that out of scope).
  The packaging hooks wait for the desktop application, which is deferred.
  None of this has been tried with a screen reader.

### 13.1 As built: F3 and F4

- **The arrangement is rebuilt, the views are not.** When a `layout` event
  differs from the last, the containers (splits, dividers, panels, tab
  strips) are built again and the existing view elements are moved into
  them. A moved element forgets its scroll offset, so a view is told when it
  has been moved and puts back the position its model has.
- **Dividers and panel edges** are dragged locally and then reported:
  `view.split_resized(split, ratios)` and `ui.panel(panel, "resize",
  fraction)`. Both were added to the protocol for this. Tab clicks, the
  close, float, dock and hide buttons, and dragging a tab strip to a side
  (dock there) or to the middle (float) send `ui.panel` and change nothing
  until the engine's `layout` arrives.
- **The capability `panels`** is claimed at attach, which is what makes the
  engine use panels and allow splits for this frontend.
- **Resources.** The URL is `rig-resource://frame-N/ID`. (A bare number
  as the host is read as an address.) The main process learns which files
  may be served by reading `resource_define` out of the lines it relays from
  the engine, the one place it looks inside them; nothing the page says can
  add a file. A resource sent as data becomes a blob URL.
- **Clipboard.** This Electron's clipboard calls are asynchronous and take
  no selection type in their declarations; the Linux primary selection is
  passed through untyped and is untested.
- **Mouse.** A click lands on the nearer edge of the character under it.
  A middle click sends the click, which moves the cursor, and then
  `input.paste` with the selection or clipboard.
- **The menu** shows a key beside an item only when it is a single chord;
  a sequence such as `C-x C-f` cannot be shown by a native menu. Keys are
  displayed, not registered: the key itself still goes to the engine.
  Edit > Paste sends `input.paste`.
- **Engine gone.** A dialog shows the last 25 lines the engine wrote and
  offers to start a new one; every window then attaches afresh.
- **Not done or not verified:** dropping files (the code is there; a real
  drop cannot be made from the smoke test); gutter columns on the
  right and image marks in the gutter (drawn, but the engine does not send
  either yet); `busy`; named places for minibuffers; resizing a
  floating panel; the native dialog itself, which the smoke test answers in
  code. Everything was run off screen: pictures of the page were saved and
  looked at, but nobody has used the window by hand.

## 14. Open questions

None at present. The default fonts are chosen in DISTRIBUTION.md section 9.

## 15. Protocol additions this document needed

All are now in ENGINE.md (draft 13):

- `input.mouse` carries a click count.
- `input.drop(paths, view, line, offset)`.
- `input.hover(view, line, offset)` when the pointer has rested on text for
  600 ms, and `input.hover(view, 0, 0)` when it then leaves that place, a
  button or a key is pressed, or the wheel turns (LSP.md 6).
- `ui.open_frame(options)`, engine to client.
- `ui.scale(percent)`, engine to client, with the capability `scale` (8.5).
- The `menu` redraw event.
- `layout.scroll(view, position, count)`, engine to client (7). In a
  frontend that does not answer it, `scroll_line_down` and `scroll_line_up`
  only show a message.

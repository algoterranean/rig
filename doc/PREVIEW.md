# A Markdown file drawn as a document

Status: built (ALG-17), all three stages. Section 9 says what was built and
what was not.

The ticket: like VSCode, a Markdown file has a preview of the rendered text.
A double click on a place in the text brings up the preview at that place.
A double click in the preview brings back the text, with the cursor at the
place that was clicked. The preview is drawn in the same window, so that it
takes no more room.

## 1. What is there already

- A window shows a buffer's text, and the Electron frontend holds only the
  lines near what is seen (ENGINE 4.3). It never has the whole of a file.
- A window can show something other than its text: the viewer of a picture
  or a film is drawn over the text while the window's `info` has `media`
  (doc/MEDIA.md).
- A mouse event is a key such as `<double-mouse-1>`, bound like any other
  key. A double click selects the word under it.
- A file is Markdown by its name (`MarkdownMode`). Its grammar is used for
  colour, and is not always installed.
- "Content from files is never treated as markup or code" (FRONTEND 1), and
  "nothing received from the engine is parsed as HTML" (FRONTEND 9).
- Neither the engine nor the frontend depends on a library at run time.

## 2. Decisions

| # | Decision | Reason |
|---|---|---|
| P1 | The engine parses the Markdown and sends a **document**: a tree of blocks (headings, paragraphs, lists, tables, code) as JSON. The frontend makes an element for each block and puts text in it as text. No HTML is made, sent or parsed. | The rule that file content is never markup stays whole, and so the preview cannot run a script or fetch anything. The engine has the whole text, and the frontend does not. |
| P2 | The parser is the engine's own (`rig/markdown.py`), with no dependency. It covers the Markdown that people write: CommonMark's blocks and inlines, and GitHub's tables, task lists, struck-out text and bare addresses. | The engine has no dependencies at run time. The tree-sitter grammar is optional, and it gives a syntax tree, not a document. |
| P3 | HTML inside a Markdown file is shown as the text that it is. A comment is left out, and `<br>` breaks a line. | P1. A README that centres a logo with `<p align="center">` shows that tag as text. This is the cost of P1, and section 9 lists it. |
| P4 | Every block carries the line of the source that it starts on, and every run of text carries its line and offset. | A double click in either view is turned into a place in the other by these numbers, to the character where the text is literal. |
| P5 | The preview belongs to **a window and a buffer**: a window shows either the text of its buffer or the preview of it. Another window on the same buffer is not changed, and a window remembers the choice for each of its tabs. | "In the same window" is the ticket. A split then gives the text and the preview side by side, and the preview follows the typing. |
| P6 | A double click in the text of a Markdown buffer shows the preview at that place (`<double-mouse-1>` in the mode's keymap). A double click in the preview shows the text with the cursor there (`<preview-double-mouse-1>`). `C-c C-c` and **View > Preview** change between the two from the keyboard. | The ticket. A double click in Markdown text no longer selects a word. A user who wants that back binds the key to `mouse.select_word`. |
| P7 | A single click in the preview puts the cursor at that place in the text, which is not seen. | The window takes the keyboard as any window does, and `C-c C-c` after a click arrives where the click was. |
| P8 | While a window shows the preview, a command run from it cannot change the buffer's text. Keys that move by a line or a page scroll the preview. | The text is not seen, so a key that changed it would do so without the user seeing. |
| P9 | The place is kept in both directions. A double click puts the clicked place at the height on the screen where it was clicked, whichever way it goes. Going back by key shows the text that the preview was showing, and puts the cursor at the top of it if the cursor was not in it. | The ticket asks for "the view at the location clicked". Without this, a change of view is a jump. The cursor is moved because the text is always shown with its cursor in sight. |
| P10 | A picture named in the file is shown when it is a file on this machine of a kind that `doc/MEDIA.md` shows. It reaches the page as a resource that the engine defines. A picture at a web address is not fetched, and its description is shown in its place. | The page's policy lets images come from the resource scheme only, and a preview that fetched from the network would report to a server that the file was opened. |
| P11 | A link shows where it leads when the pointer is over it. A click on a link to a heading of the same file goes to that heading. Other links do nothing yet. | Nothing in the application opens a web address today, and adding that is a decision of its own (section 9). |
| P12 | A frontend says that it can draw a preview with the capability `preview`. For a frame without it the commands refuse, and a double click selects a word as before. | A terminal cannot draw this document, and must not be left with keys that scroll a preview it does not show. |

## 3. The document

`rig.markdown.parse(text)` returns a list of blocks. Each is a
dictionary with `t` (its kind) and `line` (the line it starts on, from 1).

| Block | Fields |
|---|---|
| `heading` | `level` (1 to 6), `id` (the name a link reaches it by, made as GitHub makes it), `c` (inlines) |
| `p` | `c` (inlines) |
| `code` | `text`, `first` (the line of the source that is the first line of `text`), `cols` (the offset at which each line of `text` begins in its source line), `lang` if the fence names one |
| `html`, `front` | As `code`. `html` is a block of HTML, shown as text. `front` is the settings between two lines of `---` at the top of a file. |
| `quote` | `c` (blocks) |
| `list` | `ordered`, `tight`, `start` if it is not 1, `c` (items) |
| `item` | `task` (true or false) if it is a task, `c` (blocks) |
| `rule` | |
| `table` | `align` (for each column `left`, `center`, `right` or null), `head` (a list of inlines for each cell), `rows` (each `{line, c}` with a list of inlines for each cell) |

An inline is a list. Offsets count code points, as everywhere in the
protocol.

| Inline | Meaning |
|---|---|
| `["t", text, line, offset]` | Text. Its characters are those of the source from that place on, one for one. An entity such as `&amp;` is a run of its own. A run that is `"\n"` is the end of a line inside a paragraph. |
| `["code", inlines]` | Code in a line. Its inlines are text only: one run for each line of the source that the code is on, with a space between them. |
| `["em" \| "strong" \| "del", inlines]` | Emphasis, strong emphasis, struck-out text. |
| `["a", destination, title, inlines]` | A link. |
| `["img", source, description, title, line, offset]` | A picture. The engine adds two more items before sending: the resource to draw (or null) and its version. |
| `["br"]` | A break in a line. |

## 4. The engine

- `rig/markdown.py` is the parser. It is a pure function of the text.
- `Mode.preview(text)` returns the document for a buffer in that mode, or
  None. `MarkdownMode` returns `markdown.parse(text)`. Another mode can be
  given a preview by overriding it.
- `rig/preview.py` holds the document of a buffer, parsed once for each
  state of its text, and the resources of its pictures. It also holds the
  keymap of a window that shows a preview.
- `View` has `preview` (whether it shows one), `show_preview` and
  `hide_preview`. `View.sync` sends the document when the frontend has not
  got the current one, and sends `null` when the window goes back to text.
- Every command ends by revealing the cursor wherever is nearest. A reveal
  that `hide_preview` asked for at a chosen height is kept through that.
- The dispatcher puts the preview's keymap first for a view that shows one.
  It also makes the buffer refuse changes for the length of a command that
  is run from such a view.
- `rpc/ui.py` turns a mouse event whose area is `preview` into a key with
  `preview-` in it. `preview.viewport` is how the frontend says which lines
  of the source the preview shows.

Commands, all in `rig/std/preview.py`:

| Command | Key | Does |
|---|---|---|
| `preview.toggle` | `C-c C-c` in Markdown; View > Preview | Shows the preview, or the text again. |
| `preview.show_at_click` | `<double-mouse-1>` in Markdown | Puts the cursor where the mouse is and shows the preview there. |
| `preview.set_cursor` | `<preview-mouse-1>` | Puts the cursor at the place in the text that was clicked in the preview. |
| `preview.text_at_click` | `<preview-double-mouse-1>` | The same, and shows the text. |
| `preview.scroll_down`, `preview.scroll_up` | `C-v`, `<next>`, `<space>`; `M-v`, `<prior>`, `S-<space>` | Scroll by a page. |
| `preview.line_down`, `preview.line_up` | `C-n`, `<down>`; `C-p`, `<up>` | Scroll by a line. |
| `preview.top`, `preview.bottom` | `M-<`, `<home>`; `M->`, `<end>` | Go to either end. |

### Protocol (additions; no version change)

| Message | Meaning |
|---|---|
| Capability `preview` in `ui.attach` | This frontend draws previews. |
| `["preview", view, {version, blocks} \| null]` | Draw this document in place of the view's text, or stop doing so. |
| `["preview_action", view, action, ...]` | `reveal line offset align` scrolls to a place in the source. `align` is `same` (the height that the line has in the text view), `top` or `center`. The others are `page_down`, `page_up`, `line_down`, `line_up`, `top` and `bottom`. |
| `["reveal", view, line, offset, "same"]` | A new value of `align` for the text: the line goes where the mouse was last pressed in the preview of that view. |
| `input.mouse` with area `preview` | A press in the preview. Its line and offset are those of the source. |
| `preview.viewport(view, first, last)` | The lines of the source that the preview shows, sent when that changes. |

## 5. The Electron frontend

- `frontend/src/renderer/preview.ts` has what needs no page: the types of
  the document, and the search that turns a line and offset into the piece
  of the document that holds it and back.
- `frontend/src/renderer/previewview.ts` draws the document over the view's
  text, as the media viewer is drawn. It makes elements with
  `createElement` and sets text with `textContent` only.
- A press in the preview is hit-tested there, and sent as `input.mouse`
  with the area `preview`.
- When a document is replaced by a newer one, the line that was at the top
  stays at the top.
- The look is the theme's: the frame's fonts and colours, a measure of
  about 80 characters, and code in the editor's own face.

## 6. Safety

- No markup crosses from the file to the page (P1, P3). The document is
  data, and the page makes each element itself, from a fixed list of kinds.
- A link is not an `<a href>`. It is a span that the page's own code
  handles, so no address in a file is ever navigated to.
- A picture is drawn by an `<img>` whose source is a resource of the
  frame, as in MEDIA 5. An SVG drawn so runs no script and fetches nothing.
- A Markdown file can name any picture on the machine by its path, and the
  preview will draw it. Nothing can be sent anywhere, because the page
  cannot reach the network.

## 7. Stages

1. The parser, and this document.
2. The engine: the state of a window, the protocol, the commands and keys.
3. The Electron frontend: the drawing, the mouse, the look.

## 8. Verification

- Unit tests of the parser (`tests/test_markdown.py`): each kind of block
  and inline, the places they carry, and that HTML comes out as text.
- Engine tests through `HeadlessUI` (`tests/test_preview.py`): the
  document a frame is sent and when; both double clicks; that a command
  cannot change the text from a preview; that a second window is not
  changed; that a frame without the capability is not sent one.
- Frontend unit tests (`frontend/test/preview.test.ts`): the search from a
  place in the source to a piece of the document and back.
- `npm run smoke`: a Markdown file is opened, double-clicked into the
  preview and back; the elements drawn are checked; hostile text in the
  file is seen to be inert; pictures are looked at.

## 9. As built

All three stages are built as sections 2 to 6 describe. These points add to
them.

- **The modeline and the status bar** show "Markdown Preview" as the mode
  while a window shows the document.
- **A command that is refused** part of the way through leaves the cursors
  of the text where they were. Without this, a refused `C-k` left a
  selection in text that nobody could see.
- **The place that was gone to** is marked for a moment by a fading
  background on its block, so that the eye finds it.
- **Pictures arrive after the document is drawn**, and change the heights
  above the place that was gone to. The preview scrolls to that place
  again when each one arrives, until the user scrolls.
- **The capability is in the engine's list** (`rpc/api.py`), which drops
  any capability that it does not have a name for.

What was verified: the parser by 30 unit tests, the engine by 16 tests
through `HeadlessUI`, the search between text and document by 9 frontend
unit tests, and the window by 6 checks of `npm run smoke` with pictures
that were looked at. The whole Python suite was run, because the change
reaches the dispatcher, the buffer and the window.

What was not built:

- **Links do not open.** A link to a heading of the same file works. A
  link to another file or to a web address shows its target when the
  pointer is over it, and does nothing when clicked. Opening a web address
  needs the application to be allowed to start a browser, which is a
  decision of its own.
- **HTML is text** (P3). A file that lays itself out with HTML tags shows
  those tags.
- **Code in a fence has no colour.** The engine colours buffers, and a
  fence is not one.
- **Footnotes, mathematics and definition lists** are not parsed, and come
  out as the paragraphs that they are written as.
- **The parser is not tested against the CommonMark suite.** It follows
  the specification for the common cases, and the unusual ones (deeply
  nested emphasis, lazy continuation after a list inside a quotation) may
  differ from other renderers.
- **Nothing in the preview can be selected or copied**, and a search
  (`C-s`) moves the cursor in the text that is not seen.
- **The whole document is drawn again** when the text changes. This is
  not noticeable for a file of a few thousand lines, and it has not been
  measured for a larger one.
- **The choice is not saved** with the session: a window that is restored
  shows text.
- **A terminal frontend has no preview** (P12).

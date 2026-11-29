# Files that are looked at, not edited

Status: built (ALG-10), both stages. Section 8 says what was built and what
was not.

The ticket: open and view images (PNG, JPEG, SVG and the rest), PDFs, audio
and video in the GUI.

## 1. What is there already

- A file is opened by reading all of it and decoding it as text
  (`BufferList.visit`). A photograph opened so is megabytes of nonsense; a
  film is read into memory whole.
- A line of a buffer can show an image (ENGINE 4.3, FRONTEND 9): the engine
  defines a *resource* for a frame, and the Electron frontend's main process
  serves that file, and no other, to the page at
  `rig-resource://frame-N/ID`.
- A window's tab is a buffer of the project (WORKSPACE 7), and the file
  tree, the project sidebar and the session all deal in buffers.

## 2. Decisions

| # | Decision | Reason |
|---|---|---|
| M1 | Such a file is opened as a buffer, of a kind that is looked at: a **media buffer**. Its file is not read. Its text is a line or two saying what the file is; it is read-only and cannot be saved. | Everything that lists, switches, tabs and restores files deals in buffers, and goes on working. Nothing has to hold a film in memory. |
| M2 | Which files: by the ending of the name. Images: `png jpg jpeg gif webp bmp ico avif apng svg`. PDF: `pdf`. Audio: `mp3 wav ogg oga flac m4a aac opus weba`. Video: `mp4 m4v webm mov ogv mkv`. | What the browser inside the Electron frontend can show, less what it cannot (TIFF, HEIC). A file whose contents it turns out not to be able to play says so (M7). |
| M3 | The engine says what a window shows: the window's `info` has `media` (kind, resource, type, name, size, a version). The frontend draws a viewer in place of the text. | The engine owns what is shown; the frontend draws it (FRONTEND 2). A terminal frontend, which is not told to draw anything, shows the buffer's text: the line or two of M1. |
| M4 | The file reaches the page by the resource scheme that is there, widened: a resource may be a file of any of these kinds, and the main process answers a request for a *range* of it. | One guarded way in for files (FRONTEND 9). Without ranges a film cannot be moved about in, and some are not played at all. |
| M5 | Each kind has a major mode (`image`, `pdf`, `audio`, `video`), which a file gets by being opened so, not by a pattern. Keys in them: `+` `-` `0` `1` for an image's size, space for playing and pausing. | A mode is where keys and a name in the status bar come from. Not by pattern, so that an SVG opened as text is XML. |
| M6 | An SVG is an image when opened, and a command shows it as text instead (`media.as_text`), and back (`media.view`). The same goes for any of these files. | The ticket names SVG as an image; it is also something people write. |
| M7 | What cannot be shown says so in the viewer, with the reason the browser gives. | Endings do not say what codec is inside. |
| M8 | The viewer's own controls take the mouse. The keyboard stays the editor's, except inside a PDF, which is a document of its own. | Keys are commands everywhere else. A PDF's viewer is the browser's, in a frame. |

## 3. The engine

- `rig/media.py`: the kinds and their endings; `Media` (kind, path,
  type); what the buffer's text says.
- `BufferList.visit(path)` makes a media buffer for such a file, unless
  asked for it `as_text`. `Buffer.media` is set, the buffer is read-only,
  and `Buffer.save` refuses.
- `Resources.file(path, kind)`: a resource that is a file of a kind.
- `Window.info()` adds `media` for a media buffer and has the frame define
  its resource. The version is the file's time of change, so that a file
  written again is fetched again.
- Commands: `media.zoom_in`, `media.zoom_out`, `media.zoom_fit`,
  `media.zoom_actual`, `media.play_pause`, `media.as_text`, `media.view`.
  The first five tell the frontend what to do to the viewer of the focused
  window (`["media_action", view, action]`); how big an image is drawn is
  the frontend's to know.

### Protocol (additions; no version change)

| Message | Meaning |
|---|---|
| `win_info`'s `media: {kind, resource, mime, name, size, version}` | This view shows a file, not text. |
| `["resource_define", id, kind, {path, mime}]` with `kind` one of `image`, `pdf`, `audio`, `video` | A file the frame may fetch. |
| `["media_action", view, action]` | Do `zoom_in`, `zoom_out`, `zoom_fit`, `zoom_actual` or `play_pause` to that view's viewer. |

## 4. The Electron frontend

- **Main process.** A resource of any kind is recorded as an image's is. A
  request with a `Range` is answered with that part of the file (206), and
  the type is the one the engine gave. The page's policy lets media and a
  frame come from the resource scheme and nowhere else.
- **The viewer** (`frontend/src/renderer/media.ts`), over the view's text:
  - *Image*: fitted to the window, never drawn larger than it is unless
    asked; `+`, `-`, fit and actual size, by key, by buttons, and by the
    wheel with Ctrl or Cmd; scrolled when it is larger than the window; on
    a chequered ground, so that what is transparent is seen to be. Its
    size in pixels is shown.
  - *Audio* and *video*: the browser's own player and controls.
  - *PDF*: the browser's own viewer, in a frame.
  - A bar along the bottom with the name, the size and the kind.

## 5. Safety

- The page can fetch only what the engine defined for its frame, as before.
- An image is drawn by an `<img>`, in which an SVG runs no script and
  fetches nothing.
- A PDF is shown by the browser's viewer in a frame of the resource scheme;
  the page's policy does not let that frame be anything else.
- The description in the buffer is the engine's text; nothing from the file
  is put in it.

## 6. Stages

1. The engine: media buffers, modes, resources, `info`, commands.
2. The Electron frontend: ranges, the policy, the viewer.

## 7. Verification

- Engine tests through `HeadlessUI`: each kind opens as a media buffer
  without its file being read; it cannot be changed or saved; `info` and the
  resource the frame is sent; a file with no such ending is text as ever;
  `as_text` and back; the commands' events; a session restores one.
- `npm run smoke`: an image, an SVG, a sound, a film and a PDF made by the
  test are opened; each is seen to have loaded (its size, its length); the
  image's sizes by key and button; a range is answered; a file that is not
  what its name says is said to be unshowable; pictures looked at.

## 8. As built

Both stages, as designed, with these additions:

- **The type a file is served as is the engine's**, from the ending of its
  name, and the answer says not to guess otherwise (`nosniff`): a page of
  HTML called `x.pdf` is offered to the PDF viewer as a PDF and is not run
  as a page.
- **The PDF viewer needs the browser's plug-ins on** (`plugins: true` in the
  window's preferences). The page's policy lets a frame come from the
  resource scheme only.
- **A press on the viewer is left to it** (a player's slider is dragged by
  the browser), the window it is in is given the keyboard, and when the
  button comes up the browser's focus goes back to the text, so that what
  is typed next is the editor's.
- **A step larger or smaller stops at 100%** on the way by.
- **A very small film is drawn large enough for its controls to be used.**
- **A resource that is not an image is not sent as bytes** to a frontend
  that cannot read the engine's files: such a frontend does without.

Verified:

- `tests/test_media.py` (8): which files; that a file is not read (a film
  of two gigabytes that are not there); what the frame is told and the
  version changing when the file is written again; that it cannot be
  changed or saved, and the file is as it was; each kind's mode and keys;
  an SVG as an image and as text and back; a file that is not there yet;
  a session bringing one back.
- `frontend/test/media.test.ts` (4): ranges, fitting, steps of size, and
  how sizes and lengths are said.
- `npm run smoke`, nine checks under `media.`, with files the test makes: a
  PNG at its own size; one larger than the window fitted, and resized by
  key and by button; an SVG, and its text when asked; a WAV played and
  paused by the space bar; a WebM film whose size and length are read and
  which is moved about in; a part of a file answered with 206, a range
  past its end with 416, an undefined resource with 404; a PDF given to
  the browser's viewer; a file that is not what its name says; the viewer
  going with its buffer. Pictures were saved and looked at for each kind:
  the PDF's page is drawn by the browser's viewer.

Not done, and not verified:

- **Inside a PDF the keyboard is the PDF viewer's** (M8): a click in it
  takes the keys until a click elsewhere. Menu shortcuts still work.
- **Which codecs play is the browser's.** A `.mov` or `.mkv` with something
  Chromium does not decode says it cannot be shown. Only WAV and VP8 in
  WebM were played here.
- **The terminal frontend** shows the note about the file and nothing else.
- **No animation controls** for a GIF, no rotation, no page keys for a PDF
  from the editor's side.
- **By a person in a visible window, with sound**: not done here. Nothing
  was listened to.
- Linux and Windows were not tried by hand; CI runs the smoke test on Linux.

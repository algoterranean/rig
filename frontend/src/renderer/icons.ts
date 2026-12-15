// The icons of the file tree (WORKSPACE 5.4): one for each row, saying at a
// glance what kind of thing it is.
//
// They are drawn here, each a few strokes in a 16 by 16 box, and none is
// taken from anywhere.  A file of a language has that language's letters in
// its colour; other files have a small picture of what they are; a folder is
// a folder, open or shut.  Which a file gets is decided by its name alone.

export type Shape =
  | "folder" | "folder-open" | "file" | "text" | "image" | "audio" | "video" | "archive" | "gear" | "lock"
  | "git" | "terminal" | "database" | "table" | "letters"; // prettier-ignore

export interface Icon {
  shape: Shape;
  /** A colour of its own, or null for the colour of the text around it. */
  colour: string | null;
  /** For "letters": what is written, three characters at most. */
  letters?: string;
}

// The theme's hues (doc/THEMES.md 5.4), as the custom properties that
// `theme.ts` sets from the faces `hue-red` and the rest.
const BLUE = "var(--rig-hue-blue)";
const YELLOW = "var(--rig-hue-yellow)";
const ORANGE = "var(--rig-hue-orange)";
const RED = "var(--rig-hue-red)";
const GREEN = "var(--rig-hue-green)";
const TEAL = "var(--rig-hue-cyan)";
const PURPLE = "var(--rig-hue-magenta)";
const PINK = "color-mix(in srgb, var(--rig-hue-magenta) 60%, var(--rig-hue-red))";
const GREY = "var(--rig-hue-grey)";
const FOLDER = "color-mix(in srgb, var(--rig-hue-yellow) 60%, var(--rig-hue-orange))";

const letters = (text: string, colour: string): Icon => ({ shape: "letters", colour, letters: text });
const plain = (shape: Shape, colour: string | null = null): Icon => ({ shape, colour });

// By the ending of the name, lower case, without its dot.
// (Maps, not objects: a file may be called `constructor`, and an object has one of those already.)
const BY_ENDING = new Map<string, Icon>();
const endings = (names: string, icon: Icon) => {
  for (const name of names.split(" ")) BY_ENDING.set(name, icon);
};
// Languages: their letters, in a colour of their own.
endings("py pyi pyw", letters("py", BLUE));
endings("ipynb", letters("nb", ORANGE));
endings("js mjs cjs", letters("js", YELLOW));
endings("jsx", letters("jsx", YELLOW));
endings("ts mts cts", letters("ts", BLUE));
endings("tsx", letters("tsx", BLUE));
endings("html htm xhtml", letters("<>", ORANGE));
endings("vue", letters("vue", GREEN));
endings("svelte", letters("sv", ORANGE));
endings("css", letters("css", BLUE));
endings("scss sass less", letters("css", PINK));
endings("xml xsd xsl xslt plist", letters("</>", ORANGE));
endings("json jsonc json5 jsonl ndjson geojson webmanifest", letters("{}", YELLOW));
endings("md markdown mdown mkd mdx rmd qmd", letters("md", BLUE));
endings("rst rest", letters("rst", GREY));
endings("tex ltx sty cls bib", letters("tex", TEAL));
endings("org", letters("org", GREEN));
endings("c", letters("c", BLUE));
endings("h", letters("h", PURPLE));
endings("cpp cc cxx c++", letters("c++", BLUE));
endings("hpp hh hxx h++", letters("h++", PURPLE));
endings("m mm", letters("m", BLUE));
endings("rs", letters("rs", ORANGE));
endings("go", letters("go", TEAL));
endings("zig", letters("zig", YELLOW));
endings("java", letters("jv", RED));
endings("kt kts", letters("kt", PURPLE));
endings("scala sc", letters("sc", RED));
endings("cs", letters("c#", GREEN));
endings("fs fsx", letters("f#", BLUE));
endings("swift", letters("sw", ORANGE));
endings("dart", letters("dt", TEAL));
endings("rb erb gemspec", letters("rb", RED));
endings("php", letters("php", PURPLE));
endings("pl pm", letters("pl", BLUE));
endings("lua", letters("lua", BLUE));
endings("r", letters("r", BLUE));
endings("jl", letters("jl", PURPLE));
endings("ex exs", letters("ex", PURPLE));
endings("erl hrl", letters("erl", RED));
endings("hs lhs", letters("hs", PURPLE));
endings("ml mli", letters("ml", ORANGE));
endings("clj cljs cljc edn", letters("clj", GREEN));
endings("el", letters("el", PURPLE));
endings("lisp cl scm ss rkt", letters("()", GREY));
endings("asm s", letters("asm", GREY));
endings("graphql gql", letters("gql", PINK));
endings("cmake", letters("cm", GREEN));
endings("mk mak", letters("mk", ORANGE));
endings("diff patch", letters("±", GREEN));
endings("pdf", letters("pdf", RED));
endings("ttf otf woff woff2 eot", letters("Aa", GREY));
// What is not a language: a picture of what it is.
endings("sh bash zsh fish csh tcsh ksh ps1 psm1 bat cmd", plain("terminal", GREEN));
endings("sql sqlite sqlite3 db", plain("database", YELLOW));
endings("csv tsv psv xlsx xls ods", plain("table", GREEN));
endings("toml yaml yml ini cfg conf properties env editorconfig", plain("gear", GREY));
endings("lock", plain("lock", GREY));
endings("txt text log", plain("text"));
endings("png apng jpg jpeg gif webp bmp ico avif svg tif tiff heic psd", plain("image", PURPLE));
endings("mp3 wav ogg oga flac m4a aac opus weba mid midi", plain("audio", TEAL));
endings("mp4 m4v webm mov ogv mkv avi", plain("video", PINK));
endings("zip tar gz tgz bz2 xz zst 7z rar jar whl deb rpm dmg iso", plain("archive", YELLOW));

// By the whole name, lower case: these come before the ending.
const BY_NAME = new Map<string, Icon>();
const names = (list: string, icon: Icon) => {
  for (const name of list.split(" ")) BY_NAME.set(name, icon);
};
names(".gitignore .gitattributes .gitmodules .gitkeep .mailmap", plain("git", ORANGE));
names("dockerfile containerfile .dockerignore", letters("dk", BLUE));
names("makefile gnumakefile", letters("mk", ORANGE));
names("cmakelists.txt", letters("cm", GREEN));
names("license licence copying notice authors contributors changelog", plain("text"));
names("package-lock.json yarn.lock pnpm-lock.yaml cargo.lock poetry.lock uv.lock pdm.lock gemfile.lock composer.lock go.sum", plain("lock", GREY));
names(".env .envrc .editorconfig .npmrc .prettierrc .eslintrc .babelrc .clang-format .clang-tidy pipfile", plain("gear", GREY));
names("go.mod go.work", letters("go", TEAL));
names("gemfile rakefile", letters("rb", RED));

/** The icon for a row of the file tree. */
export function iconFor(name: string, directory: boolean, open = false): Icon {
  if (directory) return plain(open ? "folder-open" : "folder", FOLDER);
  const lower = name.toLowerCase();
  const whole = BY_NAME.get(lower);
  if (whole) return whole;
  // `.env.local` is an `.env`; `Dockerfile.dev` a Dockerfile.
  const stem = lower.startsWith(".") ? `.${lower.slice(1).split(".")[0]}` : (lower.split(".")[0] ?? "");
  if (stem !== lower && (stem === ".env" || stem === "dockerfile")) return BY_NAME.get(stem) as Icon;
  const dot = lower.lastIndexOf(".");
  // A name that is all ending (`.bashrc`) has none.
  const ending = dot > 0 ? lower.slice(dot + 1) : "";
  return BY_ENDING.get(ending) ?? plain("file");
}

const SVG = "http://www.w3.org/2000/svg";
type Attrs = Record<string, string | number>;

function make(tag: string, attrs: Attrs): SVGElement {
  const made = document.createElementNS(SVG, tag);
  for (const [name, value] of Object.entries(attrs)) made.setAttribute(name, String(value));
  return made;
}

const STROKE: Attrs = { fill: "none", stroke: "currentColor", "stroke-width": 1.2, "stroke-linecap": "round", "stroke-linejoin": "round" };
const PAGE = "M4 1.8h5.2L12.5 5v9.2h-8.5z";

// What each shape is made of.  `currentColor` is the icon's own colour.
const DRAWINGS: Record<Exclude<Shape, "letters">, () => SVGElement[]> = {
  folder: () => [make("path", { d: "M1.6 4.1c0-.6.4-1 1-1h3.3l1.4 1.5h6.1c.6 0 1 .4 1 1v6.8c0 .6-.4 1-1 1H2.6c-.6 0-1-.4-1-1z", fill: "currentColor" })],
  "folder-open": () => [
    make("path", { d: "M1.6 12.2V4.1c0-.6.4-1 1-1h3.3l1.4 1.5h5.6c.6 0 1 .4 1 1v1", ...STROKE }),
    make("path", { d: "M1.7 12.9l1.9-5.5c.1-.4.5-.7.9-.7h9.8c.6 0 1 .6.8 1.200l-1.600 4.800c-.1.400-.5.700-.900.700H2.300c-.4 0-.7-.300-.600-.500z", fill: "currentColor" }),
  ],
  file: () => [make("path", { d: PAGE, ...STROKE }), make("path", { d: "M9.2 1.8V5h3.3", ...STROKE })],
  text: () => [make("path", { d: PAGE, ...STROKE }), make("path", { d: "M6 7.2h4.500M6 9.400h4.500M6 11.600h3", ...STROKE })],
  image: () => [
    make("rect", { x: 1.8, y: 2.8, width: 12.4, height: 10.4, rx: 1.2, ...STROKE }),
    make("circle", { cx: 5.4, cy: 6.2, r: 1.2, fill: "currentColor" }),
    make("path", { d: "M2.4 12l3.4-3.400 2.300 2.200 2.700-3.200 3 4.400", ...STROKE }),
  ],
  audio: () => [
    make("path", { d: "M6 11.500V3.600l6.500-1.400v7.900", ...STROKE }),
    make("ellipse", { cx: 4.4, cy: 11.6, rx: 1.8, ry: 1.4, fill: "currentColor" }),
    make("ellipse", { cx: 10.9, cy: 10.2, rx: 1.8, ry: 1.4, fill: "currentColor" }),
  ],
  video: () => [make("rect", { x: 1.8, y: 3.2, width: 12.4, height: 9.6, rx: 1.4, ...STROKE }), make("path", { d: "M6.600 5.900v4.200l3.700-2.100z", fill: "currentColor" })],
  archive: () => [
    make("rect", { x: 2.6, y: 1.8, width: 10.8, height: 12.4, rx: 1.2, ...STROKE }),
    make("path", { d: "M8 2.400v1.300M8 5v1.300M8 7.600v1.300", ...STROKE }),
    make("rect", { x: 6.9, y: 10, width: 2.2, height: 2.2, rx: 0.4, fill: "currentColor" }),
  ],
  gear: () => {
    const teeth = make("g", { fill: "currentColor" });
    for (let turn = 0; turn < 8; turn++) teeth.append(make("rect", { x: 7.1, y: 1.6, width: 1.8, height: 2.6, rx: 0.4, transform: `rotate(${turn * 45} 8 8)` }));
    return [teeth, make("circle", { cx: 8, cy: 8, r: 3.2, fill: "none", stroke: "currentColor", "stroke-width": 1.7 })];
  },
  lock: () => [make("path", { d: "M5.300 7.200V5.300a2.700 2.700 0 0 1 5.400 0v1.900", ...STROKE }), make("rect", { x: 3.6, y: 7.2, width: 8.8, height: 6.6, rx: 1.2, fill: "currentColor" })],
  git: () => [
    make("path", { d: "M4.600 5.600v4.800M4.600 8.800c0-1.800 6.800-.600 6.800-3.200", ...STROKE }),
    make("circle", { cx: 4.6, cy: 3.9, r: 1.6, fill: "currentColor" }),
    make("circle", { cx: 4.6, cy: 12.1, r: 1.6, fill: "currentColor" }),
    make("circle", { cx: 11.4, cy: 3.9, r: 1.6, fill: "currentColor" }),
  ],
  terminal: () => [make("rect", { x: 1.6, y: 2.6, width: 12.8, height: 10.8, rx: 1.4, ...STROKE }), make("path", { d: "M4.300 6l2.300 2-2.300 2M8.300 10.200h3.200", ...STROKE })],
  database: () => [
    make("ellipse", { cx: 8, cy: 4, rx: 5, ry: 2, ...STROKE }),
    make("path", { d: "M3 4v8c0 1.100 2.200 2 5 2s5-.900 5-2V4M3 8c0 1.100 2.200 2 5 2s5-.900 5-2", ...STROKE }),
  ],
  table: () => [make("rect", { x: 1.8, y: 2.8, width: 12.4, height: 10.4, rx: 1.2, ...STROKE }), make("path", { d: "M1.800 6.300h12.400M1.800 9.700h12.400M6 2.800v10.400", ...STROKE })],
};

/** ICON drawn, to go at the start of a row.  It says nothing to a screen reader: the name beside it does. */
export function iconElement(icon: Icon): SVGSVGElement {
  const svg = make("svg", { viewBox: "0 0 16 16", width: 16, height: 16, "aria-hidden": "true", class: `rig-file-icon rig-icon-${icon.shape}` }) as SVGSVGElement;
  // (Set as a style, which a rule of the sheet does not outdo as it would an attribute.)
  if (icon.colour !== null) svg.style.color = icon.colour;
  else svg.classList.add("rig-icon-plain");
  svg.dataset["shape"] = icon.shape;
  if (icon.shape === "letters") {
    const written = icon.letters ?? "";
    svg.dataset["letters"] = written;
    // One or two letters at a size that is read; three squeezed into the same width.
    const text = make("text", {
      x: 8, y: 11.6, "text-anchor": "middle", fill: "currentColor", "font-size": written.length >= 3 ? 8.6 : 10.4,
      "font-weight": 700, "font-family": "ui-sans-serif, system-ui, -apple-system, 'Segoe UI', sans-serif",
    }); // prettier-ignore
    if (written.length >= 3) {
      text.setAttribute("textLength", "15");
      text.setAttribute("lengthAdjust", "spacingAndGlyphs");
    }
    text.textContent = written;
    svg.append(text);
    return svg;
  }
  // (A shape there is no drawing for is a blank page, not an error that leaves the tree undrawn.)
  svg.append(...(Object.hasOwn(DRAWINGS, icon.shape) ? DRAWINGS[icon.shape] : DRAWINGS.file)());
  return svg;
}

/**
 * The symbols of the chrome (doc/CONSISTENCY.md stage 5): the tools of the
 * sidebars and the panels, a tab's close button, the copy button, the field
 * that searches, and the sign of a conversation.  One set, drawn for Rig as
 * strokes in a 16 by 16 box, all of one width, so that no glyph of a font
 * stands among them.  Each is a list of SVG paths.
 */
export const SYMBOLS: Record<string, string[]> = {
  plus: ["M8 3.5v9", "M3.5 8h9"],
  minus: ["M3.5 8h9"],
  close: ["M4.5 4.5l7 7", "M11.5 4.5l-7 7"],
  check: ["M3.5 8.5l3 3 6-7"],
  // An arrow that comes round.
  refresh: ["M12.5 8a4.5 4.5 0 1 1-1.4-3.3", "M12.8 2.8v2.6h-2.6"],
  // A folder with a plus at its corner.
  "new-folder": ["M2 4h4l1.5 1.5H14v7H2z", "M10.5 7.5v3", "M9 9h3"],
  // A box with a bar: everything folded.
  "fold-all": ["M3 3.5h10v9H3z", "M5.5 8h5"],
  // A box with a cross: everything unfolded.
  "unfold-all": ["M3 3.5h10v9H3z", "M5.5 8h5", "M8 5.5v5"],
  // A window over another: float the panel.
  float: ["M2.5 6.5h7.5v6.5H2.5z", "M6 6.5V3h7.5v6.5H10"],
  // A frame with its bottom part marked off: dock the panel at the bottom.
  "dock-bottom": ["M2.5 3h11v10h-11z", "M2.5 10h11"],
  // A pushpin, its point down: a pinned tab.
  pin: ["M5.5 2.5h5", "M6.5 2.5v4L4.5 9h7l-2-2.5v-4", "M8 9v4.5"],
  // A square in a circle: stop what was sent from going on, such as a
  // queued prompt from being sent, or what runs, such as a background task
  // (doc/ACP.md 32.4).
  stop: ["M14 8a6 6 0 1 1-12 0a6 6 0 1 1 12 0", "M6 6h4v4H6z"],
  // Two sheets, one over the other.
  copy: ["M5.5 5.5h7v8h-7z", "M3.5 10.5v-8h7"],
  // Four corners pointing out: show it larger, in front of everything.
  enlarge: ["M2.5 6.5v-4h4", "M9.5 2.5h4v4", "M13.5 9.5v4h-4", "M6.5 13.5h-4v-4"],
  // A magnifier.
  search: ["M11 6.8a4.2 4.2 0 1 1-8.4 0a4.2 4.2 0 1 1 8.4 0", "M10 10l3.8 3.8"],
  // The kinds of a conversation's tool calls, in its outline.
  "tool-read": ["M4 1.8h5.2L12.5 5v9.2H4z", "M6.2 8h4", "M6.2 10.5h4"],
  "tool-edit": ["M3 13l.6-2.6L10.5 3.5l2 2-6.9 6.9z", "M9 5l2 2"],
  "tool-delete": ["M3.5 4.5h9", "M6.5 4.5V3h3v1.5", "M4.5 4.5l.7 9h5.6l.7-9"],
  "tool-move": ["M2.5 8h10", "M9.5 5l3 3-3 3"],
  "tool-search": ["M10 6.5a3.5 3.5 0 1 1-7 0a3.5 3.5 0 1 1 7 0", "M9 9l4.5 4.5"],
  "tool-execute": ["M2.5 3h11v10h-11z", "M4.8 6.2l2 1.8-2 1.8", "M8.2 10h3"],
  "tool-think": ["M8 2.5a4 4 0 0 1 2.3 7.3V11.5H5.7V9.8A4 4 0 0 1 8 2.5z", "M6 13.5h4"],
  "tool-fetch": ["M14 8a6 6 0 1 1-12 0a6 6 0 1 1 12 0", "M2 8h12", "M8 2c-2.2 2.2-2.2 9.8 0 12", "M8 2c2.2 2.2 2.2 9.8 0 12"],
  "tool-switch_mode": ["M3 5.5h9", "M10 3.5l2 2-2 2", "M13 10.5H4", "M6 8.5l-2 2 2 2"],
  "tool-other": ["M10.5 8a2.5 2.5 0 1 1-5 0a2.5 2.5 0 1 1 5 0"],
  // A speech bubble: a conversation with an agent.
  conversation: ["M3 2.5h10a1.5 1.5 0 0 1 1.5 1.5v6a1.5 1.5 0 0 1-1.5 1.5H7.5L4.5 14v-2.5H3A1.5 1.5 0 0 1 1.5 10V4A1.5 1.5 0 0 1 3 2.5z"],
};

/** The symbol NAME, drawn in the colour of the text around it; CLASSNAME is added to `rig-symbol`. */
export function symbolElement(name: string, className = ""): SVGSVGElement {
  const svg = make("svg", { viewBox: "0 0 16 16", width: 16, height: 16, "aria-hidden": "true", class: `rig-symbol ${className}`.trim() }) as SVGSVGElement;
  svg.dataset["symbol"] = name;
  for (const d of SYMBOLS[name] ?? []) svg.append(make("path", { d }));
  return svg;
}

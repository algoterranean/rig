// The About window's page (ALG-22), as text: no Electron here, so that it
// can be tested.  The page is a document with no script in it.  The main
// process writes it from what the engine says of itself (`engine.about`) and
// from what Electron says of itself, and about.ts shows it.

export const APP_NAME = "Rig";
export const ABOUT_LABEL = `About ${APP_NAME}`;

/** A licence or a notice: a title, its text, and for some a link below it. */
export interface Notice {
  title: string;
  text: string;
  link?: { label: string; href: string };
}

/** What the engine answers to `engine.about`, as far as this window shows it. */
export interface EngineAbout {
  name: string;
  version: string;
  commit: string;
  copyright: string;
  python: string;
  notices: Notice[];
}

export interface AboutInfo {
  name: string;
  version: string;
  /** The short hash of the commit, or "" when it is not known. */
  commit: string;
  copyright: string;
  /** What it runs on: "Electron 45.5.0", and so on. */
  runtime: string[];
  notices: Notice[];
}

const text = (value: unknown): string => (typeof value === "string" ? value : "");

/**
 * The engine's answer, with nothing taken on trust: a field that is not text
 * is empty, and a notice that is not a title and a text is left out.
 */
export function engineAbout(answer: unknown): EngineAbout {
  const said = (typeof answer === "object" && answer !== null ? answer : {}) as Record<string, unknown>;
  const notices = Array.isArray(said["notices"]) ? (said["notices"] as unknown[]) : [];
  return {
    name: text(said["name"]),
    version: text(said["version"]),
    commit: text(said["commit"]),
    copyright: text(said["copyright"]),
    python: text(said["python"]),
    notices: notices.flatMap((entry) => {
      const notice = (typeof entry === "object" && entry !== null ? entry : {}) as Record<string, unknown>;
      const title = text(notice["title"]);
      const body = text(notice["text"]);
      return title && body ? [{ title, text: body }] : [];
    }),
  };
}

/** What stands for the engine's notices when the engine did not answer. */
export function unanswered(reason: string): Notice {
  return {
    title: APP_NAME,
    text:
      `The engine did not answer (${reason}), so its licence and the notices of the themes cannot be shown here.\n` +
      "They are in the files LICENSE and rig/themes/licences of Rig.",
  };
}

/**
 * Everything the window shows.  The engine's own licence comes first, then
 * what the application is built on (`builtOn`, the frontend's part), then the
 * rest of what the engine carries.
 */
export function aboutInfo(engine: EngineAbout | null, fallback: { version: string; reason: string }, runtime: string[], builtOn: Notice[]): AboutInfo {
  const own = engine && engine.notices.length > 0 ? engine.notices : [unanswered(fallback.reason)];
  return {
    name: engine?.name || APP_NAME,
    version: engine?.version || fallback.version,
    commit: engine?.commit ?? "",
    copyright: engine?.copyright || "Copyright (c) algoterranean",
    runtime: [...(engine?.python ? [engine.python] : []), ...runtime],
    notices: [...own.slice(0, 1), ...builtOn, ...own.slice(1)],
  };
}

export function escapeHtml(value: string): string {
  return value.replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c] as string);
}

/** A copyright line as the window shows it: "© 2026 algoterranean". */
export function copyrightSign(line: string): string {
  return line.replace(/^Copyright\s+(\(c\)|©)\s*/i, "© ");
}

export function versionLine(info: Pick<AboutInfo, "version" | "commit">): string {
  return info.commit ? `Version ${info.version} (${info.commit})` : `Version ${info.version}`;
}

/** The page.  Every piece of text in it is escaped: none of it is markup. */
export function aboutPage(info: AboutInfo): string {
  const notices = info.notices
    .map((notice) => {
      const link = notice.link ? `\n<p><a href="${escapeHtml(notice.link.href)}">${escapeHtml(notice.link.label)}</a></p>` : "";
      return `<h2>${escapeHtml(notice.title)}</h2>\n<pre>${escapeHtml(notice.text)}</pre>${link}`;
    })
    .join("\n");
  const name = escapeHtml(info.name);
  return `<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'self'; img-src 'self'">
<title>About ${name}</title>
<link rel="stylesheet" href="about.css">
</head>
<body>
<header>
<img class="icon" src="icon.png" alt="">
<h1>${name}</h1>
<p class="version">${escapeHtml(versionLine(info))}</p>
<p class="copyright">${escapeHtml(copyrightSign(info.copyright))}</p>
<p class="runtime">${info.runtime.map(escapeHtml).join(" · ")}</p>
</header>
<section class="notices" tabindex="0" aria-label="Licences and notices">
${notices}
</section>
</body>
</html>
`;
}

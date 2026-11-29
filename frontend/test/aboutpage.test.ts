import assert from "node:assert/strict";
import { test } from "node:test";
import { aboutInfo, aboutPage, copyrightSign, engineAbout, escapeHtml, versionLine, type Notice } from "../src/main/aboutpage.ts";

const answer = {
  name: "Rig",
  version: "0.0.1",
  commit: "a6d9c00",
  copyright: "Copyright (c) 2026 algoterranean",
  python: "CPython 3.15.2 (free-threaded)",
  platform: "darwin",
  notices: [
    { title: "Rig", text: "MIT License" },
    { title: "Colour themes", text: "doom-themes (MIT)" },
  ],
};
const electron: Notice[] = [{ title: "Electron 45.5.0", text: "Copyright (c) Electron contributors" }];
const fallback = { version: "9.9.9", reason: "it is not running" };

test("the engine's answer is read as it is given", () => {
  const read = engineAbout(answer);
  assert.equal(read.version, "0.0.1");
  assert.equal(read.commit, "a6d9c00");
  assert.deepEqual(read.notices, answer.notices);
});

test("an answer of the wrong shape gives empty fields and no notices, and throws nothing", () => {
  for (const wrong of [null, undefined, 3, "text", [], { version: 1, notices: "none" }]) {
    const read = engineAbout(wrong);
    assert.equal(read.version, "");
    assert.deepEqual(read.notices, []);
  }
  const mixed = engineAbout({ notices: [{ title: "kept", text: "t" }, { title: "no text" }, { text: "no title" }, null, 7, { title: 1, text: 2 }] });
  assert.deepEqual(mixed.notices, [{ title: "kept", text: "t" }]);
});

test("the version is the engine's, with the commit beside it when it is known", () => {
  const info = aboutInfo(engineAbout(answer), fallback, ["Electron 45.5.0"], electron);
  assert.equal(versionLine(info), "Version 0.0.1 (a6d9c00)");
  assert.equal(versionLine({ version: "0.0.1", commit: "" }), "Version 0.0.1");
  assert.deepEqual(info.runtime, ["CPython 3.15.2 (free-threaded)", "Electron 45.5.0"]);
});

test("the engine's own licence is first, then what the application is built on, then the rest", () => {
  const info = aboutInfo(engineAbout(answer), fallback, [], electron);
  assert.deepEqual(info.notices.map((n) => n.title), ["Rig", "Electron 45.5.0", "Colour themes"]);
});

test("with no answer from the engine the window still says what it can, and why the rest is missing", () => {
  const info = aboutInfo(null, fallback, ["Electron 45.5.0"], electron);
  assert.equal(info.name, "Rig");
  assert.equal(info.version, "9.9.9");
  assert.equal(info.commit, "");
  assert.deepEqual(info.notices.map((n) => n.title), ["Rig", "Electron 45.5.0"]);
  assert.match(info.notices[0]?.text ?? "", /it is not running/);
  assert.match(aboutPage(info), /© algoterranean/);
});

test("the copyright line is shown with the sign", () => {
  assert.equal(copyrightSign("Copyright (c) 2026 algoterranean"), "© 2026 algoterranean");
  assert.equal(copyrightSign("Copyright © 2026 algoterranean"), "© 2026 algoterranean");
  assert.equal(copyrightSign("algoterranean"), "algoterranean");
});

test("the page says the version, the commit and whose it is, and holds every notice", () => {
  const html = aboutPage(aboutInfo(engineAbout(answer), fallback, ["Electron 45.5.0", "Chromium 1.2"], electron));
  assert.match(html, /<h1>Rig<\/h1>/);
  assert.match(html, /<p class="version">Version 0\.0\.1 \(a6d9c00\)<\/p>/);
  assert.match(html, /<p class="copyright">© 2026 algoterranean<\/p>/);
  assert.match(html, /CPython 3\.15\.2 \(free-threaded\) · Electron 45\.5\.0 · Chromium 1\.2/);
  assert.equal([...html.matchAll(/<h2>/g)].length, 3);
  assert.match(html, /<h2>Colour themes<\/h2>\n<pre>doom-themes \(MIT\)<\/pre>/);
});

test("the page runs no script and loads nothing from elsewhere", () => {
  const html = aboutPage(aboutInfo(engineAbout(answer), fallback, [], electron));
  assert.match(html, /Content-Security-Policy" content="default-src 'none'; style-src 'self'; img-src 'self'"/);
  assert.doesNotMatch(html, /<script/i);
});

test("text is never markup: a licence with angle brackets, and a link, are escaped", () => {
  assert.equal(escapeHtml(`<a href="x">&'`), "&lt;a href=&quot;x&quot;&gt;&amp;&#39;");
  const hostile = {
    ...answer,
    name: "<b>N</b>",
    commit: `"><script>alert(1)</script>`,
    notices: [{ title: "<img src=x>", text: "Copyright (C) <year>  <name of author> & others</pre><script>x</script>" }],
  };
  const link = { title: "Chromium", text: "t", link: { label: "Open <that>", href: `rig-app://about/x"onclick="y` } };
  const html = aboutPage(aboutInfo(engineAbout(hostile), fallback, ["<i>"], [link]));
  assert.doesNotMatch(html, /<script|<b>|<img src=x|<i>|"onclick="/);
  assert.match(html, /&lt;year&gt;  &lt;name of author&gt; &amp; others&lt;\/pre&gt;/);
  assert.match(html, /<a href="rig-app:\/\/about\/x&quot;onclick=&quot;y">Open &lt;that&gt;<\/a>/);
});

# Grammars the editor builds for itself

Status: built. Every grammar pinned has been built with it and parses;
forty-four languages are highlighted from grammars built this way, and
Python can be. CI builds them all and tests each language's highlighting
(ALG-7, ALG-8). One language inside another (code in a Markdown fence, a script in HTML)
is section 9.

Decided by the user, 2026-11-28 (ALG-6): rather than wait for tree-sitter
grammars' Python packages to work on a free-threaded Python, or do without,
the editor builds grammars itself.

## 1. Why

A tree-sitter grammar is C: a generated `parser.c` and, for some, a
hand-written `scanner.c`. Its Python package is a thin wrapper that returns a
pointer. Of twelve such packages tried on free-threaded CPython 3.15, four
could be loaded (ENGINE 5.9): the rest either leave the scanner out of their
source package or are compiled against a limited API that the free-threaded
headers reject. The C underneath is fine. So the wrapper is done without:
the sources are compiled into a shared library, and the library is loaded
with `ctypes`.

This is how Neovim, Helix and Emacs get their grammars.

## 2. What it does not change

- **The GIL.** The grammar's library is not a Python extension and loading
  it does nothing to the lock. The tree-sitter *binding* still turns the lock
  on when it is imported, so whether a parse tree is used at all is still the
  option `tree_sitter` (ENGINE 5.9): `auto`, `always`, `never`.
- **The table.** A language with no grammar built, or with the parser not
  loaded, is highlighted from its table as before.

## 3. Decisions

| # | Decision | Reason |
|---|---|---|
| G1 | Sources come from each grammar's own repository, as the archive of a tagged release. | PyPI's source packages are often incomplete; the repository is what the grammar's authors publish. |
| G2 | Each grammar is pinned in `rig/syntax/grammars.toml` to an address and the SHA-256 of the archive there. An archive with another checksum is refused, and nothing is unpacked or built. | What is compiled is what was looked at when it was pinned, whatever is at the address later. A tag can be moved; a checksum cannot. |
| G3 | Nothing is fetched or built unless the user asks for a grammar by name, and says yes to being shown where it comes from. Never at startup, never on opening a file. | It is the network, a compiler, and somebody else's C loaded into the editor's process. |
| G4 | Only `.c` and `.h` files under the archive's one top-level directory are unpacked, as regular files, and never outside the scratch directory whatever a name in the archive says. | An archive is data from elsewhere. No script in it is run; nothing in it is linked. |
| G5 | The compiler is `$CC`, or `cc`; it is run with a fixed command line and no shell. `parser.c` and `scanner.c` are compiled, with `-shared -fPIC -O2 -std=c11`. | The least that builds every grammar pinned. A scanner in C++ is not supported: none pinned has one. |
| G6 | A library is kept under the data directory at `grammars/<name>/<version>/`, beside a record of the archive's checksum and the library's own. A library whose record does not match what is pinned now, or which is not the file that was built, is not loaded. | A new pin means a new build, and a library changed on disk is not trusted. |
| G7 | A grammar built here is preferred to its Python package. | The package is what was found not to work. |
| G8 | Windows is not supported yet. | There is no `cc` to count on. |

## 4. Trust

Building a grammar runs a C compiler on code from the grammar's repository
and loads the result into the editor. That code can do anything the editor
can. What stands between the user and a bad grammar is: the user asked for
it by name (G3); it is the release that was pinned, to the byte (G2); and
the pin is a line in this repository, changed only by a commit that can be
reviewed. Nothing checks what the C does.

## 5. Using it

- In the editor: `grammars.install` (asks for a name, then shows the
  address and asks again), `grammars.remove`, `grammars.list`.
- From a shell: `rig grammars list`, `rig grammars install NAME...`,
  `rig grammars install --all` for every grammar that is pinned,
  `rig grammars remove NAME...`. Asking by name at a shell is the asking;
  it does not ask again.
- `RIG_GRAMMARS_DIR` names another place to keep them than `grammars`
  in the data directory.

A grammar is used only where the parser is loaded (section 2), a mode names
it (`grammar = "json"`), and there is a `highlights.scm` for it. A buffer
whose mode names a grammar that is not built says so once, with the command
that builds it, and is highlighted from its table.

## 6. What is pinned, and what uses it

`rig/syntax/grammars.toml`, each at its latest tagged release on
2026-11-28, with the checksum of the archive fetched that day. All are
ABI 14 or 15, which the binding (15, back to 13) takes.

| Grammar | Version | Mode | Highlights |
|---|---|---|---|
| `json` | 0.24.8 | `json` | yes |
| `toml` | 0.7.0 | `toml` | yes |
| `yaml` | 0.7.2 | `yaml` | yes |
| `css` | 0.25.0 | `css` (not `scss` or `less`: it does not read SCSS, Sass or Less) | yes |
| `html` | 0.23.2 | `html` | yes; a script is JavaScript and a style sheet CSS, where those load |
| `rust` | 0.24.2 | `rust` | yes |
| `typescript` | 0.23.2 | `typescript` | yes |
| `tsx` | 0.23.2 | `tsx`, a mode new with this for `*.tsx` | yes |
| `python` | 0.25.0 | `python` | yes (the query that was there) |
| `markdown`, `markdown_inline` | 0.5.4 | `markdown` | yes: both are needed, one for blocks and one for what is in a paragraph |

JavaScript, Bash, Go and C are not pinned: their Python packages load.

Added by ALG-7, each at its latest tagged release on 2026-11-29. Every one
has a generated `parser.c` in its tagged source and, where it has a scanner,
one in C, so each builds as it is.

| Grammar | Version | Mode | Highlights |
|---|---|---|---|
| `cpp` | 0.23.4 | `cpp` | yes |
| `java` | 0.23.5 | `java` | yes |
| `c_sharp` | 0.24.0 | `csharp` | yes |
| `ruby` | 0.23.1 | `ruby` | yes |
| `php` | 0.25.2 | `php` | yes; the variant that reads the HTML around `<?php` |
| `lua` | 0.5.0 | `lua` | yes |
| `make` | 1.1.1 | `makefile` | yes |
| `dockerfile` | 0.2.0 | `dockerfile` | yes |
| `xml` | 0.7.0 | `xml` | yes; the grammar for documents, not the one for DTDs |
| `scss` | 1.0.0 | `scss` | yes; `*.scss` only: Sass's indented syntax and Less are the mode `less`, which has no grammar |
| `diff` | 0.2.0 | `diff` | yes |
| `kotlin` | 0.3.8 | `kotlin` | yes; from `fwcd/tree-sitter-kotlin` |
| `scala` | 0.26.14 | `scala` | yes |
| `zig` | 1.1.2 | `zig` | yes |
| `haskell` | 0.24.1 | `haskell` | yes |
| `ocaml` | 0.26.0 | `ocaml` | yes; the grammar for `.ml` files, of the three in its archive |
| `julia` | 0.25.0 | `julia` | yes |
| `elixir` | 0.3.5 | `elixir` | yes |
| `erlang` | 0.22.0 | `erlang` | yes |
| `clojure` | 0.0.13 | `clojure` | yes |
| `cmake` | 0.7.6 | `cmake` | yes |
| `graphql` | 0.3.0 | `graphql` | yes; from `joowani/tree-sitter-graphql` |
| `fish` | 3.7.0 | `fish` | yes |

Three things about these are worth knowing.

- **SQL was not pinned by ALG-7.** `DerekStride/tree-sitter-sql` has no
  generated `parser.c` in its tagged source. ALG-8 pinned it from the
  archive its project publishes with each release.
- **SCSS has a mode to itself now.** The mode `scss` had `*.sass` and
  `*.less` too, and the SCSS grammar reads neither. Those two are the new
  mode `less`, which is highlighted from SCSS's table as all three were.
- **The SCSS grammar does not read `!default`.** A declaration that ends
  with it is an error in the tree, and is highlighted from what the parser
  recovered.

Added by ALG-8, which looked into thirteen grammars that were expected to
need more than the builder does. Twelve build with the builder as it is,
once the right archive is named; none needed a change to it.

| Grammar | Version | Mode | Highlights |
|---|---|---|---|
| `swift` | 0.7.4 | `swift` | yes; from the tag `0.7.4-with-generated-files`, which has the parser that the plain tag leaves out |
| `perl` | 2.1.2 | `perl` | yes; from the archive published with the release, which has the parser |
| `sql` | 0.3.13 | `sql` | yes; from the archive published with the release |
| `latex` | 0.3.0 | `latex` | yes; an old release, the last with a parser in its tag (0.6.0 is the latest) |
| `elisp` | 1.6.1 | `emacs-lisp` | yes; the last release with a parser in its tag (1.7.2 is the latest) |
| `objc` | 3.0.2 | `objc` | yes |
| `r` | 1.3.0 | `r` | yes |
| `powershell` | 0.26.6 | `powershell` | yes |
| `rst` | 0.2.0 | `rst` | yes |
| `commonlisp` | 0.4.1 | `common-lisp` | yes |
| `scheme` | 0.25.0 | `scheme` | yes |
| `asm` | 0.24.0 | `asm` | yes |

What was found, for each that is not simply at its latest tag:

- **Swift, Perl and SQL generate their parser when a release is made.** It
  is not in the tag's own archive. Swift has a second tag for each release
  that holds it; Perl and SQL attach an archive to the release. A pin is an
  address and a checksum, so either is pinned as any other is.
- **Emacs Lisp and LaTeX stopped keeping the parser in their repository**
  and publish it nowhere. Each is pinned at the last tag that has it:
  Emacs Lisp 1.6.1 where 1.7.2 is the latest, LaTeX 0.3.0 where 0.6.0 is.
  Moving either on needs the builder to generate a parser from
  `grammar.js`, which needs Node and the tree-sitter command: not done.
- **BibTeX has a mode to itself now.** The mode `latex` had `*.bib` and
  `*.bst` too, and LaTeX's grammar reads neither. They are the new mode
  `bibtex`, which is highlighted from LaTeX's table as they were.
- **Org stays on its table.** Its grammar (`milisims/tree-sitter-org`) has
  been archived by its author, and its scanner is in C++, which the
  builder does not compile. Decided by the user, 2026-11-29.

Limits found in the grammars themselves:

- **Assembly: a file whose first line is a comment** has an error at that
  line in its tree. The rest of the file is read, and highlighted.
- **Emacs Lisp 1.6.1 does not read `#x1F`**: it takes `#x1` for the number.
- **Kotlin, PowerShell: a declaration and its closing brace on one line**
  can be an error in the tree (`{ val c = 1 }`, `function f { param($x)
  return $x }`).
- **Assembly calls every bare word of an operand a register**, a label's
  name among them, so those have the face of one.

## 7. Verification

- `tests/test_grammars.py` (7 tests), with an archive the test makes holding
  a few lines of its own C: the manifest's shape; a wrong checksum refused
  with nothing written; what is and is not unpacked (a script, a binary, a
  name that climbs out, an absolute name, another top-level directory, a
  symbolic link); building, the record, and the address the library gives;
  a library not loaded when its pin or its bytes have changed; what cannot
  be built saying why; a failed compile leaving nothing behind.
- By hand, 2026-11-28, macOS arm64, Apple clang: all eleven built by
  `install_pin` from their archives, loaded under `PYTHON_GIL=0` with the
  lock staying off, and a sample of each parsed without error. `rig
  grammars install json toml` fetched, checked and built both over the
  network.
- `tests/test_tree_languages.py`: a test for each language above, through
  the editor's own highlighter against the grammar built, and four for one
  language inside another (section 9). The 23 tests for the languages of
  ALG-7 and the 12 for those of ALG-8 each hold one sample and everything the editor makes of it: the
  faces of every line, and which characters of a line or two are in a
  string or a comment. They are skipped where the grammar is not built.
- **Folds and symbols (ALG-38).** The same file has a test for each grammar
  that has a `folds.scm`: a sample, and every range that can be folded and
  every symbol that the grammar's two queries give for it (`doc/ENGINE.md`
  5.9). By hand, 2026-12-01, macOS arm64, Apple clang: all 46 pinned
  grammars built into a directory named by `RIG_GRAMMARS_DIR`, and each
  sample's parse tree and result read before its test was written.
- **CI builds every pinned grammar** in a job of its own, on Linux with
  gcc, and runs these tests there with `RIG_REQUIRE_GRAMMARS` set, which
  makes a pinned grammar that does not load a failure and not a test passed
  over. A grammar that stops compiling, an archive whose checksum has
  changed, or a query that no longer fits its grammar fails that job.
- By hand, 2026-11-29, macOS arm64, Apple clang: all 46 pinned grammars
  built with `rig grammars install`, and each of the 35 added by ALG-7
  and ALG-8 loaded and its sample looked at line by line before its test
  was written. Every sample parses without an error.

## 8. Not done

- **Windows is refused**, and compilers other than clang and gcc have not
  been tried.
- **The commands in the editor** are defined and not exercised by a test;
  the shell command was run by hand.
- **The remaining languages** have no grammar pinned: Org (see section 6),
  and those with no good grammar or nothing to gain over the table (csh,
  Windows batch, dotenv, INI, CSV, gitignore, Sass and Less).
- **Generating a parser from `grammar.js`**, which is what would move
  Emacs Lisp and LaTeX to their latest releases.
- **A bare `$name` in a Kotlin string** is coloured as a name, and
  `kind_at` still calls it part of the string. What is in `${...}` is code.
- **The Kotlin grammar wants a declaration to end its line.** `{ val c = 1 }`
  on one line is an error in the tree. Around an error the editor does not
  trust the tree for what is a string or a comment, and asks the table.

## 9. One language inside another

Markdown is three languages: its blocks, what is in a paragraph, and
whatever each fence holds. HTML has scripts and style sheets in it.

- A grammar's `injections.scm` says where: it captures the text as
  `@injection.content`, and names the language with `(#set!
  injection.language "name")` or by capturing the text that names it as
  `@injection.language` (the word after a fence's marks). The names are
  those other editors use.
- That word is a grammar's name, a mode's name, or the ending of a file's
  name: `python`, `py`, `js`, `sh`. A fence that names nothing known, or a
  grammar that is not built, is shown as it was.
- `(#set! injection.embedded "yes")`, which is this editor's own, says the
  text is code set apart: it is put back in the default face, and has its
  own faces over that. A fence has it; a paragraph does not, so a heading
  keeps its face around what is marked in it.
- The text is parsed where it is in the buffer, by the inner grammar, with
  what is in it and not of it left out (the `> ` of a quotation before each
  line of a fence). Only what is asked for is parsed, which is what is on
  screen, and it is kept until the buffer's own tree is parsed again.
- An edit inside such a stretch has all of it drawn again, since a comment
  opened on one line changes the lines after it.
- Three levels deep and no further; a stretch over 512 KiB is left plain.

Measured (2026-11-28, a 3,000-line Markdown file of headings, paragraphs,
lists and Python fences, GIL off): a screen of 50 lines is highlighted in
7 ms the first time and 1 ms after; a keystroke and the screen again, 2 ms
at the median.

Limits:

- The inner text is parsed whole after each edit that reaches the buffer's
  tree, not incrementally. That is what the size limit is for.
- What a command is told is at a position (code, string or comment) is
  asked of the buffer's own tree only: inside a fence it is "code".
- The `> ` before a line of a fence in a quotation is in the default face,
  or the face of whatever spans it.
- A bare address in a paragraph, which Markdown's table colours, is not a
  link to the grammar and has no face.
- HTML's script is always read as JavaScript, whatever its `type` says.

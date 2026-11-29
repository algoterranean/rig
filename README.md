# Rig

A Python-native editor. The engine is a live Python process that owns all
editor state; frontends connect to it over JSON-RPC and draw what it sends.
It shares no code with Emacs.

Status: early. See `doc/IMPLEMENTATION.md` for what exists and what is next,
and the other files in `doc/` for the design.

Syntax highlighting covers Python and some sixty other kinds of file: the
languages of the web, systems languages, the JVM's and .NET's, scripting and
functional languages, shells, data and configuration formats, Markdown and
other markup, build files, SQL, and git's own files. The list is in
`doc/ENGINE.md`, section 5.9.

## Development

Requires free-threaded CPython 3.15 or newer.

```
python3.15t -m venv .venv
.venv/bin/python -m pip install -e '.[dev]'
.venv/bin/python -m pytest -n auto
```

`-n auto` runs the tests on every core, which takes the whole suite from
about two minutes to about a quarter of a minute. Leave it out to run them
one at a time, which a debugger and `-s` need.

Run the engine and the terminal frontend:

```
.venv/bin/python -m rig --tui FILE
```

Run the engine and the Electron frontend:

```
cd frontend
npm ci
npm start -- FILE
```

`FILE` is optional in both. The Electron frontend runs the engine with
`.venv/bin/python`, or with the interpreter named by `RIG_PYTHON`.

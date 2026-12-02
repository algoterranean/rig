# Notebooks for the tests

- `jupyter.ipynb` was written by Jupyter: `nbformat` 5.11 built it, and
  `nbclient` ran it against `ipykernel` 7.4, so its outputs are a kernel's.
  It has a stream, a result, an error with a coloured traceback, a PNG, an
  SVG, and a table that has an HTML form.
- `vscode.ipynb` is in the form that VS Code's serializer writes, and was
  written by hand: VS Code did not save it.  It has no cell ids (format 4.2),
  a cell with no source, and numbers as JavaScript prints them (`1e-7`).

Both must stay byte for byte as they are: the tests compare what is written
back with these files.

## The messages of a kernel

- `kernel_messages.json` is what `rig/notebook/helper.py` wrote while it
  drove a real kernel (`ipykernel` 7.4 through `jupyter_client` 8.10): the
  start, a run with a stream and a result, a stream on both outputs, an
  error, an interrupt, a request for input, a display that is cleared, a
  restart, and a kernel that ends itself.  It is cut where the helper waited
  for the engine, and the number of the kernel's process is taken out.  Its
  `asks` are the helper's answers to two requests for completions and one
  for help, each with the code and the place that were asked about.
- `fake_helper.py` answers the engine with those messages, so the tests of a
  run need no kernel.

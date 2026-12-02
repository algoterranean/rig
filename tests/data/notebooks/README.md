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

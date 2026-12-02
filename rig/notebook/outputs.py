"""The outputs of a run, built from the messages of a kernel in the form
that the file keeps (doc/NOTEBOOKS.md section 8).  Nothing here knows what
a kernel or a buffer is."""

from __future__ import annotations

from typing import Any, cast

from rig.notebook import format as format_module

# What a stream begins with when its oldest text was dropped.
DROPPED = "[… the oldest output was dropped: notebook_output_limit]\n"


def _ordered(value: Any) -> Any:
    """VALUE with the keys of every object in order, as Jupyter writes them."""
    if isinstance(value, dict):
        found = cast("dict[str, Any]", value)
        return {key: _ordered(found[key]) for key in sorted(found)}
    if isinstance(value, list):
        return [_ordered(item) for item in cast("list[Any]", value)]
    return value


# The data that Jupyter writes as a list of lines, with every `text/` type.
_SPLIT = frozenset(("application/javascript", "image/svg+xml"))


def _lines(text: str) -> list[str]:
    # As Jupyter splits it, so that a file run here is the file run there.
    return text.splitlines(True)


def _data(content: dict[str, Any]) -> dict[str, Any]:
    found = format_module.obj(content.get("data")) or {}
    return {mime: _ordered(found[mime]) for mime in sorted(found)}


def _metadata(content: dict[str, Any]) -> dict[str, Any]:
    return cast("dict[str, Any]", _ordered(format_module.obj(content.get("metadata")) or {}))


def display(content: dict[str, Any]) -> dict[str, Any]:
    """The output for a `display_data` message."""
    return {"data": _data(content), "metadata": _metadata(content), "output_type": "display_data"}


def update(output: dict[str, Any], content: dict[str, Any]) -> None:
    """Give OUTPUT, a display that was made before, the data of an
    `update_display_data` message."""
    output["data"] = _data(content)
    output["metadata"] = _metadata(content)


def display_id(content: dict[str, Any]) -> str:
    """The name that a display was given for later updates, or ""."""
    found = (format_module.obj(content.get("transient")) or {}).get("display_id")
    return found if isinstance(found, str) else ""


class Collector:
    """What one run has produced so far.

    `outputs` is a list that is added to in place, so a cell can be given
    it once and drawn from it as it grows.  While the run goes on, the text
    of a stream is one string.  `finish` puts every text in the form that
    Jupyter writes: a list of lines."""

    def __init__(self, limit: int = 0) -> None:
        self.outputs: list[dict[str, Any]] = []
        self.limit = limit  # characters kept of one stream; 0 for all of them
        self.count = 0  # the messages taken, to say whether there was any
        self._clear = False  # a `clear_output` that waits for the next output

    def add(self, kind: str, content: dict[str, Any]) -> dict[str, Any] | None:
        """Take one message of the kernel.  Returns the output that it made,
        if it made one."""
        self.count += 1
        if kind == "clear_output":
            if content.get("wait"):
                self._clear = True
            else:
                del self.outputs[:]
            return None
        if self._clear:
            self._clear = False
            del self.outputs[:]
        if kind == "stream":
            return self._stream(str(content.get("name") or "stdout"), str(content.get("text", "")))
        if kind == "execute_result":
            made: dict[str, Any] = {
                "data": _data(content),
                "execution_count": content.get("execution_count"),
                "metadata": _metadata(content),
                "output_type": "execute_result",
            }
        elif kind == "display_data":
            made = display(content)
        elif kind == "error":
            traceback = format_module.array(content.get("traceback")) or []
            made = {
                "ename": str(content.get("ename", "")),
                "evalue": str(content.get("evalue", "")),
                "output_type": "error",
                "traceback": [str(line) for line in traceback],
            }
        else:
            return None
        self.outputs.append(made)
        return made

    def clear(self) -> None:
        """Forget what the run produced so far: the user removed it."""
        del self.outputs[:]
        self._clear = False

    def _stream(self, name: str, text: str) -> dict[str, Any]:
        last = self.outputs[-1] if self.outputs else None
        if last is None or last.get("output_type") != "stream" or last.get("name") != name:
            last = {"name": name, "output_type": "stream", "text": ""}
            self.outputs.append(last)
        whole = cast("str", last["text"]) + text
        limit = self.limit
        # The cut is made a quarter over the limit, so that a program that
        # prints without end does not have its output copied at every line.
        if limit and len(whole) > limit + limit // 4:
            kept = whole[len(whole) - limit :]
            line = kept.find("\n")
            if 0 <= line < len(kept) - 1:
                kept = kept[line + 1 :]  # from the start of a line
            whole = DROPPED + kept
        last["text"] = whole
        return last

    def finish(self) -> None:
        """The run has ended: put the texts in the form that the file keeps."""
        for output in self.outputs:
            if output.get("output_type") == "stream":
                if isinstance(output.get("text"), str):
                    output["text"] = _lines(output["text"])
            else:
                in_file(output)


def in_file(output: dict[str, Any]) -> None:
    """Put the texts of the data of OUTPUT in the form that the file keeps."""
    data = format_module.obj(output.get("data"))
    if data is None:
        return
    for mime, value in data.items():
        if isinstance(value, str) and (mime.startswith("text/") or mime in _SPLIT):
            data[mime] = _lines(value)

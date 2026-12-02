"""The body of a snippet (doc/TYPING.md 3.2, 3.3): its parser, and the text
and the places of the stops that a parsed body gives.

The syntax is the one of VS Code and of the Language Server Protocol, so a
body that a language server sends is read by the same code.  Nothing here
touches a buffer.
"""

from __future__ import annotations

import re
from collections.abc import Iterator, Mapping
from dataclasses import dataclass

from rig.stability import provisional

# The variables that have a meaning (TYPING 3.2).  Any other name becomes a stop.
VARIABLES = frozenset(
    {
        "TM_SELECTED_TEXT", "TM_CURRENT_LINE", "TM_CURRENT_WORD", "TM_LINE_INDEX",
        "TM_LINE_NUMBER", "TM_FILENAME", "TM_FILENAME_BASE", "TM_DIRECTORY", "TM_FILEPATH",
        "CLIPBOARD", "CURRENT_YEAR", "CURRENT_YEAR_SHORT", "CURRENT_MONTH", "CURRENT_DATE",
        "CURRENT_HOUR", "CURRENT_MINUTE", "CURRENT_SECOND", "LINE_COMMENT",
        "BLOCK_COMMENT_START", "BLOCK_COMMENT_END",
    }
)  # fmt: skip


@dataclass(frozen=True)
class Group:
    """A part of a transform's format that stands for a group of the match."""

    index: int
    # "" (the group's text), "upcase", "downcase", "capitalize", "+" (text if
    # the group matched), "-" (text if it did not), or "?" (one of two texts).
    how: str = ""
    then: str = ""
    otherwise: str = ""


@dataclass(frozen=True)
class Transform:
    pattern: str
    format: tuple[str | Group, ...]
    flags: str = ""

    def compiled(self) -> re.Pattern[str]:
        """The pattern, for Python's `re`.  Raises `re.error` if it is not one."""
        flags = 0
        for letter, flag in (("i", re.IGNORECASE), ("m", re.MULTILINE), ("s", re.DOTALL)):
            if letter in self.flags:
                flags |= flag
        return re.compile(self.pattern, flags)

    def apply(self, value: str) -> str:
        """VALUE with what the pattern matches replaced as the format says.
        VALUE as it is, if the pattern is not one that `re` accepts."""
        try:
            pattern = self.compiled()
        except re.error:
            return value

        def replacement(match: re.Match[str]) -> str:
            out: list[str] = []
            for part in self.format:
                if isinstance(part, str):
                    out.append(part)
                    continue
                try:
                    found = match.group(part.index)
                except IndexError:
                    found = None
                text = found or ""
                if part.how == "upcase":
                    out.append(text.upper())
                elif part.how == "downcase":
                    out.append(text.lower())
                elif part.how == "capitalize":
                    out.append(text[:1].upper() + text[1:])
                elif part.how == "+":
                    out.append(part.then if text else "")
                elif part.how == "-":
                    out.append(text or part.otherwise)
                elif part.how == "?":
                    out.append(part.then if text else part.otherwise)
                else:
                    out.append(text)
            return "".join(out)

        return pattern.sub(replacement, value, count=0 if "g" in self.flags else 1)


@dataclass(frozen=True)
class Text:
    value: str


@dataclass(frozen=True)
class Stop:
    number: int
    children: tuple[Node, ...] = ()  # the default text
    choices: tuple[str, ...] = ()
    transform: Transform | None = None  # read, and not applied (TYPING 3.2)


@dataclass(frozen=True)
class Variable:
    name: str
    children: tuple[Node, ...] = ()  # what it gives when it has no value
    transform: Transform | None = None


Node = Text | Stop | Variable

# How deep stops may be inside one another.  No body that is written by hand
# comes near it, and one from a file is read without asking: a body nested
# deeper than Python's own limit would otherwise end the reading with an error.
MAX_DEPTH = 32

_NAME = re.compile(r"[A-Za-z_][A-Za-z_0-9]*")
_INT = re.compile(r"[0-9]+")


class _Parser:
    def __init__(self, source: str) -> None:
        self.s = source
        self.pos: int = 0
        self.depth = 0
        self.too_deep = False  # something was nested past MAX_DEPTH, and is text

    def _peek(self, text: str) -> bool:
        return self.s.startswith(text, self.pos)

    def nodes(self, closer: str | None = None) -> tuple[Node, ...]:
        """Nodes up to CLOSER, which is left unread, or to the end."""
        s = self.s
        out: list[Node] = []
        text: list[str] = []

        def flush() -> None:
            if text:
                out.append(Text("".join(text)))
                text.clear()

        while self.pos < len(s):
            ch = s[self.pos]
            if closer is not None and ch == closer:
                break
            if ch == "\\" and self.pos + 1 < len(s) and s[self.pos + 1] in "$}\\":
                text.append(s[self.pos + 1])
                self.pos += 2
                continue
            if ch == "$":
                start = self.pos
                node = self._dollar()
                if node is not None:
                    flush()
                    out.append(node)
                    continue
                self.pos = start  # not one of ours: a dollar sign
            text.append(ch)
            self.pos += 1
        flush()
        return tuple(out)

    def _dollar(self) -> Node | None:
        s = self.s
        self.pos += 1  # the "$"
        number = _INT.match(s, self.pos)
        if number is not None:
            self.pos = number.end()
            return Stop(int(number.group()))
        name = _NAME.match(s, self.pos)
        if name is not None:
            self.pos = name.end()
            return Variable(name.group())
        if not self._peek("{"):
            return None
        self.pos += 1
        number = _INT.match(s, self.pos)
        name = _NAME.match(s, self.pos) if number is None else None
        found = number or name
        if found is None:
            return None
        self.pos = found.end()
        children: tuple[Node, ...] = ()
        choices: tuple[str, ...] = ()
        transform: Transform | None = None
        if self._peek(":"):
            if self.depth >= MAX_DEPTH:
                self.too_deep = True
                return None
            self.pos += 1
            self.depth += 1
            children = self.nodes("}")
            self.depth -= 1
        elif self._peek("|") and number is not None:
            self.pos += 1
            read = self._choices()
            if read is None:
                return None
            choices = read
        elif self._peek("/"):
            self.pos += 1
            transform = self._transform()
            if transform is None:
                return None
        if not self._peek("}"):
            return None
        self.pos += 1
        if number is not None:
            return Stop(int(number.group()), children, choices, transform)
        return Variable(found.group(), children, transform)

    def _choices(self) -> tuple[str, ...] | None:
        """`one,two|` after the opening bar.  The closing brace is left unread."""
        s = self.s
        out: list[str] = []
        text: list[str] = []
        while self.pos < len(s):
            ch = s[self.pos]
            if ch == "\\" and self.pos + 1 < len(s) and s[self.pos + 1] in ",|\\$}":
                text.append(s[self.pos + 1])
                self.pos += 2
            elif ch == ",":
                out.append("".join(text))
                text.clear()
                self.pos += 1
            elif ch == "|":
                out.append("".join(text))
                self.pos += 1
                return tuple(out)
            else:
                text.append(ch)
                self.pos += 1
        return None

    def _until_slash(self, *, keep_escapes: bool) -> str | None:
        """Text up to the next slash that has no backslash before it, which is read."""
        s = self.s
        text: list[str] = []
        while self.pos < len(s):
            ch = s[self.pos]
            if ch == "\\" and self.pos + 1 < len(s):
                following = s[self.pos + 1]
                text.append(following if following == "/" or not keep_escapes else ch + following)
                self.pos += 2
            elif ch == "/":
                self.pos += 1
                return "".join(text)
            else:
                text.append(ch)
                self.pos += 1
        return None

    def _transform(self) -> Transform | None:
        """`regex/format/flags` after the first slash.  The brace is left unread."""
        pattern = self._until_slash(keep_escapes=True)
        if pattern is None:
            return None
        parts = self._format()
        if parts is None:
            return None
        s = self.s
        start = self.pos
        while self.pos < len(s) and s[self.pos] != "}":
            self.pos += 1
        return Transform(pattern, parts, s[start : self.pos])

    def _format(self) -> tuple[str | Group, ...] | None:
        s = self.s
        out: list[str | Group] = []
        text: list[str] = []

        def flush() -> None:
            if text:
                out.append("".join(text))
                text.clear()

        while self.pos < len(s):
            ch = s[self.pos]
            if ch == "/":
                self.pos += 1
                flush()
                return tuple(out)
            if ch == "\\" and self.pos + 1 < len(s):
                following = s[self.pos + 1]
                text.append({"n": "\n", "t": "\t"}.get(following, following))
                self.pos += 2
                continue
            if ch == "$":
                start = self.pos
                group = self._group()
                if group is not None:
                    flush()
                    out.append(group)
                    continue
                self.pos = start
            text.append(ch)
            self.pos += 1
        return None

    def _group(self) -> Group | None:
        s = self.s
        self.pos += 1
        number = _INT.match(s, self.pos)
        if number is not None:
            self.pos = number.end()
            return Group(int(number.group()))
        if not self._peek("{"):
            return None
        number = _INT.match(s, self.pos + 1)
        if number is None:
            return None
        index = int(number.group())
        self.pos = number.end()
        if self._peek("}"):
            self.pos += 1
            return Group(index)
        if not self._peek(":"):
            return None
        self.pos += 1
        for name in ("upcase", "downcase", "capitalize"):
            if self._peek(f"/{name}}}"):
                self.pos += len(name) + 2
                return Group(index, name)
        how = s[self.pos] if self.pos < len(s) and s[self.pos] in "+-?" else "-"
        if s[self.pos : self.pos + 1] in ("+", "-", "?"):
            self.pos += 1
        first = self._until(":}" if how == "?" else "}")
        if first is None:
            return None
        if how == "+":
            return Group(index, "+", then=first)
        if how == "-":
            return Group(index, "-", otherwise=first)
        if not self._peek(":"):
            return None
        self.pos += 1
        second = self._until("}")
        return Group(index, "?", then=first, otherwise=second) if second is not None else None

    def _until(self, stops: str) -> str | None:
        """Text up to one of STOPS.  A closing brace is read; a colon is not."""
        s = self.s
        text: list[str] = []
        while self.pos < len(s):
            ch = s[self.pos]
            if ch == "\\" and self.pos + 1 < len(s):
                text.append(s[self.pos + 1])
                self.pos += 2
            elif ch in stops:
                if ch == "}":
                    self.pos += 1
                return "".join(text)
            else:
                text.append(ch)
                self.pos += 1
        return None


@provisional("0.1")
def parse(body: str) -> tuple[Node, ...]:
    """BODY as a tree.  Anything that is not a stop or a variable is text:
    no body is refused."""
    return read(body)[0]


def read(body: str) -> tuple[tuple[Node, ...], bool]:
    """BODY as a tree, and whether part of it was nested more deeply than
    `MAX_DEPTH` and so is text."""
    parser = _Parser(body)
    nodes = parser.nodes()
    return nodes, parser.too_deep


def walk(nodes: tuple[Node, ...]) -> Iterator[Node]:
    for node in nodes:
        yield node
        if not isinstance(node, Text):
            yield from walk(node.children)


def problems(nodes: tuple[Node, ...]) -> list[str]:
    """What is wrong with a body that could be read: the patterns of its
    transforms that Python's `re` does not accept."""
    found: list[str] = []
    for node in walk(nodes):
        transform = None if isinstance(node, Text) else node.transform
        if transform is not None:
            try:
                transform.compiled()
            except re.error as exc:
                found.append(f"the pattern /{transform.pattern}/ is not accepted ({exc})")
    return found


@provisional("0.1")
@dataclass(frozen=True)
class Place:
    """One copy of a stop in the text that `render` gives."""

    number: int
    start: int
    end: int
    # The index, in the list of places, of the copy whose default text this
    # one is inside.
    parent: int | None = None
    choices: tuple[str, ...] = ()


@provisional("0.1")
@dataclass(frozen=True)
class Rendered:
    text: str
    # Every copy of every stop, in the order in which they are in the text.
    # There is always a copy of stop 0, which is where the cursor is left.
    places: tuple[Place, ...]

    def numbers(self) -> list[int]:
        """The stops in the order in which they are visited: 1, 2, ..., then 0."""
        found = sorted({place.number for place in self.places if place.number != 0})
        return [*found, 0]


class _Renderer:
    def __init__(
        self, nodes: tuple[Node, ...], indent: str, unit: str, variables: Mapping[str, str]
    ) -> None:
        self.indent = indent
        self.unit = unit
        self.variables = variables
        self.out: list[str] = []
        self.length = 0
        self.at_line_start = True
        self.places: list[Place] = []
        # The stops whose default text is being put in.  A stop that is met
        # inside its own default text (`${1:$1}`) has no text there.
        self.inside: set[int] = set()
        # The copy of each stop that has default text gives it to the others.
        self.defaults: dict[int, Stop] = {}
        highest = 0
        for node in walk(nodes):
            if isinstance(node, Stop):
                highest = max(highest, node.number)
                if (node.children or node.choices) and node.number not in self.defaults:
                    self.defaults[node.number] = node
        # A variable that is not known becomes a stop, numbered after the rest.
        self.unknown: dict[str, int] = {}
        for node in walk(nodes):
            if (
                isinstance(node, Variable)
                and node.name not in VARIABLES
                and node.name not in self.unknown
            ):
                highest += 1
                self.unknown[node.name] = highest

    def emit(self, text: str, *, literal: bool) -> None:
        """Add TEXT.  The text of the body itself (LITERAL) is indented; the
        value of a variable is put in as it is."""
        if not text:
            return
        if not literal:
            self.out.append(text)
            self.length += len(text)
            self.at_line_start = False
            return
        for index, line in enumerate(text.split("\n")):
            if index > 0:
                self._add("\n" + self.indent)
                self.at_line_start = True
            if self.at_line_start:
                rest = line.lstrip("\t")
                self._add(self.unit * (len(line) - len(rest)))
                line = rest
            if line:
                self._add(line)
                self.at_line_start = False

    def _add(self, text: str) -> None:
        self.out.append(text)
        self.length += len(text)

    def render(self, nodes: tuple[Node, ...], parent: int | None, places: bool) -> None:
        """Add NODES.  With PLACES false their stops are text and no more: the
        default text of a linked stop is given to each copy, and the stops
        inside it belong to the first."""
        for node in nodes:
            if isinstance(node, Text):
                self.emit(node.value, literal=True)
            elif isinstance(node, Stop):
                self._stop(node, parent, places)
            else:
                self._variable(node, parent, places)

    def _stop(self, node: Stop, parent: int | None, places: bool) -> None:
        start = self.length
        index: int | None = None
        if places:
            index = len(self.places)
            self.places.append(Place(node.number, start, start, parent, node.choices))
        source = self.defaults.get(node.number, node)
        if node.number in self.inside:
            pass
        elif source.choices:
            self.emit(source.choices[0], literal=True)
        else:
            # The copy that has the default text also has the stops inside it.
            self.inside.add(node.number)
            self.render(source.children, index, places and source is node)
            self.inside.discard(node.number)
        if index is not None:
            place = self.places[index]
            self.places[index] = Place(place.number, start, self.length, parent, place.choices)

    def _variable(self, node: Variable, parent: int | None, places: bool) -> None:
        if node.name in self.unknown:
            name = Text(node.name)
            self._stop(Stop(self.unknown[node.name], node.children or (name,)), parent, places)
            return
        value = self.variables.get(node.name, "")
        if node.transform is not None:
            value = node.transform.apply(value)
        if value:
            self.emit(value, literal=False)
        else:
            self.render(node.children, parent, places)


@provisional("0.1")
def render(
    nodes: tuple[Node, ...],
    indent: str = "",
    unit: str = "\t",
    variables: Mapping[str, str] | None = None,
) -> Rendered:
    """The text that a parsed body gives, and where its stops are in it.

    INDENT is put at the start of every line but the first.  UNIT is what
    one tab at the start of a line of the body becomes.  VARIABLES gives the
    values of the variables that have one.
    """
    renderer = _Renderer(nodes, indent, unit, variables or {})
    renderer.render(nodes, None, True)
    places = renderer.places
    if not any(place.number == 0 for place in places):
        places.append(Place(0, renderer.length, renderer.length))
    order = sorted(range(len(places)), key=lambda i: (places[i].start, i))
    moved = {old: new for new, old in enumerate(order)}
    ordered = tuple(
        Place(
            places[i].number,
            places[i].start,
            places[i].end,
            moved[parent] if (parent := places[i].parent) is not None else None,
            places[i].choices,
        )
        for i in order
    )
    return Rendered("".join(renderer.out), ordered)


@provisional("0.1")
def plain(nodes: tuple[Node, ...], variables: Mapping[str, str] | None = None) -> str:
    """The text of a body with its stops filled in with their defaults."""
    return render(nodes, "", "\t", variables).text

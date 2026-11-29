"""Modes for what the web is written in: JavaScript, TypeScript, HTML, CSS."""

from __future__ import annotations

from dataclasses import replace

from rig.modes import MarkupMode, ProgMode
from rig.modes.lang import C_LIKE, words

_JS_KEYWORDS = words(
    "async await break case catch class const continue debugger default delete do else export",
    "extends finally for from function get if import in instanceof let new of return set static",
    "switch throw try typeof var void while with yield",
)
_JS_CONSTANTS = words("true false null undefined NaN Infinity this super arguments globalThis")


class JavaScriptMode(ProgMode):
    """Major mode for JavaScript, and JSX."""

    name = "javascript"
    label = "JavaScript"
    patterns = ["*.js", "*.mjs", "*.cjs", "*.jsx"]
    interpreters = ["node", "nodejs", "deno", "bun"]
    defaults = {"tab_width": 2}
    grammar = "javascript"
    syntax = replace(C_LIKE, quotes=('"', "'", "`"), multiline_quotes=("`",), word_chars="_$")
    keywords = _JS_KEYWORDS
    constants = _JS_CONSTANTS
    definers = {"function": "function", "class": "type"}
    calls = True
    capital_types = True
    decorator = "@"


class TypeScriptMode(JavaScriptMode):
    """Major mode for TypeScript, and TSX."""

    name = "typescript"
    label = "TypeScript"
    patterns = ["*.ts", "*.mts", "*.cts"]
    interpreters = ["ts-node", "tsx"]
    grammar = "typescript"
    keywords = _JS_KEYWORDS | words(
        "abstract as asserts declare enum implements interface is keyof module namespace",
        "override private protected public readonly satisfies type unique infer",
    )
    types = words("any bigint boolean never number object string symbol unknown void")
    definers = {
        "function": "function", "class": "type", "interface": "type", "type": "type",
        "enum": "type", "namespace": "type",
    }  # fmt: skip


class TsxMode(TypeScriptMode):
    """Major mode for TypeScript with JSX, which is TypeScript to the table
    and a grammar of its own to a parser: `<T>x` is a cast in one and the
    start of an element in the other."""

    name = "tsx"
    label = "TSX"
    patterns = ["*.tsx"]
    grammar = "tsx"


class SgmlMode(MarkupMode):
    """What HTML and XML have in common: tags, attributes, entities."""

    interactive = False
    syntax = replace(
        MarkupMode.syntax,
        quotes=(),  # a quote in the text is a quote; an attribute's value is seen to by a rule
        block_comment=("<!--", "-->"),
        # Not a comment's opener inside the quotes of an attribute's value:
        # `<a title="<!--">` is a tag with an odd title.
        comment_guard=r"""<[^<>]*=\s*(?:"[^"]*|'[^']*)""",
        brackets=(("<", ">"), ("(", ")"), ("[", "]"), ("{", "}")),
        word_chars="_-",
    )
    defaults = {"wrap": True, "tab_width": 2}
    rules = (
        (r"<!\[CDATA\[.*?\]\]>", "string"),
        (r"<[!?][A-Za-z]+", "decorator"),  # <!DOCTYPE, <?xml
        (r"(=)\s*(\"[^\"]*\"|'[^']*')", {2: "string"}),  # an attribute's value
        (r"</?([A-Za-z_][\w:.-]*)", {1: "keyword"}),  # a tag's name
        (r"\s([A-Za-z_:@#][\w:.-]*)(?==)", {1: "type"}),  # an attribute's name
        (r"&#?\w+;", "constant"),  # an entity
    )


class HtmlMode(SgmlMode):
    """Major mode for HTML, and for templates that are mostly HTML."""

    name = "html"
    grammar = "html"
    label = "HTML"
    interactive = True
    patterns = ["*.html", "*.htm", "*.xhtml", "*.vue", "*.svelte"]


class XmlMode(SgmlMode):
    """Major mode for XML, and the formats that are XML: SVG, property lists."""

    name = "xml"
    grammar = "xml"
    label = "XML"
    interactive = True
    patterns = [
        "*.xml", "*.xsd", "*.xsl", "*.xslt", "*.svg", "*.plist", "*.rss", "*.atom", "*.xaml",
        "*.csproj", "*.fsproj", "*.vbproj", "*.props", "*.targets", "*.resx", "*.wsdl",
    ]  # fmt: skip


class CssMode(ProgMode):
    """Major mode for CSS."""

    name = "css"
    grammar = "css"
    label = "CSS"
    patterns = ["*.css"]
    defaults = {"tab_width": 2}
    syntax = replace(ProgMode.syntax, block_comment=("/*", "*/"), symbol_chars="-")
    constants = words(
        "inherit initial unset revert none auto normal bold italic block inline flex grid",
        "absolute relative fixed sticky static hidden visible transparent currentColor solid",
    )
    calls = True
    rules = (
        (r"@[\w-]+", "keyword"),  # @media, @import
        (r"!important\b", "keyword"),
        (r"#[0-9a-fA-F]{3,8}\b(?![\w-])", "number"),  # a colour
        (r"^\s*(--[\w-]+|[A-Za-z-][\w-]*)(?=\s*:\s)", {1: "type"}),  # a property
        (r"[.#][A-Za-z_][\w-]*", "function"),  # a class or an id in a selector
        (r"(?<![\w-])-?\d*\.?\d+(?:[a-zA-Z%]+)?", "number"),  # 1.5em, 50%
    )


class ScssMode(CssMode):
    """Major mode for SCSS."""

    name = "scss"
    grammar = "scss"
    label = "SCSS"
    patterns = ["*.scss"]
    syntax = replace(CssMode.syntax, line_comment="//")
    rules = (
        (r"[$@][A-Za-z_][\w-]*(?=\s*:)", "constant"),  # a variable being given a value
        (r"\$[A-Za-z_][\w-]*", "constant"),
        *CssMode.rules,
    )


class LessMode(ScssMode):
    """Major mode for Sass's indented syntax and for Less, which have SCSS's
    words and not its grammar."""

    name = "less"
    grammar = None  # SCSS's grammar does not read these
    label = "Sass/Less"
    patterns = ["*.sass", "*.less"]

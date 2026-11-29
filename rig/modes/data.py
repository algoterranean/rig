"""Modes for data and configuration: JSON, YAML, TOML, INI, files of
environment variables, CSV."""

from __future__ import annotations

from dataclasses import replace

from rig.modes import MarkupMode, ProgMode
from rig.modes.lang import C_LIKE, HASH, words


class JsonMode(ProgMode):
    """Major mode for JSON, and JSON with comments."""

    name = "json"
    grammar = "json"
    label = "JSON"
    patterns = [
        "*.json", "*.jsonc", "*.json5", "*.jsonl", "*.ndjson", "*.geojson", "*.webmanifest",
        "*.ipynb", ".eslintrc", ".prettierrc", ".babelrc", "*.code-workspace", "composer.lock",
    ]  # fmt: skip
    defaults = {"tab_width": 2}
    syntax = replace(C_LIKE, quotes=('"',))
    constants = words("true false null")
    string_rules = ((r"\"(?:[^\"\\]|\\.)*\"(?=\s*:)", "type"),)  # a key


class YamlMode(ProgMode):
    """Major mode for YAML."""

    name = "yaml"
    grammar = "yaml"
    label = "YAML"
    patterns = ["*.yml", "*.yaml", ".clang-format", ".clang-tidy", "*.cff"]
    defaults = {"tab_width": 2}
    syntax = replace(HASH, symbol_chars="-", raw_quotes=("'",), spaced_comments=True)
    constants = words("true false null yes no on off True False Null Yes No On Off TRUE FALSE NULL")
    string_rules = ((r"(\"(?:[^\"\\]|\\.)*\"|'[^']*')(?=\s*:(?:\s|$))", "type"),)
    rules = (
        (r"^(---|\.\.\.)\s*$", "keyword"),  # a document begins or ends
        (r"^\s*(?:-\s+)*([^\s#:'\"&*!|>{}\[\],][^#:]*?)(?=\s*:(?:\s|$))", {1: "type"}),  # a key
        (r"(?<![\w-])[&*][A-Za-z_][\w-]*", "decorator"),  # an anchor, or what refers to one
        (r"(?<!\S)!!?[\w/.-]+", "decorator"),  # a tag
        (r"(?<=:\s)[|>][+-]?\s*$", "keyword"),  # text on the lines below
    )


class TomlMode(ProgMode):
    """Major mode for TOML."""

    name = "toml"
    grammar = "toml"
    label = "TOML"
    patterns = ["*.toml", "Pipfile", "Cargo.lock", "poetry.lock", "uv.lock", "pdm.lock"]
    syntax = replace(
        HASH, quotes=('"""', "'''", '"', "'"), raw_quotes=("'''", "'"), symbol_chars="-"
    )
    constants = words("true false inf nan")
    rules = (
        (r"^\s*\[\[?[^\]#]*\]\]?", "keyword"),  # a table
        (r"^\s*([A-Za-z0-9_.-]+)(?=\s*=)", {1: "type"}),  # a key
        (r"\d{4}-\d\d-\d\d(?:[T ]\d\d:\d\d(?::\d\d(?:\.\d+)?)?(?:Z|[+-]\d\d:\d\d)?)?", "number"),
    )
    string_rules = ((r"(\"[^\"]*\"|'[^']*')(?=\s*=)", "type"),)  # a key in quotes


class IniMode(ProgMode):
    """Major mode for INI files and their like: sections, and keys with values."""

    name = "ini"
    label = "INI"
    patterns = [
        "*.ini", "*.cfg", "*.conf", "*.properties", "*.desktop", "*.service", "*.timer",
        ".gitconfig", ".gitmodules", "setup.cfg", "tox.ini", ".npmrc", ".pylintrc", ".flake8",
    ]  # fmt: skip
    syntax = replace(
        ProgMode.syntax, line_comment=";", more_line_comments=("#",), quotes=('"',), escape=None
    )
    constants = words("true false yes no on off True False Yes No On Off")
    rules = (
        (r"^\s*\[[^\]]*\]", "keyword"),  # a section
        (r"^\s*([^=:#;\[\s][^=:]*?)(?=\s*[=:])", {1: "type"}),  # a key
    )


class EditorConfigMode(IniMode):
    """Major mode for `.editorconfig`."""

    name = "editorconfig"
    label = "EditorConfig"
    patterns = [".editorconfig"]
    constants = IniMode.constants | words("space tab lf crlf cr unset latin1")


class DotenvMode(ProgMode):
    """Major mode for files of environment variables (`.env`)."""

    name = "dotenv"
    label = "Env"
    patterns = [".env", ".env.*", "*.env", ".envrc"]
    syntax = HASH
    keywords = words("export")
    rules = (
        (r"^\s*(?:export\s+)?([A-Za-z_]\w*)(?==)", {1: "type"}),  # the variable
        (r"\$\{[^}]*\}|\$[A-Za-z_]\w*", "constant"),  # another, used in a value
    )


class CsvMode(MarkupMode):
    """Major mode for comma- and tab-separated values."""

    name = "csv"
    label = "CSV"
    patterns = ["*.csv", "*.tsv", "*.psv"]
    defaults = {"wrap": False}
    syntax = replace(MarkupMode.syntax, quotes=('"',), escape=None, brackets=())
    rules = ((r"(?<![\w.])-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?(?![\w.])", "number"),)

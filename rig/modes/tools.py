"""Modes for what tools read: build files (Make, CMake, Docker), queries
(SQL, GraphQL), and git's own files (ignore and attribute lists, diffs)."""

from __future__ import annotations

from dataclasses import replace

from rig.keymap import Keymap
from rig.modes import MarkupMode, ProgMode
from rig.modes.lang import HASH, words

_DOLLAR = (r"\$\{[^}\n]*\}|\$\([^)\n]*\)|\$[A-Za-z_]\w*", "constant")  # a variable being used


class MakefileMode(ProgMode):
    """Major mode for makefiles."""

    name = "makefile"
    grammar = "make"
    label = "Makefile"
    keymap = Keymap("makefile")
    patterns = [
        "Makefile",
        "makefile",
        "GNUmakefile",
        "Makefile.*",
        "*.mk",
        "*.mak",
        "*.make",
        "Kbuild",
    ]
    interpreters = ["make", "gmake"]
    # A recipe's lines begin with a tab, and nothing is to change that.
    defaults = {"indent_with_tabs": True, "auto_indent": False, "tab_width": 8}
    syntax = replace(HASH, quotes=('"', "'"), symbol_chars="-")
    keywords = words(
        "ifeq ifneq ifdef ifndef else endif define endef export unexport override include",
        "sinclude vpath private undefine",
    )
    rules = (
        (r"\$[({][^)}\n]*[)}]|\$[@<^+?*%$]", "constant"),  # a variable being used
        (r"^\s*-include\b", "keyword"),
        (r"^([^\s:#=$][^:#=\n]*?)\s*::?(?!=)", {1: "function"}),  # a target
        (
            r"^\s*(?:export\s+|override\s+)?([A-Za-z_][\w.-]*)\s*(?=[:+?!]?=)",
            {1: "type"},
        ),  # a variable being set
    )


class CMakeMode(ProgMode):
    """Major mode for CMake."""

    name = "cmake"
    grammar = "cmake"
    label = "CMake"
    patterns = ["CMakeLists.txt", "*.cmake", "*.cmake.in", "CMakeCache.txt"]
    syntax = replace(HASH, block_comment=("#[[", "]]"), quotes=('"',))
    ignore_case = True
    keywords = words(
        "if elseif else endif foreach endforeach while endwhile function endfunction macro",
        "endmacro block endblock return break continue",
    )
    constants = words("on off true false yes no and or not")
    calls = True
    capital_constants = True  # VERSION, PUBLIC: the words a command is given
    rules = ((r"\$(?:ENV|CACHE)?\{[^}\n]*\}", "constant"),)


class DockerfileMode(ProgMode):
    """Major mode for Dockerfiles."""

    name = "dockerfile"
    grammar = "dockerfile"
    label = "Dockerfile"
    patterns = [
        "Dockerfile",
        "Dockerfile.*",
        "*.dockerfile",
        "*.Dockerfile",
        "Containerfile",
        "Containerfile.*",
    ]
    defaults = {"auto_indent": False}
    syntax = replace(HASH, spaced_comments=True)
    rules = (
        # An instruction is one at the start of its line, in whatever case.
        (
            r"^\s*(?i:FROM|RUN|CMD|LABEL|MAINTAINER|EXPOSE|ENV|ADD|COPY|ENTRYPOINT|VOLUME|USER"
            r"|WORKDIR|ARG|ONBUILD|STOPSIGNAL|HEALTHCHECK|SHELL)\b",
            "keyword",
        ),
        (r"(?<=\s)(?i:AS)(?=\s+\S+\s*$)", "keyword"),  # FROM image AS name
        (r"(?<=\s)--[a-z][\w-]*(?==)?", "type"),  # --from=, --chown=
        _DOLLAR,
    )


class SqlMode(ProgMode):
    """Major mode for SQL."""

    name = "sql"
    grammar = "sql"
    label = "SQL"
    patterns = ["*.sql", "*.ddl", "*.dml", "*.psql", "*.pgsql", "*.mysql"]
    syntax = replace(
        ProgMode.syntax,
        line_comment="--",
        block_comment=("/*", "*/"),
        quotes=("'", '"', "`"),
        escape=None,
    )
    ignore_case = True
    keywords = words(
        "add all alter analyze and any as asc begin between by cascade case check column commit",
        "constraint create cross database default delete desc distinct drop else end except",
        "exists explain foreign from full grant group having if in index inner insert",
        "intersect into is join key left like limit materialized natural not offset on or",
        "order outer over partition primary references returning revoke right rollback schema",
        "select set table then to transaction trigger truncate union unique update using",
        "values view when where window with",
    )
    types = words(
        "bigint binary bit blob bool boolean char character date datetime decimal double float",
        "int integer interval json jsonb numeric real serial smallint text time timestamp",
        "timestamptz tinyint uuid varbinary varchar",
    )
    constants = words("null true false current_date current_time current_timestamp")
    builtins = words(
        "avg cast coalesce concat count extract greatest least length lower max min now nullif",
        "replace round substring sum trim upper row_number rank dense_rank lag lead",
    )
    rules = ((r"[:@$][A-Za-z_]\w*|\$\d+|\?", "constant"),)  # a value to be given when it is run


class GraphQLMode(ProgMode):
    """Major mode for GraphQL."""

    name = "graphql"
    grammar = "graphql"
    label = "GraphQL"
    patterns = ["*.graphql", "*.graphqls", "*.gql"]
    defaults = {"tab_width": 2}
    syntax = replace(HASH, quotes=('"""', '"'))
    keywords = words(
        "query mutation subscription fragment on type interface union enum input scalar schema",
        "extend directive implements repeatable",
    )
    types = words("Int Float String Boolean ID")
    constants = words("true false null")
    definers = {
        "type": "type", "interface": "type", "union": "type", "enum": "type", "input": "type",
        "scalar": "type", "fragment": "type", "query": "function", "mutation": "function",
        "subscription": "function",
    }  # fmt: skip
    capital_types = True
    rules = ((r"\$[A-Za-z_]\w*", "constant"), (r"@[A-Za-z_]\w*", "decorator"))


# -- git's own files ---------------------------------------------------------------------------


class GitIgnoreMode(MarkupMode):
    """Major mode for lists of files to ignore: `.gitignore` and its like."""

    name = "gitignore"
    label = "Git Ignore"
    patterns = [
        ".gitignore", "*.gitignore", ".dockerignore", ".npmignore", ".eslintignore",
        ".prettierignore", ".hgignore", ".ignore", ".rgignore", ".fdignore", ".stignore",
    ]  # fmt: skip
    defaults = {"wrap": False}
    syntax = replace(MarkupMode.syntax, quotes=(), line_comment="#", spaced_comments=True)
    rules = (
        (r"^\s*#.*", "comment"),
        (r"^!", "keyword"),  # not ignored after all
        (r"\*\*?|\?|\[[^\]\n]*\]", "constant"),  # what stands for any name, or part of one
        (r"/\s*$", "type"),  # a directory
    )


class GitAttributesMode(MarkupMode):
    """Major mode for `.gitattributes`."""

    name = "gitattributes"
    label = "Git Attributes"
    patterns = [".gitattributes", "*.gitattributes"]
    defaults = {"wrap": False}
    syntax = replace(MarkupMode.syntax, quotes=('"',), line_comment="#", spaced_comments=True)
    rules = (
        (r"^\s*#.*", "comment"),
        (r"^\s*(\S+)", {1: "function"}),  # the files it is about
        (r"\s([-!]?[A-Za-z_][\w.-]*)(=)(\S+)", {1: "type", 3: "constant"}),  # name=value
        (r"(?<=\s)[-!]?[A-Za-z_][\w.-]*", "type"),  # an attribute set, or unset
    )


class DiffMode(MarkupMode):
    """Major mode for diffs and patches."""

    name = "diff"
    grammar = "diff"
    label = "Diff"
    patterns = ["*.diff", "*.patch", "*.rej"]
    defaults = {"wrap": False}
    syntax = replace(MarkupMode.syntax, quotes=(), brackets=())
    rules = (
        (r"^(?:---|\+\+\+)\s.*", "keyword"),  # the two files
        (r"^@@.*?@@", "function"),  # where in them
        (
            r"^(?:diff|index|new file|deleted file|old mode|new mode|similarity|rename|copy|Binary"
            r"|Only in)\b.*",
            "decorator",
        ),
        (r"^(?:From|Date|Subject|From:|Signed-off-by:)\s.*", "comment"),  # a patch sent by mail
        (r"^\+.*", "diff-added"),
        (r"^-.*", "diff-removed"),
        (r"^!.*", "diff-changed"),
        (r"^\\ .*", "comment"),  # "\ No newline at end of file"
    )


# A recipe's lines begin with a tab: the key puts one in, where in a
# program it would indent the line by what is around it (and here, after a
# target at the left edge, would take the recipe's tab away).
assert MakefileMode.keymap is not None
MakefileMode.keymap.bind("<tab>", "self_insert_tab")

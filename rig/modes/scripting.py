"""Modes for scripting languages: Ruby, PHP, Perl, Lua, R, Julia, Elixir, Erlang."""

from __future__ import annotations

from dataclasses import replace

from rig.modes import ProgMode
from rig.modes.lang import C_LIKE, HASH, words

# A name with a colon before it, which Ruby and Elixir call a symbol or an atom.
_COLON_NAME = (r"(?<![:\w]):[A-Za-z_]\w*[?!]?", "constant")


class RubyMode(ProgMode):
    """Major mode for Ruby."""

    name = "ruby"
    grammar = "ruby"
    label = "Ruby"
    patterns = [
        "*.rb",
        "*.rake",
        "*.gemspec",
        "*.ru",
        "Rakefile",
        "Gemfile",
        "Vagrantfile",
        "Brewfile",
    ]
    interpreters = ["ruby", "jruby"]
    defaults = {"tab_width": 2}
    syntax = replace(HASH, quotes=('"', "'", "`"), word_chars="_?!")
    keywords = words(
        "alias and begin BEGIN break case class def defined? do else elsif end END ensure for",
        "if in module next not or redo rescue retry return super then undef unless until when",
        "while yield require require_relative include extend attr_reader attr_writer",
        "attr_accessor private protected public raise",
    )
    constants = words("nil true false self __FILE__ __LINE__")
    definers = {"def": "function", "class": "type", "module": "type"}
    capital_types = True
    rules = (
        _COLON_NAME,
        (r"@@?[A-Za-z_]\w*", "decorator"),  # an instance's or a class's variable
        (r"\$[A-Za-z_]\w*", "decorator"),  # a global
        (r"\b[A-Za-z_]\w*:(?!:)", "constant"),  # a key: `name: value`
    )


class PhpMode(ProgMode):
    """Major mode for PHP."""

    name = "php"
    grammar = "php"
    label = "PHP"
    patterns = ["*.php", "*.phtml", "*.php3", "*.php4", "*.php5", "*.phps"]
    interpreters = ["php"]
    syntax = replace(C_LIKE, more_line_comments=("#",), word_chars="_$")
    keywords = words(
        "abstract and as break callable case catch class clone const continue declare default",
        "do echo else elseif empty enddeclare endfor endforeach endif endswitch endwhile enum",
        "extends final finally fn for foreach function global goto if implements include",
        "include_once instanceof insteadof interface isset list match namespace new or print",
        "private protected public readonly require require_once return static switch throw",
        "trait try unset use var while xor yield",
    )
    types = words("array bool float int iterable mixed never object string void")
    constants = words("true false null TRUE FALSE NULL $this self parent")
    definers = {
        "function": "function",
        "class": "type",
        "interface": "type",
        "trait": "type",
        "enum": "type",
    }
    calls = True
    capital_types = True
    rules = ((r"<\?(?:php|=)?|\?>", "decorator"),)


class PerlMode(ProgMode):
    """Major mode for Perl."""

    name = "perl"
    grammar = "perl"
    label = "Perl"
    patterns = ["*.pl", "*.pm", "*.t", "*.pod", "*.psgi"]
    interpreters = ["perl"]
    syntax = replace(HASH, quotes=('"', "'", "`"), word_chars="_$@%", spaced_comments=True)
    keywords = words(
        "and cmp continue do else elsif eq for foreach ge gt if last le local lt my ne next no",
        "not or our package redo require return sub unless until use while xor",
    )
    builtins = words(
        "print printf say push pop shift unshift splice keys values each exists delete defined",
        "open close die warn chomp chop join split map grep sort reverse length substr index",
        "sprintf ref bless scalar wantarray eval",
    )
    constants = words("undef __FILE__ __LINE__ __PACKAGE__ STDIN STDOUT STDERR")
    definers = {"sub": "function", "package": "type"}
    rules = ((r"^=[A-Za-z]\w*.*", "comment"),)  # a line of documentation's markup


class LuaMode(ProgMode):
    """Major mode for Lua."""

    name = "lua"
    grammar = "lua"
    label = "Lua"
    patterns = ["*.lua", "*.rockspec"]
    interpreters = ["lua", "luajit"]
    defaults = {"tab_width": 2}
    syntax = replace(ProgMode.syntax, line_comment="--", block_comment=("--[[", "]]"))
    keywords = words(
        "and break do else elseif end for function goto if in local not or repeat return then",
        "until while",
    )
    constants = words("nil true false self _G _VERSION")
    builtins = words(
        "assert error getmetatable ipairs load next pairs pcall print rawget rawset require",
        "select setmetatable tonumber tostring type unpack xpcall",
    )
    definers = {"function": "function"}
    calls = True


class RMode(ProgMode):
    """Major mode for R."""

    name = "r"
    grammar = "r"
    label = "R"
    patterns = ["*.r", "*.R", ".Rprofile", "*.Rprofile"]
    interpreters = ["Rscript", "R"]
    defaults = {"tab_width": 2}
    syntax = replace(HASH, quotes=('"', "'", "`"), word_chars="_.")
    keywords = words("if else repeat while function for next break in return library require")
    constants = words("TRUE FALSE NULL NA NA_integer_ NA_real_ NA_character_ Inf NaN T F")
    calls = True
    rules = ((r"<<?-|->>?", "keyword"),)  # the arrows that assign


class JuliaMode(ProgMode):
    """Major mode for Julia."""

    name = "julia"
    grammar = "julia"
    label = "Julia"
    patterns = ["*.jl"]
    interpreters = ["julia"]
    # A quote alone is a transpose more often than a character.
    syntax = replace(
        HASH, block_comment=("#=", "=#"), nested_comments=True, quotes=('"""', '"'),
        word_chars="_!",
        auto_pairs=(("(", ")"), ("[", "]"), ("{", "}"), ('"', '"')),
    )  # fmt: skip
    keywords = words(
        "abstract baremodule begin break catch const continue do else elseif end export finally",
        "for function global if import in isa let local macro module mutable primitive quote",
        "return struct try type using where while",
    )
    types = words(
        "Any Bool Char Float16 Float32 Float64 Int Int8 Int16 Int32 Int64 UInt UInt8 String",
        "Symbol Vector Matrix Array Dict Set Tuple Nothing Missing Number Real Integer",
    )
    constants = words("true false nothing missing Inf NaN pi")
    definers = {"function": "function", "struct": "type", "module": "type", "macro": "function"}
    calls = True
    capital_types = True
    rules = ((r"@[A-Za-z_]\w*", "decorator"),)  # a macro being called


class ElixirMode(ProgMode):
    """Major mode for Elixir."""

    name = "elixir"
    grammar = "elixir"
    label = "Elixir"
    patterns = ["*.ex", "*.exs", "*.heex", "mix.lock"]
    interpreters = ["elixir", "iex"]
    defaults = {"tab_width": 2}
    syntax = replace(HASH, quotes=('"""', "'''", '"', "'"), word_chars="_?!")
    keywords = words(
        "after alias and case catch cond def defdelegate defexception defguard defimpl defmacro",
        "defmacrop defmodule defoverridable defp defprotocol defstruct do else end fn for if",
        "import in not or quote raise receive require rescue try unless unquote use when with",
    )
    constants = words("nil true false __MODULE__ __DIR__ __ENV__")
    definers = {
        "def": "function", "defp": "function", "defmacro": "function", "defmacrop": "function",
        "defguard": "function", "defdelegate": "function", "defmodule": "type",
        "defprotocol": "type", "defimpl": "type",
    }  # fmt: skip
    capital_types = True
    rules = (
        _COLON_NAME,
        (r"@[a-z_]\w*", "decorator"),  # a module's attribute: @doc, @spec
        (r"\b[a-z_]\w*[?!]?:(?!:)", "constant"),  # a key: `name: value`
    )


class ErlangMode(ProgMode):
    """Major mode for Erlang."""

    name = "erlang"
    grammar = "erlang"
    label = "Erlang"
    patterns = ["*.erl", "*.hrl", "*.escript", "rebar.config", "*.app.src"]
    interpreters = ["escript", "erl"]
    syntax = replace(ProgMode.syntax, line_comment="%", quotes=('"',), word_chars="_@")
    keywords = words(
        "after and andalso band begin bnot bor bsl bsr bxor case catch cond div end fun if let",
        "maybe not of or orelse receive rem try when xor",
    )
    constants = words("true false undefined ok error")
    calls = True
    rules = (
        (r"^-[a-z_]+(?=\s*\()", "decorator"),  # -module(...), -export(...)
        (r"\?[A-Za-z_]\w*", "constant"),  # a macro being used
        (r"\$(?:\\.|.)", "string"),  # a character: $a
    )

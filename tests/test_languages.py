"""The language modes (ALG-5): each is chosen for its files, and gives the
things of its language their faces.  A sample of each, with what matters most
in it looked at; not a test of every word of every language."""

from __future__ import annotations

import pytest
from langkit import face_of, faces, mode_of

from rig import modes

# -- web ---------------------------------------------------------------------------------


def test_javascript() -> None:
    code = (
        "// a comment\n"
        "import { thing } from './mod.js';\n"
        "export class Widget extends Base {\n"
        "  async render(count = 2) { return `<b>${count}\n"
        "  lines</b>`; }\n"
        "}\n"
        "const total = compute(MAX, null) /* note */;\n"
        "function greet(name) { if (name === undefined) throw new Error('none'); }\n"
    )
    lines = faces("javascript", code)
    assert lines[0] == [("// a comment", "comment")]
    assert lines[1] == [("import", "keyword"), ("from", "keyword"), ("'./mod.js'", "string")]
    assert lines[2][:4] == [
        ("export", "keyword"),
        ("class", "keyword"),
        ("Widget", "type"),
        ("extends", "keyword"),
    ]
    assert ("`<b>${count}", "string") in lines[3] and lines[4][0] == ("  lines</b>`", "string")
    assert ("compute", "function") in lines[6] and ("null", "constant") in lines[6]
    assert ("/* note */", "comment") in lines[6]
    assert lines[7][:2] == [("function", "keyword"), ("greet", "function")]
    assert ("Error", "function") in lines[7]  # called: `new Error(...)`
    assert (
        mode_of("app.mjs") == "javascript" and mode_of("x", "#!/usr/bin/env node") == "javascript"
    )


def test_typescript() -> None:
    code = (
        "interface Shape { readonly sides: number; name?: string }\n"
        "export type Id = string | number;\n"
        "@Component\n"
        "abstract class Base<T> implements Shape { private x: T; }\n"
        "enum Colour { Red }\n"
    )
    lines = faces("typescript", code)
    assert lines[0][:2] == [("interface", "keyword"), ("Shape", "type")]
    assert ("readonly", "keyword") in lines[0] and ("number", "type") in lines[0]
    assert lines[1][:3] == [("export", "keyword"), ("type", "keyword"), ("Id", "type")]
    assert lines[2] == [("@Component", "decorator")]
    assert ("abstract", "keyword") in lines[3] and ("implements", "keyword") in lines[3]
    assert lines[4][:2] == [("enum", "keyword"), ("Colour", "type")]
    assert (mode_of("a.ts"), mode_of("b.tsx")) == ("typescript", "tsx")
    assert faces("tsx", code) == lines  # the same to the table
    assert modes.lookup("typescript").display() == "TypeScript"


def test_html_and_xml() -> None:
    page = (
        "<!DOCTYPE html>\n"
        '<a href="x.html" class=\'big\'>Don\'t &amp; "do"</a>\n'
        "<!-- a comment\n"
        "  over lines --> <br/>\n"
    )
    lines = faces("html", page)
    assert lines[0] == [("<!DOCTYPE", "decorator")]
    assert lines[1] == [
        ("a", "keyword"), ("href", "type"), ('"x.html"', "string"), ("class", "type"),
        ("'big'", "string"), ("&amp;", "constant"), ("a", "keyword"),
    ]  # fmt: skip
    assert lines[2] == [("<!-- a comment", "comment")]
    assert lines[3] == [("  over lines -->", "comment"), ("br", "keyword")]
    xml = faces("xml", '<?xml version="1.0"?>\n<ns:item id="3"><![CDATA[a < b]]></ns:item>\n')
    assert xml[0][0] == ("<?xml", "decorator") and ('"1.0"', "string") in xml[0]
    assert xml[1][:3] == [("ns:item", "keyword"), ("id", "type"), ('"3"', "string")]
    assert ("<![CDATA[a < b]]>", "string") in xml[1]
    assert mode_of("index.htm") == "html" and mode_of("icon.svg") == mode_of("App.csproj") == "xml"


def test_css_and_scss() -> None:
    sheet = (
        "@media (min-width: 40em) {\n"
        "  .card > a:hover, #main { /* note */\n"
        "    color: #ff00aa !important;\n"
        "    margin-top: 1.5em;\n"
        "    --gap: calc(100% - 4px);\n"
        "    display: none;\n"
        "  }\n"
        "}\n"
    )
    lines = faces("css", sheet)
    assert lines[0][0] == ("@media", "keyword") and ("40em", "number") in lines[0]
    assert lines[1] == [(".card", "function"), ("#main", "function"), ("/* note */", "comment")]
    assert lines[2] == [("color", "type"), ("#ff00aa", "number"), ("!important", "keyword")]
    assert lines[3] == [("margin-top", "type"), ("1.5em", "number")]
    assert lines[4][:2] == [("--gap", "type"), ("calc", "function")]
    assert lines[5] == [("display", "type"), ("none", "constant")]
    scss = faces("scss", "$gap: 4px; // spacing\n.a { margin: $gap; @include big; }\n")
    assert scss[0] == [("$gap", "constant"), ("4px", "number"), ("// spacing", "comment")]
    assert ("$gap", "constant") in scss[1] and ("@include", "keyword") in scss[1]
    assert mode_of("a.css") == "css" and mode_of("a.scss") == "scss"
    # Sass's indented syntax and Less have SCSS's words; SCSS's grammar does not read them.
    assert mode_of("a.less") == mode_of("a.sass") == "less"
    less = faces("less", "@gap: 4px; // spacing\n.a { margin: @gap; }\n")
    assert less[0][-1] == ("// spacing", "comment") and ("4px", "number") in less[0]


# -- data and configuration ----------------------------------------------------------------


def test_json() -> None:
    lines = faces(
        "json", '{\n  "name": "x: y", "n": [1.5, true, null], // jsonc\n  "url": "http://a/b"\n}\n'
    )
    assert lines[1] == [
        ('"name"', "type"), ('"x: y"', "string"), ('"n"', "type"), ("1.5", "number"),
        ("true", "constant"), ("null", "constant"), ("// jsonc", "comment"),
    ]  # fmt: skip
    assert lines[2] == [('"url"', "type"), ('"http://a/b"', "string")]  # no comment in a string
    assert mode_of("package.json") == mode_of("tsconfig.jsonc") == mode_of(".eslintrc") == "json"


def test_yaml() -> None:
    text = (
        "---\n"
        "name: rig  # the name\n"
        "on: [push, pull_request]\n"
        "jobs:\n"
        "  - run-on: &default ubuntu-latest\n"
        "    \"quoted key\": 'it''s'\n"
        "    script: |\n"
        "      echo hi\n"
        "    again: *default\n"
        "    ok: true\n"
    )
    lines = faces("yaml", text)
    assert lines[0] == [("---", "keyword")]
    assert lines[1] == [("name", "type"), ("# the name", "comment")]
    assert lines[2][0] == ("on", "type")
    assert lines[3] == [("jobs", "type")]
    assert lines[4] == [("run-on", "type"), ("&default", "decorator")]
    assert lines[5][0] == ('"quoted key"', "type")
    assert lines[6] == [("script", "type"), ("|", "keyword")]
    assert lines[8] == [("again", "type"), ("*default", "decorator")]
    assert lines[9] == [("ok", "type"), ("true", "constant")]
    assert mode_of("ci.yml") == mode_of("x.yaml") == "yaml"


def test_toml() -> None:
    text = (
        "[tool.ruff]  # a table\n"
        'line-length = 100\nname = "x"\n'
        "[[bin]]\n"
        "when = 2026-11-28T10:00:00Z\n"
        'text = """\nover lines"""\n'
        "on = true\n"
    )
    lines = faces("toml", text)
    assert lines[0] == [("[tool.ruff]", "keyword"), ("# a table", "comment")]
    assert lines[1] == [("line-length", "type"), ("100", "number")]
    assert lines[2] == [("name", "type"), ('"x"', "string")]
    assert lines[3] == [("[[bin]]", "keyword")]
    assert lines[4] == [("when", "type"), ("2026-11-28T10:00:00Z", "number")]
    assert lines[5] == [("text", "type"), ('"""', "string")] and lines[6] == [
        ('over lines"""', "string")
    ]
    assert lines[7] == [("on", "type"), ("true", "constant")]
    assert mode_of("pyproject.toml") == mode_of("uv.lock") == mode_of("Pipfile") == "toml"


def test_ini_editorconfig_and_dotenv() -> None:
    lines = faces("ini", "; a comment\n[core]\n  editor = vim # which\nname: value\nbare = true\n")
    assert lines[0] == [("; a comment", "comment")]
    assert lines[1] == [("[core]", "keyword")]
    assert lines[2] == [("editor", "type"), ("# which", "comment")]
    assert lines[3] == [("name", "type")]
    assert lines[4] == [("bare", "type"), ("true", "constant")]
    config = faces("editorconfig", "root = true\n[*.py]\nindent_style = space\n")
    assert config[1] == [("[*.py]", "keyword")] and config[2] == [
        ("indent_style", "type"),
        ("space", "constant"),
    ]
    env = faces("dotenv", '# secrets\nexport API_KEY="abc"\nHOME_DIR=$HOME/x${USER}\n')
    assert env[0] == [("# secrets", "comment")]
    assert env[1] == [("export", "keyword"), ("API_KEY", "type"), ('"abc"', "string")]
    assert env[2] == [("HOME_DIR", "type"), ("$HOME", "constant"), ("${USER}", "constant")]
    assert mode_of("setup.cfg") == mode_of(".gitconfig") == "ini"
    assert mode_of(".editorconfig") == "editorconfig"
    assert mode_of(".env") == mode_of(".env.local") == mode_of("prod.env") == "dotenv"


def test_csv() -> None:
    lines = faces("csv", 'name,count,"a, quoted ""field"""\nx1,3.5,-2\n')
    assert lines[0] == [('"a, quoted "', "string"), ('"field"', "string"), ('""', "string")]
    assert lines[1] == [("3.5", "number"), ("-2", "number")]
    assert mode_of("data.csv") == mode_of("data.tsv") == "csv"


# -- systems, the JVM, .NET, Apple ---------------------------------------------------------------


def test_c_and_cpp() -> None:
    code = (
        "#include <stdio.h>\n"
        "#define MAX 10\n"
        "struct point { int x; };\n"
        "static size_t count(const char *s) { /* how many */\n"
        "    return strlen(s) + MAX; // done\n"
        "}\n"
    )
    lines = faces("c", code)
    assert lines[0] == [("#include", "decorator"), ("<stdio.h>", "string")]
    assert lines[1] == [("#define", "decorator"), ("MAX", "constant"), ("10", "number")]
    assert lines[2][:3] == [("struct", "keyword"), ("point", "type"), ("int", "type")]
    assert lines[3][:5] == [
        ("static", "keyword"), ("size_t", "type"), ("count", "function"), ("const", "keyword"),
        ("char", "type"),
    ]  # fmt: skip
    assert lines[3][-1] == ("/* how many */", "comment")
    assert lines[4] == [
        ("return", "keyword"),
        ("strlen", "function"),
        ("MAX", "constant"),
        ("// done", "comment"),
    ]
    cpp = faces(
        "cpp", "template <typename T> class Box : public Base { virtual ~Box() = default; };\n"
    )[0]
    assert (
        ("template", "keyword") in cpp and ("typename", "keyword") in cpp and ("Box", "type") in cpp
    )
    assert ("virtual", "keyword") in cpp and ("public", "keyword") in cpp
    assert face_of("cpp", "auto p = nullptr;", "nullptr") == "constant"
    assert mode_of("a.c") == mode_of("a.h") == "c" and mode_of("a.cpp") == mode_of("a.hpp") == "cpp"
    assert modes.lookup("cpp").display() == "C++"


def test_rust_go_and_zig() -> None:
    rust = faces(
        "rust",
        "#[derive(Debug)]\npub fn area<'a>(s: &'a Shape) -> f64 { println!(\"{}\", 'x'); None }\n",
    )
    assert rust[0] == [("#[derive(Debug)]", "decorator")]
    assert rust[1][:3] == [("pub", "keyword"), ("fn", "keyword"), ("area", "function")]
    assert (
        ("'a", "decorator") in rust[1]
        and ("Shape", "type") in rust[1]
        and ("f64", "type") in rust[1]
    )
    assert ("println!", "function") in rust[1] and ("'x'", "string") in rust[1]
    assert ("None", "constant") in rust[1]
    go = faces(
        "go",
        "package main\nfunc Sum(xs []int) (total int) { return len(xs) }\nvar s = `raw\nmore`\n",
    )
    assert go[0] == [("package", "keyword"), ("main", "type")]
    assert go[1][:2] == [("func", "keyword"), ("Sum", "function")]
    assert ("int", "type") in go[1] and ("len", "function") in go[1]
    assert go[2][-1] == ("`raw", "string") and go[3] == [("more`", "string")]
    zig = faces(
        "zig",
        'const std = @import("std"); // top\npub fn main() !void { var x: u8 = undefined; }\n',
    )
    assert zig[0] == [
        ("const", "keyword"),
        ("@import", "function"),
        ('"std"', "string"),
        ("// top", "comment"),
    ]
    assert (
        ("main", "function") in zig[1]
        and ("void", "type") in zig[1]
        and ("undefined", "constant") in zig[1]
    )
    assert (mode_of("a.rs"), mode_of("a.go"), mode_of("go.mod"), mode_of("a.zig")) == (
        "rust",
        "go",
        "go-mod",
        "zig",
    )


def test_assembly() -> None:
    lines = faces("asm", "; entry point\n_start:\n\tmovq $60, %rax  # exit\n\t.globl _start\n")
    assert lines[0] == [("; entry point", "comment")]
    assert lines[1] == [("_start", "function")]
    assert lines[2] == [
        ("movq", "keyword"),
        ("$60", "number"),
        ("%rax", "constant"),
        ("# exit", "comment"),
    ]
    assert lines[3][0] == (".globl", "decorator")
    assert mode_of("boot.s") == mode_of("boot.asm") == "asm"


def test_java_kotlin_and_scala() -> None:
    java = faces(
        "java",
        "@Override\npublic final class Box<T> extends Base {\n  int size() { return MAX + items.size(); }\n}\n",
    )
    assert java[0] == [("@Override", "decorator")]
    assert java[1][:4] == [
        ("public", "keyword"),
        ("final", "keyword"),
        ("class", "keyword"),
        ("Box", "type"),
    ]
    assert java[2] == [
        ("int", "type"), ("size", "function"), ("return", "keyword"), ("MAX", "constant"), ("size", "function"),
    ]  # fmt: skip
    kotlin = faces("kotlin", 'data class P(val x: Int)\nfun show(p: P?) = println("$p") // out\n')
    assert kotlin[0][:3] == [("data", "keyword"), ("class", "keyword"), ("P", "type")]
    assert ("Int", "type") in kotlin[0]
    assert kotlin[1][:2] == [("fun", "keyword"), ("show", "function")] and kotlin[1][-1] == (
        "// out",
        "comment",
    )
    scala = faces("scala", "object Main extends App { def twice(n: Int): Int = n * 2 }\n")[0]
    assert scala[:3] == [("object", "keyword"), ("Main", "type"), ("extends", "keyword")]
    assert ("def", "keyword") in scala and ("twice", "function") in scala
    assert (mode_of("A.java"), mode_of("a.kt"), mode_of("build.sbt")) == ("java", "kotlin", "scala")


def test_csharp_and_fsharp() -> None:
    cs = faces(
        "csharp",
        "#region x\n[Serializable]\npublic record Point(int X) { string Name => nameof(X); }\n",
    )
    assert cs[0] == [("#region", "decorator")] and cs[1] == [("[Serializable]", "decorator")]
    assert cs[2][:3] == [("public", "keyword"), ("record", "keyword"), ("Point", "type")]
    assert (
        ("int", "type") in cs[2] and ("string", "type") in cs[2] and ("nameof", "function") in cs[2]
    )
    fs = faces(
        "fsharp",
        "(* a\n comment *)\nlet rec fact n = if n = 0 then 1 else n * fact (n - 1) // done\n",
    )
    assert fs[0] == [("(* a", "comment")] and fs[1] == [(" comment *)", "comment")]
    assert fs[2][:2] == [("let", "keyword"), ("rec", "keyword")] and fs[2][-1] == (
        "// done",
        "comment",
    )
    assert ("if", "keyword") in fs[2] and ("then", "keyword") in fs[2]
    assert mode_of("A.cs") == "csharp" and mode_of("a.fsx") == "fsharp"
    assert modes.lookup("csharp").display() == "C#" and modes.lookup("fsharp").display() == "F#"


def test_swift_and_objective_c() -> None:
    swift = faces(
        "swift",
        '@MainActor final class Model: ObservableObject {\n  func load(id: Int) async throws -> String { "x" }\n}\n',
    )
    assert swift[0][:4] == [
        ("@MainActor", "decorator"),
        ("final", "keyword"),
        ("class", "keyword"),
        ("Model", "type"),
    ]
    assert swift[1][:2] == [("func", "keyword"), ("load", "function")]
    assert (
        ("Int", "type") in swift[1]
        and ("throws", "keyword") in swift[1]
        and ('"x"', "string") in swift[1]
    )
    objc = faces(
        "objc",
        '#import "A.h"\n@interface Thing : NSObject\n- (void)say { NSLog(@"hi %d", YES); }\n@end\n',
    )
    assert objc[0] == [("#import", "decorator"), ('"A.h"', "string")]
    assert objc[1] == [("@interface", "keyword"), ("Thing", "type"), ("NSObject", "type")]
    assert ("void", "type") in objc[2] and ("NSLog", "function") in objc[2]
    assert ('"hi %d"', "string") in objc[2] and ("YES", "constant") in objc[2]
    assert objc[3] == [("@end", "keyword")]
    assert mode_of("a.swift") == "swift" and mode_of("a.m") == mode_of("a.mm") == "objc"


# -- scripting ---------------------------------------------------------------------------------


def test_ruby_php_and_perl() -> None:
    ruby = faces(
        "ruby", "class Box < Base # a box\n  def full?(n) = @items.size > n && :yes\nend\n"
    )
    assert ruby[0] == [
        ("class", "keyword"),
        ("Box", "type"),
        ("Base", "type"),
        ("# a box", "comment"),
    ]
    assert ruby[1][:2] == [("def", "keyword"), ("full?", "function")]
    assert ("@items", "decorator") in ruby[1] and (":yes", "constant") in ruby[1]
    assert ruby[2] == [("end", "keyword")]
    php = faces(
        "php",
        "<?php\nfunction total(array $class): int { return count($class); } # $class is a name\n",
    )
    assert php[0] == [("<?php", "decorator")]
    assert php[1][:4] == [
        ("function", "keyword"),
        ("total", "function"),
        ("array", "type"),
        ("int", "type"),
    ]
    assert ("count", "function") in php[1] and php[1][-1] == ("# $class is a name", "comment")
    assert ("class", "keyword") not in php[1]  # `$class` is a variable, not the keyword
    perl = faces(
        "perl", "use strict;\nsub area { my ($w) = @_; return $w * $#list; } # done\n=head1 NAME\n"
    )
    assert perl[0][0] == ("use", "keyword")
    assert perl[1][:2] == [("sub", "keyword"), ("area", "function")]
    assert ("my", "keyword") in perl[1] and perl[1][-1] == (
        "# done",
        "comment",
    )  # `$#list` is no comment
    assert perl[2] == [("=head1 NAME", "comment")]
    assert (mode_of("a.rb"), mode_of("Gemfile"), mode_of("a.php"), mode_of("a.pm")) == (
        "ruby",
        "ruby",
        "php",
        "perl",
    )
    assert (
        mode_of("x", "#!/usr/bin/env ruby") == "ruby"
        and mode_of("x", "#!/usr/bin/perl -w") == "perl"
    )


def test_lua_r_and_julia() -> None:
    lua = faces(
        "lua", "local function area(w) --[[ over\nlines ]] return w * 2 end -- done\nprint(nil)\n"
    )
    assert lua[0] == [
        ("local", "keyword"),
        ("function", "keyword"),
        ("area", "function"),
        ("--[[ over", "comment"),
    ]
    assert lua[1] == [
        ("lines ]]", "comment"),
        ("return", "keyword"),
        ("2", "number"),
        ("end", "keyword"),
        ("-- done", "comment"),
    ]
    assert lua[2] == [("print", "function"), ("nil", "constant")]
    r = faces("r", "area <- function(w) { if (is.na(w)) NULL else w * 2 } # ok\n")[0]
    assert ("<-", "keyword") in r and ("function", "keyword") in r and ("is.na", "function") in r
    assert ("NULL", "constant") in r and r[-1] == ("# ok", "comment")
    julia = faces(
        "julia", "#= a\nblock =#\nfunction area(w::Float64)\n  @show w' * 2 # transpose\nend\n"
    )
    assert julia[0] == [("#= a", "comment")] and julia[1] == [("block =#", "comment")]
    assert julia[2] == [("function", "keyword"), ("area", "function"), ("Float64", "type")]
    assert julia[3] == [("@show", "decorator"), ("2", "number"), ("# transpose", "comment")]
    assert (mode_of("a.lua"), mode_of("a.R"), mode_of("a.r"), mode_of("a.jl")) == (
        "lua",
        "r",
        "r",
        "julia",
    )


def test_elixir_and_erlang() -> None:
    elixir = faces(
        "elixir",
        'defmodule Shop.Cart do\n  @doc "Adds"\n  def add(cart, item: i), do: {:ok, [i | cart]} # ok\nend\n',
    )
    assert elixir[0] == [
        ("defmodule", "keyword"),
        ("Shop", "type"),
        ("Cart", "type"),
        ("do", "keyword"),
    ]
    assert elixir[1] == [("@doc", "decorator"), ('"Adds"', "string")]
    assert elixir[2][:2] == [("def", "keyword"), ("add", "function")]
    assert ("item:", "constant") in elixir[2] and (":ok", "constant") in elixir[2]
    erlang = faces(
        "erlang", "-module(shop).\narea(W) when W > 0 -> W * ?TWO; % ok\narea(_) -> error.\n"
    )
    assert erlang[0][0] == ("-module", "decorator")
    assert erlang[1][0] == ("area", "function") and ("when", "keyword") in erlang[1]
    assert ("?TWO", "constant") in erlang[1] and erlang[1][-1] == ("% ok", "comment")
    assert erlang[2] == [("area", "function"), ("error", "constant")]
    assert (mode_of("a.ex"), mode_of("a.exs"), mode_of("a.erl")) == ("elixir", "elixir", "erlang")


# -- functional languages and Lisps -------------------------------------------------------------


def test_haskell_and_ocaml() -> None:
    haskell = faces(
        "haskell",
        "{- a\n   block -}\nmodule Main where -- top\narea :: Shape -> Double\narea s' = case s' of Circle r -> 3 * r\n",
    )
    assert haskell[0] == [("{- a", "comment")] and haskell[1] == [("   block -}", "comment")]
    assert haskell[2] == [
        ("module", "keyword"),
        ("Main", "type"),
        ("where", "keyword"),
        ("-- top", "comment"),
    ]
    assert haskell[3] == [("area", "function"), ("Shape", "type"), ("Double", "type")]
    assert (
        ("case", "keyword") in haskell[4]
        and ("of", "keyword") in haskell[4]
        and ("Circle", "type") in haskell[4]
    )
    ocaml = faces(
        "ocaml",
        "(* a comment *)\nlet rec fact n = if n = 0 then 1 else n * fact (n - 1)\ntype shape = Circle of float\n",
    )
    assert ocaml[0] == [("(* a comment *)", "comment")]
    assert ocaml[1][:3] == [("let", "keyword"), ("rec", "keyword"), ("fact", "function")]
    assert ocaml[2] == [
        ("type", "keyword"),
        ("shape", "type"),
        ("Circle", "type"),
        ("of", "keyword"),
        ("float", "type"),
    ]
    assert (mode_of("a.hs"), mode_of("a.ml"), mode_of("a.mli")) == ("haskell", "ocaml", "ocaml")


def test_the_lisps() -> None:
    clojure = faces(
        "clojure",
        "(ns shop.core (:require [clojure.string :as str]))\n(defn- total [xs] (reduce + 0 xs)) ; sum\n{:a 1 :b nil}\n",
    )
    assert clojure[0][:2] == [("ns", "keyword"), ("shop.core", "type")]
    assert (":require", "constant") in clojure[0] and (":as", "constant") in clojure[0]
    assert clojure[1][:2] == [("defn-", "keyword"), ("total", "function")] and clojure[1][-1] == (
        "; sum",
        "comment",
    )
    assert clojure[2] == [
        (":a", "constant"),
        ("1", "number"),
        (":b", "constant"),
        ("nil", "constant"),
    ]
    elisp = faces(
        "emacs-lisp",
        ';;; init.el\n(defun my-save (&optional arg)\n  (when (eq arg ?a) (save-buffer)))\n(defvar my-flag nil "Doc.")\n',
    )
    assert elisp[0] == [(";;; init.el", "comment")]
    assert elisp[1] == [("defun", "keyword"), ("my-save", "function"), ("&optional", "type")]
    assert ("when", "keyword") in elisp[2] and ("?a", "string") in elisp[2]
    assert elisp[3] == [
        ("defvar", "keyword"),
        ("my-flag", "constant"),
        ("nil", "constant"),
        ('"Doc."', "string"),
    ]
    scheme = faces("scheme", "#| a\nblock |#\n(define (square x) (if #t (* x x) #\\a))\n")
    assert scheme[0] == [("#| a", "comment")] and scheme[1] == [("block |#", "comment")]
    assert scheme[2][:2] == [("define", "keyword"), ("square", "function")]
    assert (
        ("if", "keyword") in scheme[2]
        and ("#t", "constant") in scheme[2]
        and ("#\\a", "string") in scheme[2]
    )
    lisp = faces(
        "common-lisp",
        "(DEFUN area (w &key (h 2)) (* w h)) ; upper case is the same\n(mapcar #'area '(1 2))\n",
    )
    assert lisp[0][:3] == [("DEFUN", "keyword"), ("area", "function"), ("&key", "type")]
    assert lisp[1][0] == ("#'area", "function")
    assert (mode_of("a.clj"), mode_of("init.el"), mode_of("a.scm"), mode_of("a.lisp")) == (
        "clojure", "emacs-lisp", "scheme", "common-lisp",
    )  # fmt: skip


# -- shells ---------------------------------------------------------------------------------------


def test_shell() -> None:
    script = (
        "#!/bin/bash\n"
        'name="$1" # the first\n'
        'greet() { echo "hi ${name}"; }\n'
        "if [ $# -eq 0 ]; then exit 1; fi\n"
        'for f in *.txt; do cat "$f"; done\n'
    )
    lines = faces("shell", script)
    assert lines[0] == [("#!/bin/bash", "comment")]
    assert lines[1] == [("name", "type"), ('"$1"', "string"), ("# the first", "comment")]
    assert lines[2][:2] == [("greet", "function"), ("echo", "function")]
    # `$#` is the number of arguments, not the start of a comment.
    assert lines[3] == [
        ("if", "keyword"), ("$#", "constant"), ("0", "number"), ("then", "keyword"),
        ("exit", "function"), ("1", "number"), ("fi", "keyword"),
    ]  # fmt: skip
    assert lines[4][:3] == [("for", "keyword"), ("in", "keyword"), ("do", "keyword")] and lines[4][
        -1
    ] == ("done", "keyword")
    assert mode_of("run.sh") == mode_of(".zshrc") == mode_of(".bashrc") == "shell"
    assert mode_of("x", "#!/usr/bin/env zsh") == mode_of("x", "#!/bin/sh") == "shell"


def test_csh_fish_powershell_and_batch() -> None:
    csh = faces("csh", "setenv PATH $HOME/bin # mine\nforeach f (*.c)\nend\n")
    assert csh[0] == [("setenv", "function"), ("$HOME", "constant"), ("# mine", "comment")]
    assert csh[1][0] == ("foreach", "keyword") and csh[2] == [("end", "keyword")]
    fish = faces("fish", "function greet -a name # hello\n  set -l x $name; echo $x\nend\n")
    assert fish[0][:2] == [("function", "keyword"), ("greet", "function")] and fish[0][-1] == (
        "# hello",
        "comment",
    )
    assert ("set", "function") in fish[1] and ("$name", "constant") in fish[1]
    ps = faces(
        "powershell",
        "<# a\nblock #>\nFunction Get-Area([int]$w) { IF ($w -gt 0) { Write-Output $w } } # ok\n",
    )
    assert ps[0] == [("<# a", "comment")] and ps[1] == [("block #>", "comment")]
    assert ps[2][:2] == [("Function", "keyword"), ("Get-Area", "function")]
    assert ("[int]", "type") in ps[2] and ("$w", "constant") in ps[2] and ("IF", "keyword") in ps[2]
    assert (
        ("-gt", "type") in ps[2]
        and ("Write-Output", "function") in ps[2]
        and ps[2][-1] == ("# ok", "comment")
    )
    bat = faces(
        "batch",
        '@echo off\nREM a comment\n:: another\n:start\nIF NOT EXIST "%TEMP%\\x" goto start\nset X=%1\n',
    )
    assert bat[0] == [("echo", "keyword")]
    assert bat[1] == [("REM a comment", "comment")] and bat[2] == [(":: another", "comment")]
    assert bat[3] == [(":start", "function")]
    assert (
        bat[4][:3] == [("IF", "keyword"), ("NOT", "keyword"), ("EXIST", "keyword")]
        and ("goto", "keyword") in bat[4]
    )
    assert bat[5] == [("set", "keyword"), ("%1", "constant")]
    assert (mode_of(".cshrc"), mode_of("a.fish"), mode_of("a.ps1"), mode_of("a.bat"), mode_of("a.cmd")) == (
        "csh", "fish", "powershell", "batch", "batch",
    )  # fmt: skip


# -- writing --------------------------------------------------------------------------------------


def test_markdown() -> None:
    text = (
        "# A heading\n"
        "Some **bold**, *slanted* and `code` with a [link](http://x.y) and 50\\% \\*not slanted\\*.\n"
        "- [ ] a task\n"
        "1. an item\n"
        "> quoted\n"
        "```python\n"
        "def f(): pass  # not Markdown in here\n"
        "```\n"
        "<!-- hidden -->\n"
    )
    lines = faces("markdown", text)
    assert lines[0] == [("# A heading", "keyword")]
    assert lines[1] == [
        ("**bold**", "bold"), ("*slanted*", "italic"), ("`code`", "string"), ("[link]", "function"),
        ("(http://x.y)", "string"),
    ]  # fmt: skip
    assert lines[2] == [("- [ ]", "constant")] and lines[3] == [("1.", "constant")]
    assert lines[4] == [("> quoted", "comment")]
    assert lines[5] == [("```python", "string")]
    assert lines[6] == [("def f(): pass  # not Markdown in here", "string")]
    assert lines[7] == [("```", "string")]
    assert lines[8] == [("<!-- hidden -->", "comment")]
    assert mode_of("README.md") == mode_of("notes.markdown") == "markdown"
    assert mode_of("README") == "text"  # as it was


def test_rst_latex_and_org() -> None:
    rst = faces(
        "rst",
        "Title\n=====\n.. note:: Careful\n.. a comment\nUse ``code`` and :ref:`there` and **bold**.\n:author: Me\n",
    )
    assert rst[1] == [("=====", "keyword")]
    assert rst[2] == [(".. note:: Careful", "decorator")] and rst[3] == [
        (".. a comment", "comment")
    ]
    assert rst[4] == [("``code``", "string"), (":ref:`there`", "function"), ("**bold**", "bold")]
    assert rst[5] == [(":author:", "type")]
    latex = faces(
        "latex",
        "\\section{Intro} % a comment\n\\begin{equation} x = 50\\% of $y^2$ \\end{equation}\n",
    )
    assert latex[0] == [("\\section", "keyword"), ("Intro", "function"), ("% a comment", "comment")]
    assert latex[1] == [
        ("\\begin", "keyword"), ("equation", "type"), ("\\%", "constant"),
        ("$y^2$", "string"), ("\\end", "keyword"), ("equation", "type"),
    ]  # fmt: skip
    org = faces(
        "org",
        "#+TITLE: Notes\n* TODO Write it :work:\n** DONE Read\n- [X] item with =code= and [[http://x][a link]]\n# a comment\n<2026-11-28 Sat>\n",
    )
    assert org[0] == [("#+TITLE: Notes", "decorator")]
    assert org[1][:2] == [("*", "keyword"), ("TODO", "warning")] and org[1][-1] == (
        ":work:",
        "type",
    )
    assert org[2][:2] == [("**", "keyword"), ("DONE", "added")]
    assert org[3] == [
        ("- [X]", "constant"),
        ("=code=", "string"),
        ("[[http://x][a link]]", "function"),
    ]
    assert org[4] == [("# a comment", "comment")] and org[5] == [("<2026-11-28 Sat>", "number")]
    assert (mode_of("a.rst"), mode_of("a.tex"), mode_of("refs.bib"), mode_of("todo.org")) == (
        "rst",
        "latex",
        "bibtex",
        "org",
    )
    # A bibliography has TeX's words and not LaTeX's grammar: it keeps the table.
    bib = faces("bibtex", "@article{knuth84,\n  title = {The \\TeX book}, % a note\n}\n")
    assert bib[0] == [("@article", "keyword")]
    assert bib[1] == [("\\TeX", "keyword"), ("% a note", "comment")]
    assert mode_of("plain.bst") == "bibtex"


# -- what tools read ----------------------------------------------------------------------------


def test_makefile_cmake_and_dockerfile() -> None:
    make = faces(
        "makefile",
        "CC ?= gcc # the compiler\n.PHONY: all\nall: $(OBJS) main.o\n\t$(CC) -o $@ $^\nifeq ($(OS),Linux)\nendif\n",
    )
    assert make[0] == [("CC", "type"), ("# the compiler", "comment")]
    assert make[1] == [(".PHONY", "function")]
    assert make[2] == [("all", "function"), ("$(OBJS)", "constant")]
    assert make[3] == [("$(CC)", "constant"), ("$@", "constant"), ("$^", "constant")]
    assert make[4][:2] == [("ifeq", "keyword"), ("$(OS)", "constant")] and make[5] == [
        ("endif", "keyword")
    ]
    cmake = faces(
        "cmake",
        'cmake_minimum_required(VERSION 3.20) # need\nif(NOT WIN32)\n  add_executable(app ${SRC} "main.c")\nendif()\n',
    )
    assert cmake[0] == [
        ("cmake_minimum_required", "function"), ("VERSION", "constant"), ("3.20", "number"),
        ("# need", "comment"),
    ]  # fmt: skip
    assert cmake[1] == [("if", "keyword"), ("NOT", "constant"), ("WIN32", "constant")]
    assert cmake[2] == [
        ("add_executable", "function"),
        ("${SRC}", "constant"),
        ('"main.c"', "string"),
    ]
    docker = faces(
        "dockerfile",
        "# build\nFROM python:3.15 AS base\nRUN pip install x && echo from here\ncopy --from=base /a $HOME/b\n",
    )
    assert docker[0] == [("# build", "comment")]
    assert docker[1] == [("FROM", "keyword"), ("3.15", "number"), ("AS", "keyword")]
    assert docker[2] == [("RUN", "keyword")]  # `from` in a command is not the instruction
    assert docker[3] == [("copy", "keyword"), ("--from", "type"), ("$HOME", "constant")]
    assert (mode_of("Makefile"), mode_of("rules.mk"), mode_of("CMakeLists.txt"), mode_of("Dockerfile"), mode_of("Dockerfile.dev")) == (
        "makefile", "makefile", "cmake", "dockerfile", "dockerfile",
    )  # fmt: skip


def test_sql_and_graphql() -> None:
    sql = faces(
        "sql",
        "-- totals\nSELECT count(*) AS n, name FROM users /* all */ WHERE id = $1 AND note = 'it''s';\ncreate table t (id BIGINT primary key, at timestamp);\n",
    )
    assert sql[0] == [("-- totals", "comment")]
    assert sql[1] == [
        ("SELECT", "keyword"), ("count", "function"), ("AS", "keyword"), ("FROM", "keyword"),
        ("/* all */", "comment"), ("WHERE", "keyword"), ("$1", "constant"), ("AND", "keyword"),
        ("'it'", "string"), ("'s'", "string"),
    ]  # fmt: skip
    assert sql[2] == [
        ("create", "keyword"), ("table", "keyword"), ("BIGINT", "type"), ("primary", "keyword"),
        ("key", "keyword"), ("timestamp", "type"),
    ]  # fmt: skip
    gql = faces(
        "graphql",
        "type User implements Node { id: ID! name: String @deprecated }\nquery Get($id: ID!) { user(id: $id) { name } } # ok\n",
    )
    assert gql[0][:4] == [
        ("type", "keyword"),
        ("User", "type"),
        ("implements", "keyword"),
        ("Node", "type"),
    ]
    assert (
        ("ID", "type") in gql[0]
        and ("String", "type") in gql[0]
        and ("@deprecated", "decorator") in gql[0]
    )
    assert gql[1][:3] == [("query", "keyword"), ("Get", "function"), ("$id", "constant")] and gql[
        1
    ][-1] == ("# ok", "comment")
    assert (mode_of("a.sql"), mode_of("schema.graphql"), mode_of("q.gql")) == (
        "sql",
        "graphql",
        "graphql",
    )


def test_gits_own_files() -> None:
    ignore = faces("gitignore", "# build output\n*.py[co]\n!keep.pyc\nbuild/\nfile#not-a-comment\n")
    assert ignore[0] == [("# build output", "comment")]
    assert ignore[1] == [("*", "constant"), ("[co]", "constant")]
    assert ignore[2] == [("!", "keyword")] and ignore[3] == [("/", "type")]
    assert ignore[4] == []
    attrs = faces("gitattributes", "# attributes\n*.png binary -text diff=exif\n")
    assert attrs[0] == [("# attributes", "comment")]
    assert attrs[1] == [
        ("*.png", "function"),
        ("binary", "type"),
        ("-text", "type"),
        ("diff", "type"),
        ("exif", "constant"),
    ]
    diff = faces(
        "diff",
        "diff --git a/x b/x\nindex 1..2 100644\n--- a/x\n+++ b/x\n@@ -1,2 +1,2 @@ def f():\n-old\n+new\n same\n\\ No newline at end of file\n",
    )
    assert diff[0] == [("diff --git a/x b/x", "decorator")] and diff[1] == [
        ("index 1..2 100644", "decorator")
    ]
    assert diff[2] == [("--- a/x", "keyword")] and diff[3] == [("+++ b/x", "keyword")]
    assert diff[4] == [("@@ -1,2 +1,2 @@", "function")]
    assert diff[5] == [("-old", "diff-removed")] and diff[6] == [("+new", "diff-added")]
    assert diff[7] == [] and diff[8] == [("\\ No newline at end of file", "comment")]
    assert (mode_of(".gitignore"), mode_of(".dockerignore"), mode_of(".gitattributes")) == (
        "gitignore", "gitignore", "gitattributes",
    )  # fmt: skip
    assert mode_of("fix.patch") == mode_of("a.diff") == "diff"
    assert mode_of(".gitconfig") == mode_of(".gitmodules") == "ini"


# -- every mode ------------------------------------------------------------------------------


def _highlighted() -> list[str]:
    """The modes that highlight, and that a user can choose."""
    found: list[str] = []
    for name in sorted(modes.modes):
        mode = modes.lookup(name)
        if mode is not None and mode.highlight and mode.interactive and not mode.minor:
            found.append(name)
    return found


@pytest.mark.parametrize("name", _highlighted())
def test_every_mode_that_highlights_is_sound(name: str) -> None:
    import re

    mode = modes.lookup(name)
    assert mode is not None
    for which in ("rules", "string_rules"):
        for source, _faces in getattr(mode, which):
            re.compile(source)  # a mistake in one would silently lose it
    # Text of no language in particular is highlighted without complaint,
    # whatever it runs into: quotes left open, brackets, marks of every kind.
    awkward = (
        "x = \"open 'and `more\n\t<a b=c> # // -- ; % /* (* {- [[ ]] */\n\\ $v @w #x !y 12ab\n"
    )
    for line in faces(name, awkward):
        for piece, face in line:
            assert piece and face
    # A user can tell it by its name in the status bar, and choose it by a command.
    assert mode.display() and not mode.display().islower()


# -- faults found in review --------------------------------------------------------------------


def test_tab_in_a_makefile_is_a_tab() -> None:
    """A recipe's lines begin with a tab.  The key that indents a line of a
    program by what is around it would take that tab away here."""
    from rig.keymap import Keymap

    def bound(mode: str) -> str | None:
        found = modes.lookup(mode)
        assert found is not None
        for keymap in found.keymaps():
            command = keymap.lookup(["<tab>"]) if hasattr(keymap, "lookup") else None
            if command is not None:
                return str(command)
        return None

    assert isinstance(modes.lookup("makefile").keymap, Keymap)
    assert bound("makefile") == bound("asm") == "self_insert_tab"
    assert bound("python") == "indent_line"  # a program's is as it was


def test_a_wide_row_is_highlighted_in_time_that_grows_with_its_width() -> None:
    import time

    def seconds(fields: int) -> float:
        row = ",".join(str(n) for n in range(fields))
        began = time.perf_counter()
        found = faces("csv", row)[0]
        assert len(found) == fields
        return time.perf_counter() - began

    seconds(200)  # the patterns are compiled, the caches warm
    small, large = seconds(2_000), seconds(20_000)
    # Ten times the fields in something like ten times the time, not a hundred.
    assert large < small * 40, (small, large)
    assert large < 2.0, large


def test_a_backslash_is_a_backslash_in_a_string_that_has_no_escapes() -> None:
    go = faces("go", "p := `C:\\dir\\`\nreturn len(p)\n")
    assert go[0] == [("`C:\\dir\\`", "string")]
    assert go[1] == [("return", "keyword"), ("len", "function")]  # the string ended where it ends
    assert faces("go", 's := "a\\"b" + x')[0] == [
        ('"a\\"b"', "string")
    ]  # an ordinary string has escapes
    shell = faces("shell", "echo 'a\\' && exit 1\n")[0]
    assert ("'a\\'", "string") in shell and ("exit", "function") in shell
    toml = faces("toml", "path = 'C:\\dir\\'\nnext = 1\n")
    assert toml[0] == [("path", "type"), ("'C:\\dir\\'", "string")] and toml[1] == [
        ("next", "type"),
        ("1", "number"),
    ]


def test_a_comment_inside_a_comment() -> None:
    ocaml = faces(
        "ocaml",
        "(* outer (* inner *) still outer *) let x = 1\n(* a (* b\n c *) d\n e *) let y = 2\n",
    )
    assert ocaml[0][0] == ("(* outer (* inner *) still outer *)", "comment")
    assert ocaml[0][1:] == [("let", "keyword"), ("x", "function"), ("1", "number")]
    assert ocaml[1] == [("(* a (* b", "comment")] and ocaml[2] == [(" c *) d", "comment")]
    assert ocaml[3][0] == (" e *)", "comment") and ("let", "keyword") in ocaml[3]
    assert faces("haskell", "{- a {- b -} c -} x = 1")[0][0] == ("{- a {- b -} c -}", "comment")
    assert faces("rust", "/* a /* b */ c */ fn f() {}")[0][:2] == [
        ("/* a /* b */ c */", "comment"),
        ("fn", "keyword"),
    ]
    assert faces("scheme", "#| a #| b |# c |# (define x 1)")[0][0] == (
        "#| a #| b |# c |#",
        "comment",
    )
    # C's do not: the first `*/` ends it.
    assert faces("c", "/* a /* b */ int x;")[0][:2] == [
        ("/* a /* b */", "comment"),
        ("int", "type"),
    ]


def test_a_comments_opener_in_an_attributes_value_is_not_one() -> None:
    html = faces("html", '<a title="<!--">link</a>\n<p>after</p> <!-- a real one -->\n')
    assert html[0] == [("a", "keyword"), ("title", "type"), ('"<!--"', "string"), ("a", "keyword")]
    assert html[1] == [("p", "keyword"), ("p", "keyword"), ("<!-- a real one -->", "comment")]
    assert faces("html", "<a title='<!--'>x</a> <b>y</b>")[0][-1] == ("b", "keyword")


def test_a_lisps_names_may_begin_with_or_be_nothing_but_symbol_characters() -> None:
    lisp = faces("common-lisp", "(defun + (x) x)\n(defvar *global* 1)\n(setf x -1 y (1+ z))\n")
    assert lisp[0] == [("defun", "keyword"), ("+", "function")]  # not `x`
    assert lisp[1] == [("defvar", "keyword"), ("*global*", "constant"), ("1", "number")]
    assert lisp[2] == [("setf", "keyword"), ("-1", "number"), ("1", "number")]
    assert faces("clojure", "(defn <=> [a b] (- a b))")[0][:2] == [
        ("defn", "keyword"),
        ("<=>", "function"),
    ]
    assert faces("scheme", "(define (->string x) x)")[0][:2] == [
        ("define", "keyword"),
        ("->string", "function"),
    ]


def test_a_name_a_rule_has_coloured_is_the_name_a_keyword_was_waiting_for() -> None:
    ps = faces("powershell", "function Get-Area { $x = value }")[0]
    assert ps[:2] == [("function", "keyword"), ("Get-Area", "function")]
    assert ("value", "function") not in ps and ps[-1] == ("$x", "constant")
    # A comment or a string between the keyword and the name is not the name.
    ocaml = faces("ocaml", "let (* note *) calculate x = x")[0]
    assert ocaml == [("let", "keyword"), ("(* note *)", "comment"), ("calculate", "function")]
    assert faces("c", 'struct /* tag */ point { int x; };')[0][:3] == [
        ("struct", "keyword"), ("/* tag */", "comment"), ("point", "type"),
    ]  # fmt: skip

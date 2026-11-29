"""Modes for functional languages and Lisps: Haskell, OCaml, Clojure,
Emacs Lisp, Scheme, Common Lisp."""

from __future__ import annotations

from dataclasses import replace

from rig.modes import ProgMode
from rig.modes.lang import LISP, words

# A name with a colon before it, which Lisps call a keyword.
_LISP_KEYWORD = (r"(?<![\w:.-]):[A-Za-z_*+!?<>=-][\w.*+!?<>=/-]*", "constant")


class HaskellMode(ProgMode):
    """Major mode for Haskell."""

    name = "haskell"
    grammar = "haskell"
    label = "Haskell"
    patterns = ["*.hs", "*.lhs", "*.hsc", "*.hs-boot"]
    interpreters = ["runhaskell", "runghc", "stack"]
    defaults = {"tab_width": 2}
    syntax = replace(
        ProgMode.syntax, line_comment="--", block_comment=("{-", "-}"), nested_comments=True,
        quotes=('"',),
        word_chars="_'", auto_pairs=(("(", ")"), ("[", "]"), ("{", "}"), ('"', '"')),
    )  # fmt: skip
    keywords = words(
        "as case class data default deriving do else family forall foreign hiding if import in",
        "infix infixl infixr instance let module newtype of pattern qualified then type where",
    )
    constants = words("True False Nothing Just Left Right otherwise undefined")
    capital_types = True
    rules = (
        (r"^([a-z_][\w']*)(?=\s*::)", {1: "function"}),  # a name whose type is being given
        (r"'(?:[^'\\]|\\[^']*)'", "string"),  # a character
    )


class OCamlMode(ProgMode):
    """Major mode for OCaml."""

    name = "ocaml"
    grammar = "ocaml"
    label = "OCaml"
    patterns = ["*.ml", "*.mli", "*.mll", "*.mly", "*.re", "*.rei"]
    interpreters = ["ocaml"]
    defaults = {"tab_width": 2}
    syntax = replace(
        ProgMode.syntax, block_comment=("(*", "*)"), nested_comments=True, quotes=('"',),
        word_chars="_'",
        auto_pairs=(("(", ")"), ("[", "]"), ("{", "}"), ('"', '"')),
    )  # fmt: skip
    keywords = words(
        "and as assert begin class constraint do done downto else end exception external for",
        "fun function functor if in include inherit initializer lazy let match method module",
        "mutable new nonrec object of open or private rec sig struct then to try type val",
        "virtual when while with mod land lor lxor lsl lsr asr",
    )
    types = words("int float bool char string unit list array option ref exn bytes")
    constants = words("true false None Some Ok Error")
    definers = {
        "let": "function",
        "type": "type",
        "module": "type",
        "exception": "type",
        "val": "function",
    }
    capital_types = True


class ClojureMode(ProgMode):
    """Major mode for Clojure, ClojureScript and EDN."""

    name = "clojure"
    grammar = "clojure"
    label = "Clojure"
    patterns = ["*.clj", "*.cljs", "*.cljc", "*.cljx", "*.edn", "*.bb"]
    interpreters = ["clojure", "clj", "bb", "lein"]
    defaults = {"tab_width": 2}
    syntax = replace(LISP, block_comment=None)
    keywords = words(
        "def defn defn- defmacro defmulti defmethod defonce defprotocol defrecord deftype",
        "defstruct fn let letfn loop recur if if-let if-not if-some when when-let when-not",
        "when-some cond condp case do doseq dotimes for while try catch finally throw ns",
        "require import use in-ns quote var new set! binding with-open and or not comment",
    )
    constants = words("nil true false")
    definers = {
        "defn": "function", "defn-": "function", "defmacro": "function", "defmulti": "function",
        "defmethod": "function", "def": "function", "defonce": "function", "ns": "type",
        "defprotocol": "type", "defrecord": "type", "deftype": "type",
    }  # fmt: skip
    rules = (
        _LISP_KEYWORD,
        (
            r"\\(?:newline|space|tab|return|backspace|formfeed|u[0-9a-fA-F]{4}|.)",
            "string",
        ),  # a character
        (r"#_", "comment"),
    )


class EmacsLispMode(ProgMode):
    """Major mode for Emacs Lisp."""

    name = "emacs-lisp"
    grammar = "elisp"
    label = "Emacs Lisp"
    patterns = ["*.el", ".emacs", "_emacs", "*.emacs", "Cask", "Eask"]
    interpreters = ["emacs"]
    defaults = {"tab_width": 2}
    syntax = replace(LISP, block_comment=None)
    keywords = words(
        "defun defmacro defvar defvar-local defconst defcustom defgroup defface defsubst",
        "defalias define-minor-mode define-derived-mode cl-defun cl-defmacro cl-defstruct",
        "lambda let let* letrec if when unless cond pcase progn prog1 prog2 while dolist",
        "dotimes and or not setq setq-local setf quote function condition-case unwind-protect",
        "save-excursion save-restriction with-current-buffer interactive require provide",
        "catch throw ignore-errors",
    )
    constants = words("nil t")
    definers = {
        "defun": "function", "defmacro": "function", "defsubst": "function", "defalias": "function",
        "cl-defun": "function", "cl-defmacro": "function", "define-minor-mode": "function",
        "define-derived-mode": "function", "defvar": "constant", "defvar-local": "constant",
        "defconst": "constant", "defcustom": "constant", "defgroup": "type", "defface": "type",
        "cl-defstruct": "type",
    }  # fmt: skip
    rules = (
        _LISP_KEYWORD,
        (r"&(?:optional|rest|key|body|aux)\b", "type"),
        (r"\?(?:\\.|[^\s\\])", "string"),  # a character: ?a
    )


class SchemeMode(ProgMode):
    """Major mode for Scheme and Racket."""

    name = "scheme"
    grammar = "scheme"
    label = "Scheme"
    patterns = ["*.scm", "*.ss", "*.sld", "*.sls", "*.rkt", "*.rktl", "*.rktd"]
    interpreters = ["guile", "racket", "scheme", "csi", "chibi-scheme", "gosh"]
    defaults = {"tab_width": 2}
    syntax = LISP
    keywords = words(
        "define define-syntax define-record-type define-values define-library define-struct",
        "lambda let let* letrec letrec* let-values let-syntax if cond case when unless and or",
        "not begin do set! quote quasiquote unquote delay force syntax-rules else import export",
        "require provide module call/cc call-with-current-continuation dynamic-wind guard",
        "parameterize",
    )
    definers = {"define": "function", "define-syntax": "function", "define-record-type": "type"}
    rules = (
        (r"#(?:t|f|true|false)\b", "constant"),
        (r"#\\(?:[A-Za-z]+|.)", "string"),  # a character: #\a, #\space
        (r"#:[\w-]+", "constant"),  # a keyword, as Racket writes one
        (r"#lang\s+\S+", "decorator"),
    )


class CommonLispMode(ProgMode):
    """Major mode for Common Lisp."""

    name = "common-lisp"
    grammar = "commonlisp"
    label = "Common Lisp"
    patterns = ["*.lisp", "*.lsp", "*.cl", "*.asd", "*.sbclrc", ".sbclrc"]
    interpreters = ["sbcl", "clisp", "ecl", "ccl"]
    defaults = {"tab_width": 2}
    syntax = LISP
    ignore_case = True
    keywords = words(
        "defun defmacro defvar defparameter defconstant defclass defstruct defgeneric defmethod",
        "defpackage deftype define-condition in-package lambda let let* flet labels macrolet",
        "if when unless cond case ecase typecase progn prog1 block return return-from loop do",
        "dolist dotimes and or not setf setq quote function declare the handler-case",
        "handler-bind unwind-protect multiple-value-bind destructuring-bind with-open-file",
        "eval-when",
    )
    constants = words("nil t")
    definers = {
        "defun": "function", "defmacro": "function", "defgeneric": "function",
        "defmethod": "function", "defvar": "constant", "defparameter": "constant",
        "defconstant": "constant", "defclass": "type", "defstruct": "type", "defpackage": "type",
        "deftype": "type", "define-condition": "type",
    }  # fmt: skip
    rules = (
        _LISP_KEYWORD,
        (r"&(?:optional|rest|key|body|aux|allow-other-keys|whole|environment)\b", "type"),
        (r"#\\(?:[A-Za-z]+|.)", "string"),  # a character: #\a, #\Space
        (r"#'[^\s()]+", "function"),  # a function, named
    )

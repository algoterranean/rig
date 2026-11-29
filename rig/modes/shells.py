"""Modes for shells: sh with bash and zsh, the C shell, fish, PowerShell,
and Windows batch files."""

from __future__ import annotations

from dataclasses import replace

from rig.modes import ProgMode
from rig.modes.lang import HASH, words

# A variable being used, as a shell writes it.
_VARIABLE = (r"\$\{[^}\n]*\}|\$[A-Za-z_]\w*|\$[#?@*!$0-9-]", "constant")


class ShellMode(ProgMode):
    """Major mode for shell scripts: sh, bash, zsh and their like."""

    name = "shell"
    label = "Shell"
    patterns = [
        "*.sh", "*.bash", "*.zsh", "*.ksh", "*.command", ".bashrc", ".bash_profile",
        ".bash_login", ".bash_logout", ".bash_aliases", ".profile", ".zshrc", ".zshenv",
        ".zprofile", ".zlogin", ".zlogout", ".kshrc", "PKGBUILD", "APKBUILD", "*.ebuild",
    ]  # fmt: skip
    interpreters = ["sh", "bash", "zsh", "ksh", "dash", "ash", "mksh"]
    defaults = {"tab_width": 2}
    grammar = "bash"  # which reads the other shells' scripts well enough
    # A `#` is a comment only where a word could begin: not in `$#` or `a#b`.
    syntax = replace(
        HASH,
        quotes=('"', "'", "`"),
        raw_quotes=("'",),
        spaced_comments=True,
        symbol_chars="-",
        escape_in_code=True,
    )
    keywords = words(
        "if then else elif fi for while until do done case esac in function select time coproc"
    )
    builtins = words(
        "alias bg bind break builtin cd command continue declare dirs echo enable eval exec",
        "exit export fg getopts hash help history jobs kill let local popd printf pushd pwd",
        "read readonly return set shift shopt source test trap type typeset ulimit umask",
        "unalias unset wait",
    )
    constants = words("true false")
    rules = (
        _VARIABLE,
        (
            r"^\s*(?:function\s+)?([A-Za-z_][\w-]*)\s*\(\)",
            {1: "function"},
        ),  # a function being defined
        (
            r"^\s*(?:export\s+|local\s+|readonly\s+)?([A-Za-z_]\w*)(?=\+?=)",
            {1: "type"},
        ),  # a variable being set
    )


class CshMode(ProgMode):
    """Major mode for the C shell and tcsh."""

    name = "csh"
    label = "C Shell"
    patterns = ["*.csh", "*.tcsh", ".cshrc", ".tcshrc", ".login", ".logout"]
    interpreters = ["csh", "tcsh"]
    syntax = replace(HASH, quotes=('"', "'", "`"), raw_quotes=("'",), spaced_comments=True)
    keywords = words(
        "if then else endif foreach end while switch case breaksw default endsw goto break",
        "continue repeat onintr",
    )
    builtins = words(
        "alias bg cd chdir echo eval exec exit fg glob hashstat history jobs kill limit login",
        "logout nice nohup notify popd pushd rehash set setenv shift source stop suspend time",
        "umask unalias unhash unlimit unset unsetenv wait",
    )
    rules = (_VARIABLE,)


class FishMode(ProgMode):
    """Major mode for the fish shell."""

    name = "fish"
    grammar = "fish"
    label = "Fish"
    patterns = ["*.fish"]
    interpreters = ["fish"]
    syntax = replace(HASH, spaced_comments=True, symbol_chars="-")  # fish escapes \' in '...'
    keywords = words(
        "function end if else switch case for in while begin and or not return break continue"
    )
    builtins = words(
        "abbr alias argparse bind builtin cd command commandline complete contains count echo",
        "emit eval exec exit fish_add_path functions math printf read set set_color source",
        "status string test type",
    )
    constants = words("true false")
    definers = {"function": "function"}
    rules = (_VARIABLE,)


class PowerShellMode(ProgMode):
    """Major mode for PowerShell."""

    name = "powershell"
    grammar = "powershell"
    label = "PowerShell"
    patterns = ["*.ps1", "*.psm1", "*.psd1"]
    interpreters = ["pwsh", "powershell"]
    syntax = replace(HASH, block_comment=("<#", "#>"), escape="`", raw_quotes=("'",))
    ignore_case = True
    keywords = words(
        "begin break catch class continue data define do dynamicparam else elseif end enum",
        "exit filter finally for foreach from function hidden if in param process return",
        "static switch throw trap try until using var while",
    )
    constants = words("$true $false $null")
    definers = {"function": "function", "filter": "function", "class": "type", "enum": "type"}
    rules = (
        (r"\$(?:\{[^}\n]*\}|[A-Za-z_][\w:]*|[$?^_])", "constant"),  # a variable
        (r"\b[A-Za-z]+-[A-Za-z][A-Za-z-]*\b", "function"),  # a command: Get-ChildItem
        (r"(?<![\w$])-[A-Za-z][A-Za-z]*\b", "type"),  # a parameter, or an operator: -Path, -eq
        (r"\[[A-Za-z_][\w.\[\]]*\]", "type"),  # a type: [string]
    )


class BatchMode(ProgMode):
    """Major mode for Windows batch files."""

    name = "batch"
    label = "Batch"
    patterns = ["*.bat", "*.cmd"]
    defaults = {"auto_indent": False}
    syntax = replace(ProgMode.syntax, quotes=('"',), escape=None)
    ignore_case = True
    keywords = words(
        "call cd chdir cls copy del dir do echo else endlocal equ errorlevel exist exit for geq",
        "goto gtr if in leq lss md mkdir move neq not pause popd pushd rd ren rmdir set",
        "setlocal shift start title type defined",
    )
    rules = (
        (r"^\s*@?(?:[Rr][Ee][Mm]\b.*|::.*)", "comment"),
        (r"^\s*:[\w.-]+", "function"),  # a label
        (r"%[A-Za-z_][\w]*%|%%?~?[A-Za-z0-9*]|![A-Za-z_]\w*!", "constant"),  # a variable
    )

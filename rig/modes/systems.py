"""Modes for systems languages, and for those of the JVM, .NET and Apple's
platforms: C, C++, Rust, Go, Zig, assembly; Java, Kotlin, Scala, C#, F#;
Swift, Objective-C."""

from __future__ import annotations

from dataclasses import replace

from rig.keymap import Keymap
from rig.modes import ProgMode
from rig.modes.lang import C_LIKE, words

_C_KEYWORDS = words(
    "auto break case const continue default do else enum extern for goto if inline register",
    "restrict return sizeof static struct switch typedef union volatile while",
    "_Alignas _Alignof _Atomic _Generic _Noreturn _Static_assert _Thread_local",
)
_C_TYPES = words(
    "void char short int long float double signed unsigned bool _Bool size_t ssize_t ptrdiff_t",
    "int8_t int16_t int32_t int64_t uint8_t uint16_t uint32_t uint64_t intptr_t uintptr_t",
    "wchar_t char16_t char32_t FILE va_list",
)
# A line for the preprocessor: `#include`, `#define`, and what follows `#include`.
_PREPROCESSOR = (
    (r"^\s*(#\s*include)\s*(<[^>\n]*>)", {1: "decorator", 2: "string"}),
    (r"^\s*#\s*[A-Za-z_]+", "decorator"),
)


class CMode(ProgMode):
    """Major mode for C."""

    name = "c"
    label = "C"
    patterns = ["*.c", "*.h"]
    grammar = "c"
    syntax = C_LIKE
    keywords = _C_KEYWORDS
    types = _C_TYPES
    constants = words("NULL true false TRUE FALSE EOF stdin stdout stderr")
    definers = {"struct": "type", "union": "type", "enum": "type"}
    calls = True
    capital_constants = True
    rules = _PREPROCESSOR


class CppMode(CMode):
    """Major mode for C++."""

    name = "cpp"
    label = "C++"
    grammar = "cpp"
    patterns = [
        "*.cpp",
        "*.cc",
        "*.cxx",
        "*.c++",
        "*.hpp",
        "*.hh",
        "*.hxx",
        "*.h++",
        "*.ipp",
        "*.inl",
        "*.tpp",
    ]
    keywords = _C_KEYWORDS | words(
        "alignas alignof and and_eq asm bitand bitor catch class compl concept const_cast",
        "consteval constexpr constinit co_await co_return co_yield decltype delete",
        "dynamic_cast explicit export final friend import module mutable namespace new",
        "noexcept not not_eq operator or or_eq override private protected public",
        "reinterpret_cast requires static_assert static_cast template this throw try typeid",
        "typename using virtual xor xor_eq",
    )
    types = _C_TYPES | words(
        "string wstring string_view vector map set array optional unique_ptr shared_ptr"
    )
    constants = CMode.constants | words("nullptr")
    definers = {**CMode.definers, "class": "type", "namespace": "type"}
    capital_types = True


class ObjCMode(CMode):
    """Major mode for Objective-C."""

    name = "objc"
    label = "Objective-C"
    grammar = "objc"
    patterns = ["*.m", "*.mm"]
    keywords = _C_KEYWORDS | words("self super in out inout bycopy byref oneway")
    types = _C_TYPES | words("id Class SEL IMP BOOL NSInteger NSUInteger CGFloat instancetype")
    constants = CMode.constants | words("nil Nil YES NO")
    capital_types = True
    rules = (
        (r"@(\"(?:[^\"\\]|\\.)*\")", {1: "string"}),  # @"a string object"
        (r"@[A-Za-z_]+", "keyword"),  # @interface, @property, @end
        *_PREPROCESSOR,
    )


class RustMode(ProgMode):
    """Major mode for Rust."""

    name = "rust"
    grammar = "rust"
    label = "Rust"
    patterns = ["*.rs"]
    # A quote alone is a lifetime (`'a`) more often than a character: only
    # double quotes make strings.
    syntax = replace(
        C_LIKE,
        nested_comments=True,
        quotes=('"',),
        auto_pairs=(("(", ")"), ("[", "]"), ("{", "}"), ('"', '"')),
    )
    keywords = words(
        "as async await break const continue crate dyn else enum extern fn for if impl in let",
        "loop match mod move mut pub ref return static struct super trait type union unsafe use",
        "where while macro_rules",
    )
    types = words(
        "bool char str u8 u16 u32 u64 u128 usize i8 i16 i32 i64 i128 isize f32 f64",
        "String Vec Option Result Box Rc Arc Self",
    )
    constants = words("true false self None Some Ok Err")
    definers = {
        "fn": "function",
        "struct": "type",
        "enum": "type",
        "trait": "type",
        "mod": "type",
        "type": "type",
    }
    calls = True
    capital_types = True
    capital_constants = True
    rules = (
        (r"#!?\[[^\]]*\]", "decorator"),  # #[derive(Debug)]
        (r"\b[a-z_]\w*!", "function"),  # a macro: println!
        (r"'[a-z_]\w*\b(?!')", "decorator"),  # a lifetime
        (r"'(?:[^'\\]|\\.[^']*)'", "string"),  # a character
    )


class GoMode(ProgMode):
    """Major mode for Go."""

    name = "go"
    label = "Go"
    grammar = "go"
    patterns = ["*.go"]
    defaults = {"indent_with_tabs": True, "tab_width": 4}
    # Between backticks a backslash is a backslash.
    syntax = replace(C_LIKE, quotes=('"', "'", "`"), multiline_quotes=("`",), raw_quotes=("`",))
    keywords = words(
        "break case chan const continue default defer else fallthrough for func go goto if",
        "import interface map package range return select struct switch type var",
    )
    types = words(
        "bool byte rune string error any int int8 int16 int32 int64 uint uint8 uint16 uint32",
        "uint64 uintptr float32 float64 complex64 complex128",
    )
    constants = words("true false nil iota")
    builtins = words(
        "append cap close complex copy delete imag len make new panic print println real recover"
    )
    definers = {"func": "function", "type": "type", "package": "type"}
    calls = True


class GoModMode(GoMode):
    """Major mode for `go.mod` and `go.work`, which are not Go: a few words
    of their own, and no grammar of Go's."""

    name = "go-mod"
    label = "Go Module"
    patterns = ["go.mod", "go.work"]
    grammar = None
    keywords = words("module go toolchain require replace exclude retract use godebug")
    types = frozenset()
    builtins = frozenset()
    constants = frozenset()
    definers = {}
    calls = False
    numbers = False  # the digits of a version are not numbers


class ZigMode(ProgMode):
    """Major mode for Zig."""

    name = "zig"
    grammar = "zig"
    label = "Zig"
    patterns = ["*.zig", "*.zon"]
    syntax = replace(C_LIKE, block_comment=None)
    keywords = words(
        "addrspace align allowzero and anyframe anytype asm async await break callconv catch",
        "comptime const continue defer else enum errdefer error export extern fn for if inline",
        "noalias nosuspend opaque or orelse packed pub resume return linksection struct suspend",
        "switch test threadlocal try union unreachable usingnamespace var volatile while",
    )
    types = words(
        "bool void noreturn type anyerror anyopaque comptime_int comptime_float usize isize",
        "u8 u16 u32 u64 u128 i8 i16 i32 i64 i128 f16 f32 f64 f80 f128 c_int c_uint c_char",
    )
    constants = words("true false null undefined")
    definers = {"fn": "function"}
    calls = True
    capital_types = True
    rules = ((r"@[A-Za-z_]\w*", "function"),)  # a builtin: @import


class AsmMode(ProgMode):
    """Major mode for assembly language."""

    name = "asm"
    grammar = "asm"
    label = "Assembly"
    keymap = Keymap("asm")
    patterns = ["*.s", "*.S", "*.asm", "*.nasm"]
    defaults = {"indent_with_tabs": True, "auto_indent": False}
    syntax = replace(
        ProgMode.syntax, line_comment=";", more_line_comments=("#", "//"),
        block_comment=("/*", "*/"), word_chars="_.$",
    )  # fmt: skip
    rules = (
        (r"^\s*([A-Za-z_.$][\w.$]*):", {1: "function"}),  # a label
        (r"(?<![\w.])\.[A-Za-z_]\w*", "decorator"),  # a directive: .text, .globl
        (r"%[A-Za-z]\w*", "constant"),  # a register, as AT&T writes it
        (r"\$-?\w+", "number"),  # an immediate value
        (r"^\s*([A-Za-z][\w.]*)(?=\s|$)", {1: "keyword"}),  # the instruction
    )


# -- the JVM ---------------------------------------------------------------------------------


class JavaMode(ProgMode):
    """Major mode for Java."""

    name = "java"
    grammar = "java"
    label = "Java"
    patterns = ["*.java"]
    syntax = replace(C_LIKE, quotes=('"""', '"', "'"))
    keywords = words(
        "abstract assert break case catch class const continue default do else enum exports",
        "extends final finally for goto if implements import instanceof interface module native",
        "new non-sealed package permits private protected public record requires return sealed",
        "static strictfp super switch synchronized this throw throws transient try var volatile",
        "while yield",
    )
    types = words("boolean byte char double float int long short void")
    constants = words("true false null")
    definers = {"class": "type", "interface": "type", "enum": "type", "record": "type"}
    calls = True
    capital_types = True
    capital_constants = True
    decorator = "@"


class KotlinMode(ProgMode):
    """Major mode for Kotlin."""

    name = "kotlin"
    grammar = "kotlin"
    label = "Kotlin"
    patterns = ["*.kt", "*.kts"]
    syntax = replace(C_LIKE, nested_comments=True, quotes=('"""', '"', "'"))
    keywords = words(
        "abstract actual annotation as break by catch class companion const constructor",
        "continue crossinline data do else enum expect external final finally for fun get if",
        "import in infix init inline inner interface internal is lateinit noinline object open",
        "operator out override package private protected public reified return sealed set",
        "super suspend tailrec this throw try typealias val var vararg when where while",
    )
    types = words(
        "Any Unit Nothing Boolean Byte Char Double Float Int Long Short String Array List Map Set"
    )
    constants = words("true false null it")
    definers = {
        "fun": "function",
        "class": "type",
        "interface": "type",
        "object": "type",
        "typealias": "type",
    }
    calls = True
    capital_types = True
    decorator = "@"


class ScalaMode(ProgMode):
    """Major mode for Scala."""

    name = "scala"
    grammar = "scala"
    label = "Scala"
    patterns = ["*.scala", "*.sc", "*.sbt"]
    syntax = replace(C_LIKE, nested_comments=True, quotes=('"""', '"', "'"))
    keywords = words(
        "abstract case catch class def derives do else end enum export extends extension final",
        "finally for forSome given if implicit import inline lazy match new object opaque open",
        "override package private protected return sealed super then this throw trait",
        "transparent try type using val var while with yield",
    )
    types = words(
        "Any AnyRef AnyVal Unit Nothing Boolean Byte Char Double Float Int Long Short String"
    )
    constants = words("true false null None Nil")
    definers = {
        "def": "function",
        "class": "type",
        "trait": "type",
        "object": "type",
        "enum": "type",
        "type": "type",
    }
    calls = True
    capital_types = True
    decorator = "@"


# -- .NET -------------------------------------------------------------------------------------


class CSharpMode(ProgMode):
    """Major mode for C#."""

    name = "csharp"
    grammar = "c_sharp"
    label = "C#"
    patterns = ["*.cs", "*.csx"]
    syntax = replace(C_LIKE, quotes=('"""', '"', "'"))
    keywords = words(
        "abstract as async await base break case catch checked class const continue default",
        "delegate do else enum event explicit extern finally fixed for foreach get goto if",
        "implicit in init interface internal is lock namespace new operator out override params",
        "partial private protected public readonly record ref required return sealed set sizeof",
        "stackalloc static struct switch this throw try typeof unchecked unsafe using var",
        "virtual volatile when where while with yield",
    )
    types = words(
        "bool byte char decimal double dynamic float int long nint nuint object sbyte short",
        "string uint ulong ushort void",
    )
    constants = words("true false null")
    definers = {
        "class": "type", "interface": "type", "struct": "type", "enum": "type", "record": "type",
        "namespace": "type",
    }  # fmt: skip
    calls = True
    capital_types = True
    rules = (
        (r"^\s*#\s*[A-Za-z]+", "decorator"),  # #region, #if
        (
            r"^\s*\[[A-Za-z_][\w.]*(?:\([^)]*\))?\]",
            "decorator",
        ),  # an attribute on a line of its own
    )


class FSharpMode(ProgMode):
    """Major mode for F#."""

    name = "fsharp"
    label = "F#"
    patterns = ["*.fs", "*.fsi", "*.fsx"]
    syntax = replace(
        C_LIKE,
        block_comment=("(*", "*)"),
        nested_comments=True,
        quotes=('"""', '"'),
        word_chars="_'",
    )
    keywords = words(
        "abstract and as assert base begin class default delegate do done downcast downto elif",
        "else end exception extern finally for fun function global if in inherit inline",
        "interface internal lazy let match member module mutable namespace new not of open or",
        "override private public rec return select static struct then to try type upcast use",
        "val void when while with yield",
    )
    types = words(
        "bool byte char decimal double float int int64 obj string unit list option seq array"
    )
    constants = words("true false null None Some")
    definers = {
        "let": "function",
        "type": "type",
        "module": "type",
        "namespace": "type",
        "member": "function",
    }
    capital_types = True
    rules = ((r"^\s*\[<[^>]*>\]", "decorator"),)  # an attribute


# -- Apple ------------------------------------------------------------------------------------


class SwiftMode(ProgMode):
    """Major mode for Swift."""

    name = "swift"
    grammar = "swift"
    label = "Swift"
    patterns = ["*.swift"]
    interpreters = ["swift"]
    syntax = replace(C_LIKE, nested_comments=True, quotes=('"""', '"'))
    keywords = words(
        "actor any as associatedtype async await break case catch class continue convenience",
        "default defer deinit didSet do dynamic else enum extension fallthrough fileprivate final",
        "for func get guard if import in indirect infix init inout internal is lazy let mutating",
        "nonisolated nonmutating open operator optional override postfix precedencegroup prefix",
        "private protocol public repeat required rethrows return set some static struct",
        "subscript super switch throw throws try typealias unowned var weak where while willSet",
    )
    types = words(
        "Any AnyObject Bool Character Double Float Int Int8 Int16 Int32 Int64 UInt UInt8",
        "String Void Never Array Dictionary Set Optional Result",
    )
    constants = words("true false nil self Self")
    definers = {
        "func": "function", "class": "type", "struct": "type", "enum": "type", "protocol": "type",
        "extension": "type", "actor": "type", "typealias": "type",
    }  # fmt: skip
    calls = True
    capital_types = True
    rules = (
        (r"^\s*#[A-Za-z]+", "decorator"),  # #if, #available
        (r"@[A-Za-z_]\w*", "decorator"),  # @MainActor, anywhere on a line
    )


# Columns are set by hand with tabs: the key puts one in, and does not indent.
assert AsmMode.keymap is not None
AsmMode.keymap.bind("<tab>", "self_insert_tab")

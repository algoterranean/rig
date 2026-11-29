; Highlighting for Zig, written for Rig.
; Capture names are the editor's fixed vocabulary; each is also a face name.
; A later pattern wins over an earlier one for the same text.

(comment) @comment

[(string) (multiline_string) (character)] @string
(escape_sequence) @constant

[(integer) (float)] @number

(boolean) @constant
["null" "undefined"] @constant

[
  "align" "and" "asm" "break" "catch" "comptime" "const" "continue" "defer"
  "else" "enum" "errdefer" "error" "export" "extern" "fn" "for" "if"
  "inline" "noalias" "opaque" "or" "orelse" "packed" "pub" "return"
  "struct" "switch" "test" "threadlocal" "try" "union" "unreachable"
  "var" "volatile" "while"
] @keyword

(builtin_type) @type
"type" @type

(function_declaration name: (identifier) @function)
(call_expression function: (identifier) @function)
(call_expression function: (field_expression member: (identifier) @function))

(builtin_identifier) @decorator

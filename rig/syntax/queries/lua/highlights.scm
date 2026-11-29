; Highlighting for Lua, written for Rig.
; Capture names are the editor's fixed vocabulary; each is also a face name.
; A later pattern wins over an earlier one for the same text.

(comment) @comment

(string) @string
(escape_sequence) @constant

(number) @number

[(nil) (true) (false)] @constant
(vararg_expression) @constant

[
  "and" "do" "else" "elseif" "end" "for" "function" "goto" "if" "in"
  "local" "not" "or" "repeat" "return" "then" "until" "while"
] @keyword
(break_statement) @keyword

(function_declaration name: (identifier) @function)
(function_declaration name: (dot_index_expression field: (identifier) @function))
(function_declaration name: (method_index_expression method: (identifier) @function))
(function_call name: (identifier) @function)
(function_call name: (dot_index_expression field: (identifier) @function))
(function_call name: (method_index_expression method: (identifier) @function))

(attribute) @decorator
(label_statement) @decorator

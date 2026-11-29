; Highlighting for fish, written for Rig.
; Capture names are the editor's fixed vocabulary; each is also a face name.
; A later pattern wins over an earlier one for the same text.

(comment) @comment

[(double_quote_string) (single_quote_string)] @string
(escape_sequence) @constant

[(integer) (float)] @number

[
  "and" "begin" "case" "else" "end" "for" "function" "if" "in" "not" "or"
  "return" "switch" "while"
] @keyword
[(break) (continue)] @keyword

(command name: (word) @function)
(function_definition name: (word) @function)

(variable_expansion) @constant
(command (word) @decorator (#match? @decorator "^-"))
(function_definition option: (word) @decorator)

; Highlighting for R, written for Rig.
; Capture names are the editor's fixed vocabulary; each is also a face name.
; A later pattern wins over an earlier one for the same text.

(comment) @comment

(string) @string
(escape_sequence) @constant

[(integer) (float) (complex)] @number

[(true) (false) (null) (na) (inf) (nan)] @constant
[(dots) (dot_dot_i)] @constant

["else" "for" "function" "if" "in" "repeat" "while"] @keyword
[(next) (break)] @keyword
(function_definition "\\" @keyword)

(call function: (identifier) @function)
(call function: (namespace_operator rhs: (identifier) @function))
(binary_operator lhs: (identifier) @function rhs: (function_definition))

(parameter name: (identifier) @decorator)
(argument name: (identifier) @decorator)

; Highlighting for Go, written for Rig.
; Capture names are the editor's fixed vocabulary; each is also a face name.
; A later pattern wins over an earlier one for the same text.

(comment) @comment

[(interpreted_string_literal) (raw_string_literal) (rune_literal)] @string

[(int_literal) (float_literal) (imaginary_literal)] @number

[(true) (false) (nil) (iota)] @constant

[
  "break" "case" "chan" "const" "continue" "default" "defer" "else"
  "fallthrough" "for" "func" "go" "goto" "if" "import" "interface" "map"
  "package" "range" "return" "select" "struct" "switch" "type" "var"
] @keyword

(type_identifier) @type
(package_clause (package_identifier) @type)

(function_declaration name: (identifier) @function)
(method_declaration name: (field_identifier) @function)
(call_expression function: (identifier) @function)
(call_expression
  function: (selector_expression field: (field_identifier) @function))

; Highlighting for Swift, written for Rig.
; Capture names are the editor's fixed vocabulary; each is also a face name.
; A later pattern wins over an earlier one for the same text.

[(comment) (multiline_comment)] @comment

[(line_string_literal) (multi_line_string_literal) (raw_string_literal) (regex_literal)] @string
(str_escaped_char) @constant
; What is computed inside a string is code again.
(interpolated_expression) @embedded

[(integer_literal) (hex_literal) (bin_literal) (oct_literal) (real_literal)] @number

[(boolean_literal) (nil_literal)] @constant
[(self_expression) (super_expression)] @constant

[
  "actor" "any" "as" "async" "await" "break" "case" "class"
  "continue" "deinit" "do" "enum" "extension"
  "fallthrough" "for" "func" "guard" "if" "import" "in" "init" "is" "let"
  "macro" "protocol" "repeat" "return" "some" "struct" "subscript" "switch"
  "try" "typealias" "var" "while" "get" "set"
  "willSet" "didSet" "indirect" "nonisolated" "override" "convenience"
  "required"
] @keyword
[
  (visibility_modifier) (inheritance_modifier) (property_modifier)
  (member_modifier) (function_modifier) (mutation_modifier)
  (ownership_modifier) (parameter_modifier) (try_operator) (else)
  (value_binding_pattern) (catch_keyword) (default_keyword) (throw_keyword)
  (throws) (where_keyword)
] @keyword

(type_identifier) @type

(function_declaration name: (simple_identifier) @function)
(call_expression (simple_identifier) @function)
(call_expression (navigation_expression (navigation_suffix (simple_identifier) @function)))

(attribute) @decorator
["#if" "#else" "#elseif" "#endif"] @decorator

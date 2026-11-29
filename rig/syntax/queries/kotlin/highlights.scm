; Highlighting for Kotlin, written for Rig.
; Capture names are the editor's fixed vocabulary; each is also a face name.
; A later pattern wins over an earlier one for the same text.

[(line_comment) (multiline_comment)] @comment

[(string_literal) (character_literal)] @string
(character_escape_seq) @constant
; What is computed inside a string is code again.
(interpolated_expression) @embedded
(interpolated_identifier) @constant

[(integer_literal) (hex_literal) (bin_literal) (real_literal) (long_literal) (unsigned_literal)] @number

(boolean_literal) @constant
"null" @constant
[(this_expression) (super_expression)] @constant

[
  "as" "break" "by" "catch" "class" "companion" "constructor" "continue"
  "do" "else" "enum" "finally" "for" "fun" "if" "import" "in" "init"
  "interface" "is" "object" "package" "return" "throw" "try" "typealias"
  "val" "var" "when" "where" "while"
] @keyword
[
  (visibility_modifier) (inheritance_modifier) (member_modifier)
  (class_modifier) (function_modifier) (property_modifier)
  (parameter_modifier) (platform_modifier) (variance_modifier)
  (reification_modifier)
] @keyword

(type_identifier) @type

(function_declaration (simple_identifier) @function)
(call_expression (simple_identifier) @function)
(call_expression (navigation_expression (navigation_suffix (simple_identifier) @function)))

(annotation) @decorator
(label) @decorator

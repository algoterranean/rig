; Highlighting for Scala, written for Rig.
; Capture names are the editor's fixed vocabulary; each is also a face name.
; A later pattern wins over an earlier one for the same text.

[(comment) (block_comment)] @comment

[(string) (interpolated_string_expression) (character_literal)] @string
; What is computed inside a string is code again.
(interpolation) @embedded

[(integer_literal) (floating_point_literal)] @number

[(boolean_literal) (null_literal)] @constant

[
  "abstract" "case" "catch" "class" "def" "do" "else" "enum" "extends"
  "extension" "final" "finally" "for" "given" "if" "implicit" "import"
  "lazy" "match" "new" "object" "override" "package" "private" "protected"
  "return" "sealed" "then" "throw" "trait" "try" "type" "using" "val" "var"
  "while" "with" "yield"
] @keyword

(type_identifier) @type
(class_definition name: (identifier) @type)
(object_definition name: (identifier) @type)
(trait_definition name: (identifier) @type)

(function_definition name: (identifier) @function)
(function_declaration name: (identifier) @function)
(call_expression function: (identifier) @function)
(call_expression function: (field_expression field: (identifier) @function))

(annotation) @decorator

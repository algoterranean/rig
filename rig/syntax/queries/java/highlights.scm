; Highlighting for Java, written for Rig.
; Capture names are the editor's fixed vocabulary; each is also a face name.
; A later pattern wins over an earlier one for the same text.

[(line_comment) (block_comment)] @comment

[(string_literal) (character_literal)] @string
(escape_sequence) @constant

[
  (decimal_integer_literal) (hex_integer_literal) (octal_integer_literal)
  (binary_integer_literal) (decimal_floating_point_literal)
  (hex_floating_point_literal)
] @number

[(true) (false) (null_literal)] @constant
[(this) (super)] @constant

[
  "abstract" "assert" "break" "case" "catch" "class" "continue" "default"
  "do" "else" "enum" "exports" "extends" "final" "finally" "for" "if"
  "implements" "import" "instanceof" "interface" "module" "native" "new"
  "non-sealed" "open" "opens" "package" "permits" "private" "protected"
  "provides" "public" "record" "requires" "return" "sealed" "static"
  "strictfp" "switch" "synchronized" "throw" "throws" "to" "transient"
  "transitive" "try" "uses" "volatile" "when" "while" "with" "yield"
] @keyword

[
  (type_identifier) (integral_type) (floating_point_type) (boolean_type)
  (void_type)
] @type

(class_declaration name: (identifier) @type)
(interface_declaration name: (identifier) @type)
(enum_declaration name: (identifier) @type)
(record_declaration name: (identifier) @type)

(method_declaration name: (identifier) @function)
(constructor_declaration name: (identifier) @function)
(method_invocation name: (identifier) @function)

(annotation) @decorator
(marker_annotation) @decorator

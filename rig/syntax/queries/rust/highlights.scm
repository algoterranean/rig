; Highlighting for Rust, written for Rig.
; Capture names are the editor's fixed vocabulary; each is also a face name.
; A later pattern wins over an earlier one for the same text.

[(line_comment) (block_comment)] @comment

[(string_literal) (raw_string_literal) (char_literal)] @string
(escape_sequence) @constant

[(integer_literal) (float_literal)] @number

(boolean_literal) @constant
[(self) (crate) (super)] @constant

[
  "as" "async" "await" "break" "const" "continue" "dyn" "else" "enum" "extern"
  "fn" "for" "if" "impl" "in" "let" "loop" "match" "mod" "move" "pub" "ref"
  "return" "static" "struct" "trait" "type" "union" "unsafe" "use" "where"
  "while"
] @keyword
(mutable_specifier) @keyword

[(type_identifier) (primitive_type)] @type

(function_item name: (identifier) @function)
(function_signature_item name: (identifier) @function)
(call_expression function: (identifier) @function)
(call_expression function: (field_expression field: (field_identifier) @function))
(call_expression function: (scoped_identifier name: (identifier) @function))
(macro_invocation macro: (identifier) @function)
(macro_invocation "!" @function)

(attribute_item) @decorator
(inner_attribute_item) @decorator
(lifetime) @decorator

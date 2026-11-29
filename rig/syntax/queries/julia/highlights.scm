; Highlighting for Julia, written for Rig.
; Capture names are the editor's fixed vocabulary; each is also a face name.
; A later pattern wins over an earlier one for the same text.

[(line_comment) (block_comment)] @comment

[(string_literal) (command_literal) (prefixed_string_literal) (character_literal)] @string
(escape_sequence) @constant
; What is computed inside a string is code again.
(string_interpolation) @embedded

[(integer_literal) (float_literal)] @number

(boolean_literal) @constant
(quote_expression) @constant

[
  "abstract" "baremodule" "begin" "catch" "const" "do"
  "else" "elseif" "end" "export" "finally" "for" "function" "global" "if"
  "import" "let" "local" "macro" "module" "mutable" "primitive"
  "quote" "return" "struct" "try" "type" "using" "where" "while"
] @keyword
[(break_statement) (continue_statement)] @keyword

(type_head (identifier) @type)
(type_head (binary_expression (identifier) @type))
(typed_expression (identifier) @type .)
(parametrized_type_expression (identifier) @type)
(curly_expression (identifier) @type)

(signature (call_expression (identifier) @function))
(call_expression . (identifier) @function)
(assignment . (call_expression . (identifier) @function))

(macro_identifier) @decorator

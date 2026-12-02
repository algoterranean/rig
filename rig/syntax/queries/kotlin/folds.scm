; What can be folded in Kotlin, written for Rig (ENGINE 5.9).
; A node captured as @fold that covers more than one line folds from its
; first line to its last; a closing bracket that begins the last line stays
; on show.

[
  (function_body) (class_body) (enum_class_body) (control_structure_body)
  (lambda_literal) (when_expression) (try_expression) (catch_block)
  (finally_block)
  (value_arguments) (function_value_parameters) (primary_constructor)
  (multiline_comment) (string_literal)
] @fold

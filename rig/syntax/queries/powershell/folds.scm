; What can be folded in PowerShell, written for Rig (ENGINE 5.9).
; A node captured as @fold that covers more than one line folds from its
; first line to its last; a closing bracket that begins the last line stays
; on show.  Every branch of an `if`, `try` or `switch` has its own
; `statement_block`, so each folds down to the `}` of its own.

[
  (statement_block) (script_block_expression) (switch_body)
  (function_statement) (class_statement) (enum_statement) (class_method_definition)
  (param_block) (hash_literal_expression) (array_expression)
  (expandable_here_string_literal) (verbatim_here_string_characters) (comment)
] @fold

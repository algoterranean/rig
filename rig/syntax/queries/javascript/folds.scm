; What can be folded in JavaScript, written for Rig (ENGINE 5.9).
; A node captured as @fold that covers more than one line folds from its
; first line to its last; a closing bracket that begins the last line stays
; on show.

[
  (statement_block) (class_body) (switch_body) (switch_case) (switch_default)
  (object) (array) (object_pattern) (array_pattern) (named_imports) (export_clause)
  (arguments) (formal_parameters)
  (template_string)
  (comment)
] @fold

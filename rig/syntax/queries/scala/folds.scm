; What can be folded in Scala, written for Rig (ENGINE 5.9).
; A node captured as @fold that covers more than one line folds from its
; first line to its last; a closing bracket that begins the last line stays
; on show.

[
  (template_body) (enum_body) (block) (case_block) (indented_block)
  (indented_cases) (with_template_body)
  (arguments) (parameters) (class_parameters) (tuple_expression)
  (block_comment) (string)
] @fold

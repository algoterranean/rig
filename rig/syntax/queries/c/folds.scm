; What can be folded in C, written for Rig (ENGINE 5.9).
; A node captured as @fold that covers more than one line folds from its
; first line to its last; a closing bracket that begins the last line stays
; on show.

[
  (compound_statement) (field_declaration_list) (enumerator_list)
  (initializer_list)
  (argument_list) (parameter_list)
  (comment)
] @fold

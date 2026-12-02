; What can be folded in C#, written for Rig (ENGINE 5.9).
; A node captured as @fold that covers more than one line folds from its
; first line to its last; a closing bracket that begins the last line stays
; on show.

[
  (block) (declaration_list) (enum_member_declaration_list)
  (switch_body) (accessor_list) (initializer_expression)
  (anonymous_object_creation_expression)
  (argument_list) (parameter_list) (array_rank_specifier)
  (comment)
] @fold

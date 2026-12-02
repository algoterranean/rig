; What can be folded in Zig, written for Rig (ENGINE 5.9).
; A node captured as @fold that covers more than one line folds from its
; first line to its last; a closing bracket that begins the last line stays
; on show.

[
  (block) (struct_declaration) (enum_declaration) (union_declaration)
  (opaque_declaration) (error_set_declaration) (switch_expression)
  (initializer_list) (arguments) (parameters)
] @fold

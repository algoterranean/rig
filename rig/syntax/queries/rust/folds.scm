; What can be folded in Rust, written for Rig (ENGINE 5.9).
; A node captured as @fold that covers more than one line folds from its
; first line to its last; a closing bracket that begins the last line stays
; on show.

[
  (block) (declaration_list) (field_declaration_list) (enum_variant_list)
  (match_block) (use_list) (field_initializer_list)
  (arguments) (parameters) (array_expression) (tuple_expression) (token_tree)
  (block_comment)
] @fold

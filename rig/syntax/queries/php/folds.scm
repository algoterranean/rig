; What can be folded in PHP, written for Rig (ENGINE 5.9).
; A node captured as @fold that covers more than one line folds from its
; first line to its last; a closing brace that begins the last line stays
; on show.

[
  (compound_statement) (declaration_list) (enum_declaration_list)
  (switch_block) (match_block)
  (arguments) (formal_parameters) (array_creation_expression)
  (heredoc) (nowdoc) (comment)
] @fold

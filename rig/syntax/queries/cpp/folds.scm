; What can be folded in C++, written for Rig (ENGINE 5.9).
; A node captured as @fold that covers more than one line folds from its
; first line to its last; a closing bracket that begins the last line stays
; on show.

[
  (compound_statement) (declaration_list) (field_declaration_list)
  (enumerator_list) (initializer_list) (lambda_capture_specifier)
  (argument_list) (parameter_list) (template_argument_list)
  (template_parameter_list)
  (comment)
] @fold

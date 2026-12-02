; What can be folded in Go, written for Rig (ENGINE 5.9).
; A node captured as @fold that covers more than one line folds from its
; first line to its last; a closing bracket that begins the last line stays
; on show.

[
  (block) (field_declaration_list) (interface_type) (literal_value)
  (expression_switch_statement) (type_switch_statement) (select_statement)
  (expression_case) (default_case) (type_case) (communication_case)
  (import_spec_list) (var_spec_list)
  (argument_list) (parameter_list) (type_parameter_list)
  (raw_string_literal)
  (comment)
] @fold

; A group of constants or types in parentheses.
(const_declaration "(") @fold
(type_declaration "(") @fold

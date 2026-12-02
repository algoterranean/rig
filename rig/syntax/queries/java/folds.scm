; What can be folded in Java, written for Rig (ENGINE 5.9).
; A node captured as @fold that covers more than one line folds from its
; first line to its last; a closing bracket that begins the last line stays
; on show.

[
  (block) (constructor_body) (class_body) (interface_body) (enum_body)
  (annotation_type_body) (switch_block) (array_initializer)
  (argument_list) (formal_parameters) (element_value_array_initializer)
  (block_comment) (string_literal)
] @fold

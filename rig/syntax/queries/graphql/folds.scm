; What can be folded in GraphQL, written for Rig (ENGINE 5.9).
; A node captured as @fold that covers more than one line folds from its
; first line to its last; a closing brace or parenthesis that begins the
; last line stays on show.

[
  (fields_definition) (enum_values_definition) (input_fields_definition)
  (selection_set)
  (arguments_definition) (arguments) (variable_definitions)
  (object_value) (list_value)
  (description) (string_value)
  (comment)
] @fold

; What can be folded in TSX, written for Rig (ENGINE 5.9).
; A node captured as @fold that covers more than one line folds from its
; first line to its last; a closing bracket that begins the last line stays
; on show.

[
  (statement_block) (class_body) (interface_body) (enum_body) (switch_body)
  (switch_case) (switch_default) (object_type)
  (object) (array) (object_pattern) (array_pattern) (named_imports) (export_clause)
  (arguments) (formal_parameters) (type_parameters) (type_arguments)
  (template_string) (parenthesized_expression)
  (jsx_opening_element) (jsx_self_closing_element) (jsx_expression)
  (comment)
] @fold

; An element folds down to its last child: the closing tag stays on show.
(jsx_element (_) @fold.end . close_tag: (jsx_closing_element)) @fold

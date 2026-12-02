; What can be folded in OCaml, written for Rig (ENGINE 5.9).
; A node captured as @fold that covers more than one line folds from its
; first line to its last.  `struct`, `sig` and `object` are captured as the
; nodes that end with the keyword, so that the `end` line stays on show; a
; `let` or a `type` has no closing token and folds to its last line.

[
  (structure) (signature) (object_expression)
  (value_definition) (method_definition)
  (match_expression) (match_case) (try_expression) (function_expression)
  (fun_expression) (let_expression) (else_clause)
  (for_expression) (while_expression)
  (record_declaration) (record_expression) (list_expression) (array_expression)
  (parenthesized_expression) (comment) (string)
] @fold

(type_definition (type_binding body: (variant_declaration))) @fold
; A conditional folds down to the end of its `then` branch, not past `else`.
(if_expression (then_clause) @fold.end) @fold

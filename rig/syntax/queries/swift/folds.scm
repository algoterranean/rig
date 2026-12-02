; What can be folded in Swift, written for Rig (ENGINE 5.9).
; A node captured as @fold that covers more than one line folds from its
; first line to its last; a closing bracket that begins the last line stays
; on show.  The branches of an `if` are not nodes, only the statements in
; them are, and a `statements` node runs on to the next `}`: so the range of
; each branch is made from the `if` or the `else` to the last statement.

[
  (function_body) (class_body) (enum_class_body) (protocol_body)
  (computed_property) (lambda_literal)
  (switch_statement) (for_statement) (while_statement)
  (repeat_while_statement) (do_statement) (guard_statement) (catch_block)
  (array_literal) (dictionary_literal) (tuple_expression)
  (value_arguments) (multiline_comment) (multi_line_string_literal)
] @fold

(if_statement condition: (_) . "{" . (statements (_) @fold.end .)) @fold
(if_statement (else) @fold . "{" . (statements (_) @fold.end .))

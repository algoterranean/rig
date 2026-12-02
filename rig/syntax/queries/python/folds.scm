; What can be folded in Python, written for Rig (ENGINE 5.9).
; A node captured as @fold that covers more than one line folds from its
; first line to its last.  Where the same match captures a @fold.end, the
; range ends with that node: an `if` folds down to its `else`, not past it.

[
  (function_definition) (class_definition)
  (elif_clause) (else_clause) (except_clause) (finally_clause) (case_clause)
  (with_statement) (match_statement)
  (argument_list) (parameters)
  (list) (dictionary) (set) (tuple)
  (list_comprehension) (dictionary_comprehension) (set_comprehension) (generator_expression)
  (parenthesized_expression)
  (import_from_statement)
  (string)
] @fold

(if_statement consequence: (block) @fold.end) @fold
(for_statement body: (block) @fold.end) @fold
(while_statement body: (block) @fold.end) @fold
(try_statement body: (block) @fold.end) @fold

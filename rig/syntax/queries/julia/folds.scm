; What can be folded in Julia, written for Rig (ENGINE 5.9).
; A node captured as @fold that covers more than one line folds from its
; first line to its last; the `end` that begins the last line stays on show.
; Where the same match captures a @fold.end, the range ends with that node:
; an `if` folds down to its `elseif` or `else`, and a `try` to its `catch`.

[
  (module_definition) (function_definition) (macro_definition)
  (struct_definition) (primitive_definition)
  (compound_statement) (let_statement) (quote_statement)
  (for_statement) (while_statement) (do_clause)
  (elseif_clause) (else_clause) (catch_clause) (finally_clause)
  (argument_list) (vector_expression) (matrix_expression) (tuple_expression)
  (string_literal) (command_literal) (block_comment)
] @fold

; The first block of an `if` is the one that follows its condition.
(if_statement condition: (_) . (block) @fold.end) @fold
(elseif_clause condition: (_) . (block) @fold.end) @fold
(try_statement . (block) @fold.end) @fold

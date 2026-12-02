; What can be folded in fish, written for Rig (ENGINE 5.9).
; A node captured as @fold that covers more than one line folds from its
; first line to its last; the `end` that begins the last line stays on show.
; Where the same match captures a @fold.end, the range ends with that node:
; an `if` folds down to its `else if` or `else`, not past it.

[
  (function_definition) (for_statement) (while_statement) (begin_statement)
  (switch_statement) (case_clause) (else_if_clause) (else_clause)
  (double_quote_string) (single_quote_string)
] @fold

; An `if` has no node for its body: the body is the statements before the
; first branch, and the last of them is the one that ends the range.  A
; query cannot say "not a branch", so the statements that can come last in
; a body are listed, and the match is made once for the branch that
; follows the body and once for the `end` that does when there is no branch.
(if_statement
  [
    (command) (pipe) (conditional_execution) (redirect_statement)
    (negated_statement) (function_definition) (return) (break) (continue)
    (switch_statement) (for_statement) (while_statement) (if_statement)
    (begin_statement) (comment)
  ] @fold.end
  . [(else_if_clause) (else_clause) "end"]) @fold

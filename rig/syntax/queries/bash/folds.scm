; What can be folded in shell, written for Rig (ENGINE 5.9).
; A node captured as @fold that covers more than one line folds from its
; first line to its last; the `}`, `done`, `esac` or `fi` that begins the last
; line stays on show.  Where the same match captures a @fold.end, the range
; ends with that node: an `if` folds down to its `elif` or `else`, not past it.

[
  (compound_statement) (subshell) (case_statement) (case_item)
  (elif_clause) (else_clause)
  (array) (string) (raw_string) (comment)
] @fold

; A loop folds down to its `done`.
(for_statement body: (do_group) @fold.end) @fold
(c_style_for_statement body: (do_group) @fold.end) @fold
(while_statement body: (do_group) @fold.end) @fold

; A here-document folds down to the line before its delimiter.
(heredoc_redirect (heredoc_body) @fold.end) @fold

; An `if` has no node for its body: the body is the commands before the first
; branch, and the last of them is the one that ends the range.  A query cannot
; say "not a branch", so the commands that can come last in a body are
; listed, and the match is made once for the branch that follows the body and
; once for the `fi` that does when there is no branch.
(if_statement
  [
    (command) (pipeline) (list) (redirected_statement) (variable_assignment)
    (variable_assignments) (declaration_command) (unset_command) (test_command)
    (negated_command) (subshell) (compound_statement) (function_definition)
    (if_statement) (for_statement) (c_style_for_statement) (while_statement)
    (case_statement) (comment)
  ] @fold.end
  . [(elif_clause) (else_clause) "fi"]) @fold

; What can be folded in R, written for Rig (ENGINE 5.9).
; A node captured as @fold that covers more than one line folds from its
; first line to its last; a closing bracket that begins the last line stays
; on show.  The `else` of an `if` is on the line of the `}` before it, so an
; `if` ends where its first block does.

[
  (braced_expression) (arguments) (parameters) (string) (comment)
] @fold

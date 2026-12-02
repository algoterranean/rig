; What can be folded in Scheme, written for Rig (ENGINE 5.9).
; A node captured as @fold that covers more than one line folds from its
; first line to its last.  Every list that covers more than one line can
; fold; a closing parenthesis that begins the last line stays on show.

[
  (list) (vector) (byte_vector)
  (block_comment) (string)
] @fold

; What can be folded in a diff, written for Rig (ENGINE 5.9).
; A node captured as @fold that covers more than one line folds from its
; first line to its last.  The grammar has a block for each file and a hunk
; for each `@@` header.

[
  (block) (hunk)
] @fold

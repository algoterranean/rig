; What can be folded in assembly, written for Rig (ENGINE 5.9).
; A node captured as @fold that covers more than one line folds from its
; first line to its last.  The grammar is flat: a label, its instructions and
; its directives are all children of the file, with no node for a routine, so
; there is nothing to fold but a block comment.

(block_comment) @fold

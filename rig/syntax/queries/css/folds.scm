; What can be folded in CSS, written for Rig (ENGINE 5.9).
; A node captured as @fold that covers more than one line folds from its
; first line to its last; a closing brace that begins the last line stays
; on show.

[
  (keyframe_block_list) (arguments) (declaration)
  (comment)
] @fold

; A rule set, an at-rule or a keyframe folds from its first line, where its
; selectors begin, and not from the line of the brace.
(_ (block) @fold.end) @fold

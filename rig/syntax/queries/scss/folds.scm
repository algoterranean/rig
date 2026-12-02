; What can be folded in SCSS, written for Rig (ENGINE 5.9).
; A node captured as @fold that covers more than one line folds from its
; first line to its last; a closing brace that begins the last line stays
; on show.

[
  (keyframe_block_list) (arguments) (parameters) (parenthesized_value) (declaration)
  (comment)
] @fold

; A rule set, a mixin, a function, an `@if`, an `@each` or an at-rule folds
; from its first line, and not from the line of the brace.  An `@if` ends
; with its own block: its `@else` is a fold of its own.
(_ (block) @fold.end) @fold

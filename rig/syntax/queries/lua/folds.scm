; What can be folded in Lua, written for Rig (ENGINE 5.9).
; A node captured as @fold that covers more than one line folds from its
; first line to its last; the `end` that begins the last line stays on
; show.  Where the same match captures a @fold.end, the range ends with
; that node: an `if` folds down to its `elseif` or `else`, not past it.

[
  (function_declaration) (function_definition)
  (for_statement) (while_statement) (do_statement)
  (else_statement)
  (table_constructor) (arguments) (parameters)
  (string) (comment)
] @fold

(if_statement consequence: (block) @fold.end) @fold
(elseif_statement consequence: (block) @fold.end) @fold
; A `repeat` ends with its `until` and a condition, so it ends at the body.
(repeat_statement body: (block) @fold.end) @fold

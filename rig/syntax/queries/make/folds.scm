; What can be folded in a Makefile, written for Rig (ENGINE 5.9).
; A node captured as @fold that covers more than one line folds from its
; first line to its last.  Where the same match captures a @fold.end, the
; range ends with that node: the grammar counts the blank lines after a
; rule, a conditional or an assignment as part of it, and these ranges leave
; them out.

; A `define` folds down to the line before its `endef`.
(define_directive value: (_) @fold.end) @fold

; A rule folds from its targets to its last recipe line, or to the `endif`
; of a conditional that ends it.
(rule (recipe (recipe_line) @fold.end .)) @fold
(rule (recipe (conditional "endif" @fold.end) .)) @fold

; A conditional folds down to the line before its `endif`; an `else` is a
; fold of its own.
(conditional (_) @fold.end . "endif") @fold
(else_directive) @fold

; A value that runs over several lines with a backslash.
(variable_assignment value: (_) @fold.end) @fold

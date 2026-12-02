; What can be folded in Common Lisp, written for Rig (ENGINE 5.9).
; A node captured as @fold that covers more than one line folds from its
; first line to its last.  Every list that covers more than one line can
; fold, and so can a `defun` (the grammar's own node for `defun`,
; `defmacro`, `defgeneric` and `defmethod`); a closing parenthesis that
; begins the last line stays on show.

[
  (list_lit) (defun) (vec_lit)
  (block_comment) (str_lit)
] @fold

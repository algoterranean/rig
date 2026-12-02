; What can be folded in Emacs Lisp, written for Rig (ENGINE 5.9).
; A node captured as @fold that covers more than one line folds from its
; first line to its last.  Every list that covers more than one line can
; fold, and so can the grammar's own nodes for a `defun`, a `defmacro` and
; the special forms (`if`, `let`, `defvar`...); a closing parenthesis that
; begins the last line stays on show.

[
  (list) (special_form) (function_definition) (macro_definition)
  (vector) (string)
] @fold

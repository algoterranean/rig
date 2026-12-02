; What can be folded in Haskell, written for Rig (ENGINE 5.9).
; A node captured as @fold that covers more than one line folds from its
; first line to its last.  Haskell has no closing keyword, so the last line
; of a range is the last line of the declaration.

[
  (data_type) (newtype) (type_synonym) (class) (instance)
  (function) (bind)
  (do) (case) (conditional) (let) (let_in) (lambda_case)
  (list) (tuple) (record)
  (comment) (haddock)
] @fold

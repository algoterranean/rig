; What can be folded in TOML, written for Rig (ENGINE 5.9).
; A node captured as @fold that covers more than one line folds from its
; first line to its last.  A table folds from its header to its last pair.

[
  (table) (table_array_element)
  (array) (inline_table)
  (string)
] @fold

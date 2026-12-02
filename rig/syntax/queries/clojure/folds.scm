; What can be folded in Clojure, written for Rig (ENGINE 5.9).
; A node captured as @fold that covers more than one line folds from its
; first line to its last.  Every list, vector, map and set can fold; a
; closing bracket that begins the last line stays on show.

[
  (list_lit) (vec_lit) (map_lit) (set_lit) (anon_fn_lit)
  (str_lit) (regex_lit)
] @fold

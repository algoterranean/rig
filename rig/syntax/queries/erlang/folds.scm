; What can be folded in Erlang, written for Rig (ENGINE 5.9).
; A node captured as @fold that covers more than one line folds from its
; first line to its last.  A `case`, `if`, `receive`, `try` and `fun` end
; with the keyword `end`, which stays on show.

[
  (fun_decl) (type_alias) (record_decl) (pp_define)
  (case_expr) (if_expr) (receive_expr) (try_expr) (maybe_expr) (anonymous_fun)
  (cr_clause) (if_clause) (fun_clause)
  (list) (tuple) (map_expr) (record_expr) (binary) (list_comprehension)
  (expr_args)
  (comment) (string)
] @fold

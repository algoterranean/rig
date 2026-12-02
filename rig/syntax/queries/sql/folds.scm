; What can be folded in SQL, written for Rig (ENGINE 5.9).
; A node captured as @fold that covers more than one line folds from its
; first line to its last; a closing parenthesis that begins the last line
; stays on show.

; A statement that runs over several lines folds as a whole.  A
; `CREATE TABLE` is left out here: its column list is the fold, so that the
; line with `)` stays on show.
(statement
  [
    (select) (insert) (update) (delete)
    (create_view) (create_materialized_view) (create_function)
    (create_procedure) (create_index) (create_type) (create_trigger)
    (alter_table) (alter_view) (alter_index) (alter_type)
  ]) @fold

[
  (column_definitions) (list) (subquery) (case) (cte)
  (function_body) (procedure_body) (block)
] @fold

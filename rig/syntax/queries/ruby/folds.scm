; What can be folded in Ruby, written for Rig (ENGINE 5.9).
; A node captured as @fold that covers more than one line folds from its
; first line to its last; the `end` that begins the last line stays on show.
; Where the same match captures a @fold.end, the range ends with that node:
; an `if` folds down to its `elsif` or `else`, not past it.

[
  (method) (singleton_method) (class) (singleton_class) (module)
  (case) (case_match) (when) (in_clause) (while) (until) (for)
  (do_block) (block) (lambda)
  (else) (ensure)
  (argument_list) (method_parameters) (array) (hash)
  (string) (heredoc_body) (comment)
] @fold

(if consequence: (_) @fold.end) @fold
(unless consequence: (_) @fold.end) @fold
(elsif consequence: (_) @fold.end) @fold
(rescue body: (_) @fold.end) @fold
; A `begin` that has a branch folds down to the statement before it.
(begin (_) @fold.end . [(rescue) (else) (ensure)]) @fold

; What can be folded in Elixir, written for Rig (ENGINE 5.9).
; A node captured as @fold that covers more than one line folds from its
; first line to its last.  Every `def`, `if`, `case` and `defmodule` is a
; `call` with a `do_block`, so the block is what folds, and its `end` stays
; on show.

; A block that has an `else`, `rescue`, `catch` or `after` part folds down
; to the end of what comes before the first of them, and not past it: of
; the ends that the matches give for one node, the earliest is the one used.
(do_block) @fold
(do_block (_) @fold.end . [(else_block) (rescue_block) (catch_block) (after_block)]) @fold

[
  (else_block) (rescue_block) (catch_block) (after_block)
  (stab_clause) (anonymous_function)
  (list) (tuple) (map) (struct) (bitstring) (arguments)
  (string) (sigil)
] @fold

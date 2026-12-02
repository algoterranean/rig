; What can be folded in Elixir, written for Rig (ENGINE 5.9).
; A node captured as @fold that covers more than one line folds from its
; first line to its last.  Every `def`, `if`, `case` and `defmodule` is a
; `call` with a `do_block`, so the block is what folds, and its `end` stays
; on show.

; The predicate is the one thing that the grammar cannot say otherwise: a
; block that has an `else`, `rescue`, `catch` or `after` part must fold
; down to the end of what comes before it and not past it (@fold.end), and
; a plain `(do_block) @fold` would win over that, being the longer.  So the
; block folds to the last thing before `end`, unless that is such a part.
(do_block (_) @fold.end . "end" (#not-match? @fold.end "^(else|rescue|catch|after)")) @fold
(do_block (_) @fold.end . [(else_block) (rescue_block) (catch_block) (after_block)]) @fold

[
  (else_block) (rescue_block) (catch_block) (after_block)
  (stab_clause) (anonymous_function)
  (list) (tuple) (map) (struct) (bitstring) (arguments)
  (string) (sigil)
] @fold

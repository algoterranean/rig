; What can be folded in Perl, written for Rig (ENGINE 5.9).
; A node captured as @fold that covers more than one line folds from its
; first line to its last; a closing bracket that begins the last line stays
; on show.  Every `if`, `elsif`, `else`, loop and sub has its own `block`.

[
  (block)
  (parenthesized_expression) (anonymous_array_expression)
  (anonymous_hash_expression) (quoted_word_list)
  (heredoc_content) (pod)
] @fold

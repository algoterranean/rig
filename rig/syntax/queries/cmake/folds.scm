; What can be folded in CMake, written for Rig (ENGINE 5.9).
; A node captured as @fold that covers more than one line folds from its
; first line to its last.  Where the same match captures a @fold.end, the
; range ends with that node: a block ends at its body, so that the line with
; `endif()` or `endfunction()` stays on show, and an `if` folds down to its
; `elseif` or `else`, not past it.

; A command whose arguments run over several lines.
(normal_command) @fold

(bracket_comment) @fold

(function_def (body) @fold.end) @fold
(macro_def (body) @fold.end) @fold
(foreach_loop (body) @fold.end) @fold
(while_loop (body) @fold.end) @fold
(block_def (body) @fold.end) @fold

; The body of a branch ends at the indentation of the next one, so the range
; ends with the last command in it.
(if_condition (if_command) . (body (_) @fold.end .)) @fold
(if_condition (elseif_command) @fold . (body (_) @fold.end .))
(if_condition (else_command) @fold . (body (_) @fold.end .))

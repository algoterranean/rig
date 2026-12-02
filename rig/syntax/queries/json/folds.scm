; What can be folded in JSON, written for Rig (ENGINE 5.9).
; A node captured as @fold that covers more than one line folds from its
; first line to its last; a closing bracket that begins the last line stays
; on show.  The object or array that is the whole document is left out.

(pair value: [(object) (array)] @fold)
(array [(object) (array)] @fold)

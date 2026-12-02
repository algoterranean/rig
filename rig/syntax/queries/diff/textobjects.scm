; Named units for a diff, written for Rig.
; The block of a file is a section, named by the path of the new file (the
; `+++` line, with its `b/` prefix when git wrote it).  A hunk has no name.

; A definition that captures a @name is a symbol of the buffer (ENGINE 5.9).
(block (new_file (filename) @name)) @section

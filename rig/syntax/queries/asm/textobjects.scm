; Named units for assembly, written for Rig.
; The grammar has no node that holds a routine, only the label that begins
; it, so a routine's range is its label (the `main:` line).  A label whose
; next sibling is an instruction begins a routine.  That leaves out the
; labels of data (`msg:` before `.asciz`), and the local labels, whose names
; begin with a dot (`.Lout:`).  The predicate is there because the grammar
; parses `.Lout` as an ordinary identifier, like `main`.

; A definition that captures a @name is a symbol of the buffer (ENGINE 5.9).
((label (ident) @name) @function . (instruction)
  (#not-match? @name "^[.]"))

; Named units for a Makefile, written for Rig.
; A rule is a section, named by its targets (`all`, `%.o`, `a b`); a
; `define` is a function.

; A definition that captures a @name is a symbol of the buffer (ENGINE 5.9).
(rule (targets) @name) @section
(define_directive name: (_) @name) @function

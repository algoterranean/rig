; Named units for R, written for Rig.
; A definition that captures a @name is a symbol of the buffer (ENGINE 5.9).
; In R a function is a value that is assigned to a name, so the unit is the
; whole assignment, `name <- function(...) ...`.

(binary_operator
  lhs: (identifier) @name
  operator: ["<-" "=" "<<-"]
  rhs: (function_definition)) @function

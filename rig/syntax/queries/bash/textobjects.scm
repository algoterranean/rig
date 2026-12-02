; Named units for shell, written for Rig.
; A definition that captures a @name is a symbol of the buffer (ENGINE 5.9).

(function_definition name: (word) @name) @function

; A `readonly` at the top level.
(program
  (declaration_command "readonly"
    (variable_assignment name: (variable_name) @name)) @constant)

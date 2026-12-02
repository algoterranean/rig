; Named units for Lua, written for Rig.
; A definition that captures a @name is a symbol of the buffer (ENGINE 5.9).
; The name of `function M.f()` is `M.f`, and of `function M:f()` is `M:f`.

(function_declaration name: (_) @name) @function

; A function is often a value that is assigned to a name.  The unit of a
; `local` one is the declaration, and of any other the assignment itself.
(variable_declaration
  (assignment_statement
    (variable_list name: (_) @name)
    (expression_list value: (function_definition)))) @function
(chunk
  (assignment_statement
    (variable_list name: (_) @name)
    (expression_list value: (function_definition))) @function)
(block
  (assignment_statement
    (variable_list name: (_) @name)
    (expression_list value: (function_definition))) @function)

; Named units for PowerShell, written for Rig.
; A definition that captures a @name is a symbol of the buffer (ENGINE 5.9).
; `function`, `filter` and `workflow` are all a function_statement.

(function_statement (function_name) @name) @function
(class_method_definition (simple_name) @name) @function

(class_statement (simple_name) @name) @class
(enum_statement (simple_name) @name) @type

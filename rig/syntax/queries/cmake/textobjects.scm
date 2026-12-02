; Named units for CMake, written for Rig.
; A `function` or a `macro` is named by its first argument.

; A definition that captures a @name is a symbol of the buffer (ENGINE 5.9).
(function_def (function_command (argument_list . (argument) @name))) @function
(macro_def (macro_command (argument_list . (argument) @name))) @function

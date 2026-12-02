; Named units for SCSS, written for Rig.
; A definition that captures a @name is a symbol of the buffer (ENGINE 5.9).

(mixin_statement name: (identifier) @name) @function
(function_statement name: (identifier) @name) @function

; A rule set is named for its selectors, as they are written.
(rule_set (selectors) @name) @section
(keyframes_statement (keyframes_name) @name) @section

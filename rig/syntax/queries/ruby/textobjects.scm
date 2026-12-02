; Named units for Ruby, written for Rig.
; A definition that captures a @name is a symbol of the buffer (ENGINE 5.9).

(method name: (_) @name) @function
(singleton_method name: (_) @name) @function

(class name: (_) @name) @class
(module name: (_) @name) @module

; Only a constant can be assigned in a class or a module.
(assignment left: (constant) @name) @constant

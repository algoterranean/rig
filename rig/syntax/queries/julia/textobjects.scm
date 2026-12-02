; Named units for Julia, written for Rig.
; A definition that captures a @name is a symbol of the buffer (ENGINE 5.9).
; Julia has no classes: a method is a function with a type in its signature,
; so every function is a plain @function.

; `function f(x) ... end`, with or without a return type or a `where`.
(function_definition (signature (call_expression . (_) @name))) @function
(function_definition (signature (typed_expression (call_expression . (_) @name)))) @function
(function_definition (signature (where_expression (call_expression . (_) @name)))) @function
(function_definition
  (signature (where_expression (typed_expression (call_expression . (_) @name))))) @function
; `function f end`, which only declares that `f` exists.
(function_definition (signature (identifier) @name)) @function
(macro_definition (signature (call_expression . (_) @name))) @function

; The short form, `f(x) = ...`.
(assignment . (call_expression . (_) @name)) @function
(assignment . (where_expression (call_expression . (_) @name))) @function

(module_definition name: (identifier) @name) @module

; A type has a head, which is its name, or its name before `<:` or `{`.
(_ (type_head (identifier) @name)) @type
(_ (type_head (parametrized_type_expression . (identifier) @name))) @type
(_ (type_head (binary_expression . (identifier) @name))) @type
(_ (type_head (binary_expression . (parametrized_type_expression . (identifier) @name)))) @type

(const_statement (assignment . (identifier) @name)) @constant

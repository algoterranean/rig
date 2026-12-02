; Named units for OCaml, written for Rig.
; A definition that captures a @name is a symbol of the buffer (ENGINE 5.9).
; A `let` is a function when it has parameters or is bound to `fun`; a plain
; value (`let limit = 10`) is left out, because a query cannot ask for a
; `let` that has no parameter.  Only the `let`s of a file or of a module
; count, not the ones inside an expression.

(compilation_unit
  (value_definition (let_binding pattern: (value_name) @name (parameter))) @function)
(structure
  (value_definition (let_binding pattern: (value_name) @name (parameter))) @function)
(compilation_unit
  (value_definition
    (let_binding pattern: (value_name) @name body: [(fun_expression) (function_expression)])) @function)
(structure
  (value_definition
    (let_binding pattern: (value_name) @name body: [(fun_expression) (function_expression)])) @function)

(type_definition (type_binding name: (type_constructor) @name)) @type

(module_definition (module_binding (module_name) @name)) @module
(module_type_definition (module_type_name) @name) @module

(class_definition (class_binding (class_name) @name)) @class
(method_definition (method_name) @name) @function
(value_specification (value_name) @name) @function

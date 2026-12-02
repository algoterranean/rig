; Named units for Haskell, written for Rig.
; A definition that captures a @name is a symbol of the buffer (ENGINE 5.9).
; The grammar does not group the equations of a function: each equation is
; one `function` node.  An equation is captured as @clause too, and the
; equations of one name that follow one another are one symbol.
; Only declarations of the top level, of a class and of an instance count,
; and not the bindings of a `where` or a `let`.

(declarations (function name: (variable) @name) @function @clause)
(declarations (bind name: (variable) @name) @function)
(class_declarations (signature name: (variable) @name) @function)
(class_declarations (function name: (variable) @name) @function @clause)
(instance_declarations (function name: (variable) @name) @function @clause)
(instance_declarations (bind name: (variable) @name) @function)

(data_type name: (name) @name) @type
(newtype name: (name) @name) @type
(type_synonym name: (name) @name) @type

(class name: (name) @name) @class
; An instance is named for its type, as Rust's `impl` is.
(instance patterns: (_) @name) @class

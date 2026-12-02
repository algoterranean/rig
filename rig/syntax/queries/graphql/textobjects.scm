; Named units for GraphQL, written for Rig.
; Type definitions and fragments are types, operations are functions.
; An operation without a name (a bare `{ ... }`, or `query { ... }`) has no
; symbol.

; A definition that captures a @name is a symbol of the buffer (ENGINE 5.9).
(object_type_definition (name) @name) @type
(interface_type_definition (name) @name) @type
(enum_type_definition (name) @name) @type
(input_object_type_definition (name) @name) @type
(union_type_definition (name) @name) @type
(scalar_type_definition (name) @name) @type
(object_type_extension (name) @name) @type
(fragment_definition (fragment_name (name) @name)) @type

(operation_definition (name) @name) @function

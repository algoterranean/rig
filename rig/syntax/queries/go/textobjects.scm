; Named units for Go, written for Rig.
; A definition that captures a @name is a symbol of the buffer (ENGINE 5.9).
; A method is declared at the top level, not inside its type, so it is a
; function that stands beside the type.

(function_declaration name: (identifier) @name) @function
(method_declaration name: (field_identifier) @name) @function

; An interface is a @class and every other type is a @type, which is the
; type's spec, the part after `type`.  An interface that is declared alone is
; one unit with its `type`; one in a group of two or more is its spec.
(type_declaration
  . (type_spec name: (type_identifier) @name type: (interface_type)) .) @class
(type_declaration "("
  (type_spec name: (type_identifier) @name type: (interface_type)) @class . (type_spec))
(type_declaration "("
  (type_spec) . (type_spec name: (type_identifier) @name type: (interface_type)) @class)

(type_spec name: (type_identifier) @name type: [
  (struct_type) (type_identifier) (qualified_type) (generic_type) (pointer_type)
  (slice_type) (array_type) (map_type) (channel_type) (function_type)
]) @type
(type_alias name: (type_identifier) @name) @type

; A constant at the top level: its spec, the part after `const`.
(source_file (const_declaration (const_spec name: (identifier) @name) @constant))

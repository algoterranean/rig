; Named units for Swift, written for Rig.
; A definition that captures a @name is a symbol of the buffer (ENGINE 5.9).
; One node, `class_declaration`, is a class, a struct, an enum, an actor and
; an extension; `declaration_kind` tells them apart.

(function_declaration name: (simple_identifier) @name) @function
(protocol_function_declaration name: (simple_identifier) @name) @function
(init_declaration name: "init" @name) @function

(class_declaration declaration_kind: "class" name: (type_identifier) @name) @class
(class_declaration declaration_kind: "actor" name: (type_identifier) @name) @class
(class_declaration declaration_kind: "extension" name: (user_type) @name) @class
(protocol_declaration name: (type_identifier) @name) @class

(class_declaration declaration_kind: "struct" name: (type_identifier) @name) @type
(class_declaration declaration_kind: "enum" name: (type_identifier) @name) @type
(typealias_declaration name: (type_identifier) @name) @type

; A constant is a `let` at the top level or in a type, not one in a body.
[
  (source_file
    (property_declaration
      (value_binding_pattern mutability: "let")
      name: (pattern bound_identifier: (simple_identifier) @name)) @constant)
  (class_body
    (property_declaration
      (value_binding_pattern mutability: "let")
      name: (pattern bound_identifier: (simple_identifier) @name)) @constant)
]

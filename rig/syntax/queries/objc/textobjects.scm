; Named units for Objective-C, written for Rig.
; A definition that captures a @name is a symbol of the buffer (ENGINE 5.9).
; A method's name is its first selector part: the grammar has no field for it.

(function_definition
  declarator: (function_declarator declarator: (identifier) @name)) @function
(function_definition
  declarator: (pointer_declarator
    declarator: (function_declarator declarator: (identifier) @name))) @function
(method_definition (method_type) . (identifier) @name) @function
(method_declaration (method_type) . (identifier) @name) @function

(class_interface . (identifier) @name) @class
(class_implementation . (identifier) @name) @class
(protocol_declaration . (identifier) @name) @class

(property_declaration
  (struct_declaration
    (struct_declarator
      [(identifier) @name (pointer_declarator declarator: (identifier) @name)]))) @field

; A struct, union or enum that has a body is named by its tag; a typedef of an
; anonymous one is named by the new type.
(struct_specifier name: (_) @name body: (_)) @type
(union_specifier name: (_) @name body: (_)) @type
(enum_specifier name: (_) @name body: (_)) @type
(type_definition
  type: [(struct_specifier !name body: (_)) (union_specifier !name body: (_))
         (enum_specifier !name body: (_))]
  declarator: (type_identifier) @name) @type

; A constant is a `const` declaration at the top level.
(translation_unit
  (declaration
    (type_qualifier)
    declarator: (init_declarator declarator: (identifier) @name)) @constant)

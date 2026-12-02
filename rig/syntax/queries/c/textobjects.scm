; Named units for C, written for Rig.
; A definition that captures a @name is a symbol of the buffer (ENGINE 5.9).

(function_definition
  declarator: (function_declarator declarator: (identifier) @name)) @function
; A function that returns a pointer: its declarator is a pointer to the
; function declarator, once or twice.
(function_definition
  declarator: (pointer_declarator
    declarator: (function_declarator declarator: (identifier) @name))) @function
(function_definition
  declarator: (pointer_declarator
    declarator: (pointer_declarator
      declarator: (function_declarator declarator: (identifier) @name)))) @function

(struct_specifier name: (_) @name body: (_)) @type
(union_specifier name: (_) @name body: (_)) @type
(enum_specifier name: (_) @name body: (_)) @type
; A typedef is named by the new type.  One that wraps a struct, a union or an
; enum with a name and a body is left to that, so it is not listed twice.
(type_definition
  type: [(struct_specifier !name body: (_)) (union_specifier !name body: (_))
         (enum_specifier !name body: (_)) (struct_specifier !body)
         (union_specifier !body) (enum_specifier !body)
         (primitive_type) (sized_type_specifier) (type_identifier)]
  declarator: (type_identifier) @name) @type

; A constant is a `const` declaration at the top level, not one in a function.
(translation_unit
  (declaration (type_qualifier)
    declarator: (init_declarator declarator: (identifier) @name)) @constant)

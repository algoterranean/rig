; Named units for C++, written for Rig.
; A definition that captures a @name is a symbol of the buffer (ENGINE 5.9).
; A template declaration is one unit with the definition it wraps.

; A function that returns a pointer or a reference has its function
; declarator inside a pointer or a reference declarator.  The forms here are
; `f()`, `*f()`, `**f()`, `&f()` or `&&f()`, and `*&f()`.
(function_definition
  declarator: [
    (function_declarator
      declarator: [(identifier) (field_identifier) (qualified_identifier)
                   (operator_name) (destructor_name)] @name)
    (pointer_declarator
      (function_declarator
        declarator: [(identifier) (field_identifier) (qualified_identifier)
                     (operator_name) (destructor_name)] @name))
    (pointer_declarator (pointer_declarator
      (function_declarator
        declarator: [(identifier) (field_identifier) (qualified_identifier)
                     (operator_name) (destructor_name)] @name)))
    (reference_declarator
      (function_declarator
        declarator: [(identifier) (field_identifier) (qualified_identifier)
                     (operator_name) (destructor_name)] @name))
    (pointer_declarator (reference_declarator
      (function_declarator
        declarator: [(identifier) (field_identifier) (qualified_identifier)
                     (operator_name) (destructor_name)] @name)))
  ]) @function
(template_declaration
  (function_definition
    declarator: [
      (function_declarator
        declarator: [(identifier) (field_identifier) (qualified_identifier)
                     (operator_name) (destructor_name)] @name)
      (pointer_declarator
        (function_declarator
          declarator: [(identifier) (field_identifier) (qualified_identifier)
                       (operator_name) (destructor_name)] @name))
      (pointer_declarator (pointer_declarator
        (function_declarator
          declarator: [(identifier) (field_identifier) (qualified_identifier)
                       (operator_name) (destructor_name)] @name)))
      (reference_declarator
        (function_declarator
          declarator: [(identifier) (field_identifier) (qualified_identifier)
                       (operator_name) (destructor_name)] @name))
      (pointer_declarator (reference_declarator
        (function_declarator
          declarator: [(identifier) (field_identifier) (qualified_identifier)
                       (operator_name) (destructor_name)] @name)))
    ])) @function

(class_specifier name: (_) @name body: (_)) @class
(template_declaration
  (class_specifier name: (_) @name body: (_))) @class

(struct_specifier name: (_) @name body: (_)) @type
(union_specifier name: (_) @name body: (_)) @type
(enum_specifier name: (_) @name body: (_)) @type
(alias_declaration name: (_) @name) @type
; A typedef of an anonymous struct, union or enum is named by the new type.
(type_definition
  type: [(struct_specifier !name body: (_)) (union_specifier !name body: (_))
         (enum_specifier !name body: (_))]
  declarator: (type_identifier) @name) @type

(namespace_definition name: (_) @name) @module

; A constant is a `const` or `constexpr` declaration at the top level, in a
; namespace or in a class, not one in a function body.
[
  (translation_unit (declaration (type_qualifier) declarator: (init_declarator declarator: (identifier) @name)) @constant)
  (declaration_list (declaration (type_qualifier) declarator: (init_declarator declarator: (identifier) @name)) @constant)
  (field_declaration_list (field_declaration (type_qualifier) declarator: (field_identifier) @name default_value: (_)) @constant)
]

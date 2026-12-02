; Named units for TypeScript, written for Rig.
; A definition that captures a @name is a symbol of the buffer (ENGINE 5.9).

(function_declaration name: (identifier) @name) @function
(generator_function_declaration name: (identifier) @name) @function
(function_signature name: (identifier) @name) @function
(method_definition name: (_) @name) @function
(method_signature name: (_) @name) @function
(abstract_method_signature name: (_) @name) @function

; An arrow function or a function expression that is kept in a `const` at the
; top level, or in a class member, is named for the variable or the member.
(program
  (lexical_declaration
    (variable_declarator name: (identifier) @name value: [(arrow_function) (function_expression)])) @function)
(program
  (export_statement
    declaration: (lexical_declaration
      (variable_declarator name: (identifier) @name value: [(arrow_function) (function_expression)])) @function))
(public_field_definition
  name: (_) @name value: [(arrow_function) (function_expression)]) @function

(class_declaration name: (type_identifier) @name) @class
(abstract_class_declaration name: (type_identifier) @name) @class
(interface_declaration name: (type_identifier) @name) @class

(enum_declaration name: (identifier) @name) @type
(type_alias_declaration name: (type_identifier) @name) @type

(internal_module name: (_) @name) @module
(module name: (_) @name) @module

; A `const` at the top level whose value is not a function.
(program
  (lexical_declaration kind: "const"
    (variable_declarator name: (identifier) @name value: [
      (number) (string) (template_string) (true) (false) (null) (object) (array)
      (new_expression) (call_expression) (binary_expression) (unary_expression)
      (as_expression) (identifier) (member_expression)
    ])) @constant)
(program
  (export_statement
    declaration: (lexical_declaration kind: "const"
      (variable_declarator name: (identifier) @name value: [
        (number) (string) (template_string) (true) (false) (null) (object) (array)
        (new_expression) (call_expression) (binary_expression) (unary_expression)
        (as_expression) (identifier) (member_expression)
      ])) @constant))
(public_field_definition "static" "readonly" name: (_) @name) @constant

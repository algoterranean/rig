; Named units for JavaScript, written for Rig.
; A definition that captures a @name is a symbol of the buffer (ENGINE 5.9).

(function_declaration name: (identifier) @name) @function
(generator_function_declaration name: (identifier) @name) @function
(method_definition name: (_) @name) @function

; An arrow function or a function expression that is kept in a `const` at the
; top level, or in a class field, is named for the variable or the field.
(program
  (lexical_declaration
    (variable_declarator name: (identifier) @name value: [(arrow_function) (function_expression)])) @function)
(program
  (export_statement
    declaration: (lexical_declaration
      (variable_declarator name: (identifier) @name value: [(arrow_function) (function_expression)])) @function))
(field_definition
  property: (_) @name value: [(arrow_function) (function_expression)]) @function

(class_declaration name: (identifier) @name) @class

; A `const` at the top level whose value is not a function.
(program
  (lexical_declaration kind: "const"
    (variable_declarator name: (identifier) @name value: [
      (number) (string) (template_string) (true) (false) (null) (object) (array)
      (new_expression) (call_expression) (binary_expression) (unary_expression)
      (identifier) (member_expression)
    ])) @constant)
(program
  (export_statement
    declaration: (lexical_declaration kind: "const"
      (variable_declarator name: (identifier) @name value: [
        (number) (string) (template_string) (true) (false) (null) (object) (array)
        (new_expression) (call_expression) (binary_expression) (unary_expression)
        (identifier) (member_expression)
      ])) @constant))
(field_definition "static" property: (_) @name value: [
  (number) (string) (template_string) (true) (false) (null) (object) (array)
  (new_expression) (call_expression) (binary_expression) (unary_expression)
  (identifier) (member_expression)
]) @constant

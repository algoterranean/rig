; Named units for C#, written for Rig.
; A definition that captures a @name is a symbol of the buffer (ENGINE 5.9).

(method_declaration name: (identifier) @name) @function
(constructor_declaration name: (identifier) @name) @function
(destructor_declaration name: (identifier) @name) @function
(local_function_statement name: (identifier) @name) @function

(class_declaration name: (identifier) @name) @class
(interface_declaration name: (identifier) @name) @class
(record_declaration name: (identifier) @name) @class

(struct_declaration name: (identifier) @name) @type
(enum_declaration name: (identifier) @name) @type
(delegate_declaration name: (identifier) @name) @type

(namespace_declaration name: (_) @name) @module
(file_scoped_namespace_declaration name: (_) @name) @module

(property_declaration name: (identifier) @name) @field

; A constant is a field with the `const` modifier.
(field_declaration
  (modifier "const")
  (variable_declaration (variable_declarator name: (identifier) @name))) @constant

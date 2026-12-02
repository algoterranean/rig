; Named units for Java, written for Rig.
; A definition that captures a @name is a symbol of the buffer (ENGINE 5.9).

(method_declaration name: (identifier) @name) @function
(constructor_declaration name: (identifier) @name) @function

(class_declaration name: (identifier) @name) @class
(interface_declaration name: (identifier) @name) @class

(enum_declaration name: (identifier) @name) @type
(record_declaration name: (identifier) @name) @type
(annotation_type_declaration name: (identifier) @name) @type

(package_declaration (_) @name) @module

; A constant is a field with the `final` modifier.
(field_declaration
  (modifiers "final")
  declarator: (variable_declarator name: (identifier) @name)) @constant

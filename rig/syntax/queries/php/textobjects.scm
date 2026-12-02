; Named units for PHP, written for Rig.
; A definition that captures a @name is a symbol of the buffer (ENGINE 5.9).

(function_definition name: (name) @name) @function
(method_declaration name: (name) @name) @function

(class_declaration name: (name) @name) @class
(interface_declaration name: (name) @name) @class
(trait_declaration name: (name) @name) @class

(enum_declaration name: (name) @name) @type

(namespace_definition name: (namespace_name) @name) @module

; A `const` has one unit for each name that it declares.
(const_declaration (const_element (name) @name)) @constant

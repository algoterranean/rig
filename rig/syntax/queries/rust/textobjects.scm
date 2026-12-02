; Named units for Rust, written for Rig.
; A definition that captures a @name is a symbol of the buffer (ENGINE 5.9).

(function_item name: (identifier) @name) @function
(function_signature_item name: (identifier) @name) @function
(macro_definition name: (identifier) @name) @function

(struct_item name: (type_identifier) @name) @type
(enum_item name: (type_identifier) @name) @type
(union_item name: (type_identifier) @name) @type
(type_item name: (type_identifier) @name) @type
(trait_item name: (type_identifier) @name) @class

; An `impl` is named for its type: the functions in it are its methods.
(impl_item type: (_) @name) @class

(mod_item name: (identifier) @name) @module
(const_item name: (identifier) @name) @constant
(static_item name: (identifier) @name) @constant

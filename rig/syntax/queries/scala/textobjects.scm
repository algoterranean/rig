; Named units for Scala, written for Rig.
; A definition that captures a @name is a symbol of the buffer (ENGINE 5.9).

(function_definition name: (identifier) @name) @function
(function_declaration name: (identifier) @name) @function

(class_definition name: (identifier) @name) @class
(trait_definition name: (identifier) @name) @class
(object_definition name: (identifier) @name) @class

(enum_definition name: (identifier) @name) @type
(type_definition name: (type_identifier) @name) @type

(package_clause name: (package_identifier) @name) @module

; Scala has no `const`: a `val` that is a member of an object is the
; constant of the language.
(object_definition
  body: (template_body
    (val_definition pattern: (identifier) @name) @constant))

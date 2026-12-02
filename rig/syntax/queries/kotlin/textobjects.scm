; Named units for Kotlin, written for Rig.
; A definition that captures a @name is a symbol of the buffer (ENGINE 5.9).
; One node, `class_declaration`, is a class, an interface, a data class and an
; enum class alike: an enum is a type, the rest are classes, which the
; anchors tell apart by what comes before the name.

(function_declaration (simple_identifier) @name) @function

(class_declaration "enum" (type_identifier) @name) @type
[
  (class_declaration . ["class" "interface"] . (type_identifier) @name)
  (class_declaration . (modifiers) . ["class" "interface"] . (type_identifier) @name)
] @class

(object_declaration (type_identifier) @name) @class
(type_alias (type_identifier) @name) @type

(package_header (identifier) @name) @module

; A constant is a `const val`: `const` is the only property modifier that the
; grammar has, so the node needs no predicate.
(property_declaration
  (modifiers (property_modifier))
  (variable_declaration (simple_identifier) @name)) @constant

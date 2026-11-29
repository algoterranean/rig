; Highlighting for GraphQL, written for Rig.
; Capture names are the editor's fixed vocabulary; each is also a face name.
; A later pattern wins over an earlier one for the same text.

(comment) @comment

(string_value) @string
(description) @comment

[(int_value) (float_value)] @number

[(boolean_value) (null_value)] @constant
(enum_value) @constant

[
  "query" "mutation" "subscription" "fragment" "on" "type" "interface"
  "union" "enum" "input" "scalar" "schema" "extend" "directive"
  "implements"
] @keyword
(operation_type) @keyword

(named_type (name) @type)
(object_type_definition (name) @type)
(enum_type_definition (name) @type)

(operation_definition (name) @function)
(fragment_name) @function
(field (name) @function)
(field_definition (name) @function)
(argument (name) @type)

(variable) @constant
(directive) @decorator

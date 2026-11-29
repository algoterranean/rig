; Highlighting for C#, written for Rig.
; Capture names are the editor's fixed vocabulary; each is also a face name.
; A later pattern wins over an earlier one for the same text.

(comment) @comment

[
  (string_literal) (verbatim_string_literal) (raw_string_literal)
  (character_literal) (interpolated_string_expression)
] @string
(escape_sequence) @constant
; What is computed inside an interpolated string is code again.
(interpolation) @embedded

[(integer_literal) (real_literal)] @number

[(boolean_literal) (null_literal)] @constant

[
  "abstract" "as" "async" "await" "base" "break" "case" "catch" "checked"
  "class" "const" "continue" "default" "delegate" "do" "else" "enum" "event"
  "explicit" "extern" "finally" "fixed" "for" "foreach" "get" "goto" "if"
  "implicit" "in" "init" "interface" "internal" "is" "lock" "namespace" "new"
  "operator" "out" "override" "params" "private" "protected" "public"
  "readonly" "record" "ref" "return" "sealed" "set" "sizeof" "static"
  "struct" "switch" "this" "throw" "try" "typeof" "unchecked" "unsafe"
  "using" "virtual" "volatile" "when" "where" "while" "yield"
] @keyword

(predefined_type) @type
(implicit_type) @type
(class_declaration name: (identifier) @type)
(interface_declaration name: (identifier) @type)
(struct_declaration name: (identifier) @type)
(enum_declaration name: (identifier) @type)
(record_declaration name: (identifier) @type)
(namespace_declaration name: (identifier) @type)
(object_creation_expression type: (identifier) @type)
(variable_declaration type: (identifier) @type)
(parameter type: (identifier) @type)
(generic_name (identifier) @type)
(base_list (identifier) @type)

(method_declaration name: (identifier) @function)
(constructor_declaration name: (identifier) @function)
(local_function_statement name: (identifier) @function)
(invocation_expression function: (identifier) @function)
(invocation_expression function: (member_access_expression name: (identifier) @function))

(attribute_list) @decorator
(preproc_region) @decorator
(preproc_endregion) @decorator
(preproc_if) @decorator

; Highlighting for C++, written for Rig.
; Capture names are the editor's fixed vocabulary; each is also a face name.
; A later pattern wins over an earlier one for the same text.

(comment) @comment

[(string_literal) (raw_string_literal) (char_literal) (system_lib_string)] @string
(escape_sequence) @constant

(number_literal) @number

[(true) (false) (null)] @constant
(this) @constant

[
  "break" "case" "catch" "class" "co_await" "co_return" "co_yield" "concept"
  "const" "constexpr" "consteval" "constinit" "continue" "decltype" "default"
  "delete" "do" "else" "enum" "explicit" "extern" "final" "for" "friend"
  "goto" "if" "inline" "mutable" "namespace" "new" "noexcept" "operator"
  "override" "private" "protected" "public" "requires" "return" "sizeof"
  "static" "struct" "switch" "template" "throw" "try" "typedef" "typename"
  "union" "using" "virtual" "volatile" "while"
] @keyword

[(primitive_type) (sized_type_specifier) (type_identifier) (auto)] @type
(namespace_identifier) @type

(function_declarator declarator: (identifier) @function)
(function_declarator declarator: (field_identifier) @function)
(function_declarator declarator: (qualified_identifier name: (identifier) @function))
(function_declarator declarator: (destructor_name) @function)
(call_expression function: (identifier) @function)
(call_expression function: (field_expression field: (field_identifier) @function))
(call_expression function: (qualified_identifier name: (identifier) @function))
(call_expression function: (template_function name: (identifier) @function))
(template_function name: (identifier) @function)

(attribute_declaration) @decorator

; Lines for the preprocessor.
[
  "#define" "#elif" "#else" "#endif" "#if" "#ifdef" "#ifndef" "#include"
] @decorator
(preproc_directive) @decorator
(preproc_def name: (identifier) @constant)
(preproc_function_def name: (identifier) @function)

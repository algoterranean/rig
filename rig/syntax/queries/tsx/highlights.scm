; Highlighting for TSX (TypeScript with JSX), written for Rig.
; Capture names are the editor's fixed vocabulary; each is also a face name.
; A later pattern wins over an earlier one for the same text.

(comment) @comment
(hash_bang_line) @comment

[(string) (template_string)] @string
(regex) @string

; What is computed inside a template is code again, not string: it is put
; back in the default face, and what is in it has its own faces over that.
(template_substitution) @embedded

(number) @number

[(true) (false) (null) (undefined) (this) (super)] @constant

[
  "abstract" "as" "asserts" "async" "await" "break" "case" "catch" "class"
  "const" "continue" "debugger" "declare" "default" "delete" "do" "else" "enum"
  "export" "extends" "finally" "for" "from" "function" "get" "if" "implements"
  "import" "in" "infer" "instanceof" "interface" "is" "keyof" "let" "module"
  "namespace" "new" "of" "override" "private" "protected" "public" "readonly"
  "return" "satisfies" "set" "static" "switch" "throw" "try" "type" "typeof"
  "var" "void" "while" "with" "yield"
] @keyword

[(type_identifier) (predefined_type)] @type

(function_declaration name: (identifier) @function)
(generator_function_declaration name: (identifier) @function)
(function_signature name: (identifier) @function)
(method_definition name: (property_identifier) @function)
(method_signature name: (property_identifier) @function)
(variable_declarator
  name: (identifier) @function
  value: [(arrow_function) (function_expression)])
(call_expression function: (identifier) @function)
(call_expression
  function: (member_expression property: (property_identifier) @function))

(class_declaration name: (type_identifier) @type)
(new_expression constructor: (identifier) @type)

(decorator) @decorator

; Elements, as HTML's are shown.
(jsx_opening_element name: (identifier) @keyword)
(jsx_closing_element name: (identifier) @keyword)
(jsx_self_closing_element name: (identifier) @keyword)
(jsx_attribute (property_identifier) @type)

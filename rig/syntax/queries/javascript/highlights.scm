; Highlighting for JavaScript, written for Rig.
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
  "as" "async" "await" "break" "case" "catch" "class" "const" "continue"
  "debugger" "default" "delete" "do" "else" "export" "extends" "finally" "for"
  "from" "function" "get" "if" "import" "in" "instanceof" "let" "new" "of"
  "return" "set" "static" "switch" "throw" "try" "typeof" "var" "void" "while"
  "with" "yield"
] @keyword

(function_declaration name: (identifier) @function)
(generator_function_declaration name: (identifier) @function)
(method_definition name: (property_identifier) @function)
(variable_declarator
  name: (identifier) @function
  value: [(arrow_function) (function_expression)])
(call_expression function: (identifier) @function)
(call_expression
  function: (member_expression property: (property_identifier) @function))

(class_declaration name: (identifier) @type)
(class_heritage (identifier) @type)
(new_expression constructor: (identifier) @type)

(decorator) @decorator

; Elements, as HTML's are shown.
(jsx_opening_element name: (identifier) @keyword)
(jsx_closing_element name: (identifier) @keyword)
(jsx_self_closing_element name: (identifier) @keyword)
(jsx_attribute (property_identifier) @type)

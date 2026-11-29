; Highlighting for OCaml, written for Rig.
; Capture names are the editor's fixed vocabulary; each is also a face name.
; A later pattern wins over an earlier one for the same text.

(comment) @comment

[(string) (quoted_string) (character)] @string
[(escape_sequence) (conversion_specification)] @constant

(number) @number

(boolean) @constant
(unit) @constant

[
  "and" "as" "assert" "begin" "class" "constraint" "do" "done" "downto"
  "else" "end" "exception" "external" "for" "fun" "function" "functor" "if"
  "in" "include" "inherit" "initializer" "lazy" "let" "match" "method"
  "module" "mutable" "new" "nonrec" "object" "of" "open" "private" "rec"
  "sig" "struct" "then" "to" "try" "type" "val" "virtual" "when" "while"
  "with"
] @keyword

[(type_constructor) (type_variable) (module_name) (module_type_name)] @type
(constructor_name) @type

(let_binding pattern: (value_name) @function (parameter))
(application_expression function: (value_path (value_name) @function))

(attribute) @decorator

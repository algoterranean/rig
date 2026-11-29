; Highlighting for Objective-C, written for Rig.
; Capture names are the editor's fixed vocabulary; each is also a face name.
; A later pattern wins over an earlier one for the same text.

(comment) @comment

[(string_literal) (char_literal) (system_lib_string)] @string
(escape_sequence) @constant

(number_literal) @number

[(true) (false) (null)] @constant
[ "NULL"] @constant
((identifier) @constant (#match? @constant "^(YES|NO|nil|Nil|self|super)$"))

[
  "break" "case" "const" "continue" "default" "do" "else" "enum" "extern"
  "for" "goto" "if" "in" "inline" "register" "restrict" "return" "sizeof"
  "static" "struct" "switch" "typedef" "union" "volatile" "while"
] @keyword
[
  "@autoreleasepool" "@catch" "@dynamic" "@end" "@finally"
  "@implementation" "@import" "@interface" "@optional" "@package" "@private"
  "@property" "@protected" "@protocol" "@public" "@required" "@selector"
  "@synchronized" "@synthesize" "@throw" "@try" "@available" "@encode"
] @keyword

[(primitive_type) (sized_type_specifier) (type_identifier)] @type
["BOOL" "id" "SEL" "IMP" "Class"] @type
(class_interface . (identifier) @type)
(class_implementation . (identifier) @type)

(function_declarator declarator: (identifier) @function)
(call_expression function: (identifier) @function)
(method_declaration (identifier) @function)
(method_definition (identifier) @function)
(message_expression method: (identifier) @function)

(property_attribute) @decorator

; Lines for the preprocessor.
[
  "#define" "#elif" "#else" "#endif" "#if" "#ifdef" "#ifndef" "#import"
  "#include"
] @decorator
(preproc_def name: (identifier) @constant)

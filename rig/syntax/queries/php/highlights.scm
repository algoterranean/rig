; Highlighting for PHP, written for Rig.
; Capture names are the editor's fixed vocabulary; each is also a face name.
; A later pattern wins over an earlier one for the same text.

(comment) @comment

[(string) (encapsed_string) (heredoc) (nowdoc) (shell_command_expression)] @string
(escape_sequence) @constant
; What is computed inside a string is code again.
(encapsed_string [(member_call_expression) (member_access_expression) (subscript_expression) (scoped_call_expression) (function_call_expression)] @embedded)

[(integer) (float)] @number

[(boolean) (null)] @constant

(php_tag) @decorator

[
  "abstract" "and" "as" "break" "case" "catch" "class" "clone" "const"
  "continue" "declare" "default" "do" "echo" "else" "elseif" "enddeclare"
  "endfor" "endforeach" "endif" "endswitch" "endwhile" "enum" "extends"
  "final" "finally" "fn" "for" "foreach" "function" "global" "goto" "if"
  "implements" "include" "include_once" "instanceof" "insteadof" "interface"
  "match" "namespace" "new" "or" "print" "private" "protected" "public"
  "readonly" "require" "require_once" "return" "static" "switch" "throw"
  "trait" "try" "use" "while" "xor" "yield"
] @keyword

[(primitive_type) (named_type)] @type
(class_declaration name: (name) @type)
(interface_declaration name: (name) @type)
(trait_declaration name: (name) @type)
(enum_declaration name: (name) @type)
(object_creation_expression (name) @type)
(scoped_call_expression scope: (name) @type)
(class_constant_access_expression . (name) @type)
(base_clause (name) @type)
(class_interface_clause (name) @type)

(function_definition name: (name) @function)
(method_declaration name: (name) @function)
(function_call_expression function: (name) @function)
(member_call_expression name: (name) @function)
(scoped_call_expression name: (name) @function)

(variable_name) @decorator
(attribute_list) @decorator

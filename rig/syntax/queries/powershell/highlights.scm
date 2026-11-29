; Highlighting for PowerShell, written for Rig.
; Capture names are the editor's fixed vocabulary; each is also a face name.
; A later pattern wins over an earlier one for the same text.

(comment) @comment

[
  (expandable_string_literal) (verbatim_string_characters)
  (expandable_here_string_literal) (verbatim_here_string_characters)
] @string
; What is computed inside a string is code again.
(sub_expression) @embedded

[(decimal_integer_literal) (hexadecimal_integer_literal) (real_literal)] @number

[
  "begin" "break" "catch" "continue" "data" "do" "dynamicparam"
  "else" "elseif" "end" "exit" "filter" "finally" "for" "foreach"
  "function" "if" "in" "param" "process" "return" "switch" "throw" "trap"
  "try" "until" "while" "workflow"
] @keyword
[(comparison_operator) "-and" "-or" "-not" "-xor"] @keyword

(type_literal) @type
(attribute) @type

(command_name) @function
(function_name) @function
(invokation_expression (member_name) @function)

(variable) @decorator
; In capitals or not: PowerShell reads `$TRUE` as `$true`.
((variable) @constant (#match? @constant "^\\$(?i:true|false|null)$"))
(command_parameter) @decorator

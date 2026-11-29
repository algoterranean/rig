; Highlighting for Perl, written for Rig.
; Capture names are the editor's fixed vocabulary; each is also a face name.
; A later pattern wins over an earlier one for the same text.

(comment) @comment
(pod) @comment

[
  (string_literal) (interpolated_string_literal) (command_string)
  (heredoc_content) (heredoc_token) (quoted_word_list)
] @string
[(match_regexp) (quoted_regexp) (substitution_regexp) (transliteration_expression)] @string
(escape_sequence) @constant

(number) @number

[
  "and" "cmp" "continue" "do" "else" "elsif" "eq" "for" "foreach" "ge" "gt"
  "if" "last" "le" "local" "lt" "my" "ne" "next" "no" "not" "or" "our"
  "package" "redo" "require" "return" "state" "sub" "unless" "until" "use"
  "while" "xor" "BEGIN" "END" "class" "field" "method" "try" "catch"
  "finally" "defer"
] @keyword

(package) @type
(filehandle) @type
(indirect_object) @type

(subroutine_declaration_statement name: (bareword) @function)
(method_declaration_statement name: (bareword) @function)
(function_call_expression (function) @function)
(ambiguous_function_call_expression (function) @function)
(method_call_expression method: (method) @function)
["print" "say" "join" "keys" "values" "sort" "scalar" "push" "pop" "shift" "unshift" "map" "grep" "die" "defined" "exists" "delete" "ref" "bless"] @function

[(scalar) (array) (hash) (arraylen) (glob)] @decorator
(autoquoted_bareword) @constant
(attribute) @decorator

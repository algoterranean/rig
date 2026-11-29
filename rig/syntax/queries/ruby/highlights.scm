; Highlighting for Ruby, written for Rig.
; Capture names are the editor's fixed vocabulary; each is also a face name.
; A later pattern wins over an earlier one for the same text.

(comment) @comment

[(string) (bare_string) (subshell) (heredoc_body) (heredoc_beginning) (regex) (character)] @string
(escape_sequence) @constant
; What is computed inside a string is code again.
(interpolation) @embedded

[(simple_symbol) (delimited_symbol) (hash_key_symbol) (bare_symbol)] @constant

[(integer) (float) (complex) (rational)] @number

[(nil) (true) (false) (self) (super)] @constant

[
  "alias" "and" "begin" "break" "case" "class" "def" "do" "else" "elsif"
  "end" "ensure" "for" "if" "in" "module" "next" "not" "or" "redo" "rescue"
  "retry" "return" "then" "undef" "unless" "until" "when" "while" "yield"
] @keyword

(constant) @type

(method name: [(identifier) (constant)] @function)
(singleton_method name: [(identifier) (constant)] @function)
(call method: (identifier) @function)

[(instance_variable) (class_variable) (global_variable)] @decorator

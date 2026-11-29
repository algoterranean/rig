; Highlighting for shell scripts (the Bash grammar), written for Rig.
; Capture names are the editor's fixed vocabulary; each is also a face name.
; A later pattern wins over an earlier one for the same text.

(comment) @comment

[(string) (raw_string) (ansi_c_string) (translated_string)] @string
(heredoc_body) @string
(heredoc_start) @string
(heredoc_end) @string

; A command inside a string is code again: it is put back in the default
; face, and what is in it has its own faces over that.
(command_substitution) @embedded

(number) @number

[
  "case" "do" "done" "elif" "else" "esac" "fi" "for" "function" "if" "in"
  "select" "then" "until" "while"
] @keyword

(command_name) @function
(function_definition name: (word) @function)

(variable_assignment name: (variable_name) @type)

; A variable being used, in or out of a string.
(simple_expansion) @constant
(expansion) @constant

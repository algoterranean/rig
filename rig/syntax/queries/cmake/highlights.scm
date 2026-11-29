; Highlighting for CMake, written for Rig.
; Capture names are the editor's fixed vocabulary; each is also a face name.
; A later pattern wins over an earlier one for the same text.

[(line_comment) (bracket_comment)] @comment

[(quoted_argument) (bracket_argument)] @string
(escape_sequence) @constant

(normal_command (identifier) @function)

[
  (if) (elseif) (else) (endif) (foreach) (endforeach) (while) (endwhile)
  (function) (endfunction) (macro) (endmacro) (block) (endblock)
] @keyword

((unquoted_argument) @keyword
  (#match? @keyword "^(AND|OR|NOT|STREQUAL|EQUAL|LESS|GREATER|MATCHES|DEFINED|EXISTS|IN_LIST|VERSION_LESS|VERSION_GREATER|VERSION_EQUAL|TARGET|COMMAND|PUBLIC|PRIVATE|INTERFACE|REQUIRED|STATUS|WARNING|FATAL_ERROR)$"))

[(variable_ref)] @constant

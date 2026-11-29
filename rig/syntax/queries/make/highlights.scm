; Highlighting for makefiles, written for Rig.
; Capture names are the editor's fixed vocabulary; each is also a face name.
; A later pattern wins over an earlier one for the same text.

(comment) @comment

(rule (targets (word) @function))
(variable_assignment name: (word) @type)
(shell_assignment name: (word) @type)
(define_directive name: (word) @type)

[(variable_reference) (automatic_variable) (substitution_reference)] @constant
(function_call) @constant
(shell_function) @constant

[
  "define" "endef" "else" "endif" "export" "ifdef" "ifeq" "ifndef" "ifneq"
  "include" "override" "private" "undefine" "unexport" "vpath"
] @keyword
"-include" @keyword
"sinclude" @keyword

(rule (targets (word) @decorator (#match? @decorator "^\\.[A-Z_]+$")))

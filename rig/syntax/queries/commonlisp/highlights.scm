; Highlighting for Common Lisp, written for Rig.
; Capture names are the editor's fixed vocabulary; each is also a face name.
; A later pattern wins over an earlier one for the same text.

[(comment) (block_comment)] @comment

[(str_lit) (char_lit) (path_lit)] @string
(format_specifier) @constant

[(num_lit) (complex_num_lit)] @number

(nil_lit) @constant
(kwd_lit) @constant
((sym_lit) @constant (#match? @constant "^(?i:t|nil)$"))
((sym_lit) @decorator (#match? @decorator "^&"))
((sym_lit) @decorator (#match? @decorator "^\\*.+\\*$"))

(defun_keyword) @keyword
(defun_header function_name: (sym_lit) @function)
["loop" "for" "in"] @keyword
[(for_clause_word) (accumulation_verb)] @keyword

; The head of a form, where it is one of the language's own words, in
; capitals or not: Common Lisp reads `LET` as `let`.
(list_lit . (sym_lit) @keyword
  (#match? @keyword "^(?i:defvar|defparameter|defconstant|defpackage|in-package|defclass|defstruct|deftype|let|let\\*|flet|labels|if|when|unless|cond|case|progn|lambda|setf|setq|do|dolist|dotimes|return|block|handler-case|unwind-protect|multiple-value-bind|destructuring-bind|declare|quote|function|and|or|not)$"))

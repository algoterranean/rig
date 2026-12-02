; Named units for Emacs Lisp, written for Rig.
; A definition that captures a @name is a symbol of the buffer (ENGINE 5.9).
; The grammar has nodes for `defun`, `defmacro`, `defvar` and `defconst`,
; which are used as they are.  The other defining words (`defcustom`,
; `cl-defun`, `cl-defstruct`...) are plain lists whose first symbol is the
; word, so they are picked with `#any-of?` on that symbol, which is the only
; way.  Only top-level forms count for those.

(function_definition name: (symbol) @name) @function
(macro_definition name: (symbol) @name) @function

(special_form "defvar" . (symbol) @name) @variable
(special_form "defconst" . (symbol) @name) @constant

(source_file
  (list
    . (symbol) @_definer
    . (symbol) @name
    (#any-of? @_definer "cl-defun" "cl-defmacro" "cl-defgeneric" "cl-defmethod"
                        "defsubst" "cl-defsubst" "define-inline" "defalias"
                        "define-minor-mode" "define-derived-mode"
                        "define-globalized-minor-mode")) @function)

(source_file
  (list
    . (symbol) @_definer
    . (symbol) @name
    (#any-of? @_definer "defcustom" "defvar-local" "defface" "defgroup")) @variable)

(source_file
  (list
    . (symbol) @_definer
    . (symbol) @name
    (#any-of? @_definer "cl-defstruct")) @type)

(source_file
  (list
    . (symbol) @_definer
    . (symbol) @name
    (#any-of? @_definer "defclass")) @class)

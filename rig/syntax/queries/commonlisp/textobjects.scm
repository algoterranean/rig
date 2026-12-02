; Named units for Common Lisp, written for Rig.
; A definition that captures a @name is a symbol of the buffer (ENGINE 5.9).
; The grammar has a node for `defun`, `defmacro`, `defgeneric` and
; `defmethod`, which is used as it is.  The other defining words are lists
; whose first symbol is the word, so they are picked with `#match?` on that
; symbol, which is the only way.  The match is case-insensitive, as the
; language is.  Only top-level forms count.

(defun (defun_header function_name: (_) @name)) @function

(source
  (list_lit
    . (sym_lit) @_definer
    . (sym_lit) @name
    (#match? @_definer "(?i)^(defvar|defparameter)$")) @variable)

(source
  (list_lit
    . (sym_lit) @_definer
    . (sym_lit) @name
    (#match? @_definer "(?i)^(defconstant|define-constant)$")) @constant)

(source
  (list_lit
    . (sym_lit) @_definer
    . (sym_lit) @name
    (#match? @_definer "(?i)^(defstruct|deftype|define-condition)$")) @type)

(source
  (list_lit
    . (sym_lit) @_definer
    . (sym_lit) @name
    (#match? @_definer "(?i)^defclass$")) @class)

(source
  (list_lit
    . (sym_lit) @_definer
    . (kwd_lit (kwd_symbol) @name)
    (#match? @_definer "(?i)^(defpackage|define-package)$")) @module)

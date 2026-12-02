; Named units for Scheme, written for Rig.
; A definition that captures a @name is a symbol of the buffer (ENGINE 5.9).
; In a Lisp a definition is a list whose first symbol is a defining word, so
; the queries below pick the words with `#any-of?` on that symbol.  The
; grammar has no node for a definition and a query cannot ask otherwise.
; Only top-level forms count.

; (define (name args) body...) and a macro
(program
  (list
    . (symbol) @_definer
    . (list . (symbol) @name)
    (#any-of? @_definer "define" "define-values")) @function)
(program
  (list
    . (symbol) @_definer
    . (symbol) @name
    (#any-of? @_definer "define-syntax" "define-macro")) @function)

; (define name value)
(program
  (list
    . (symbol) @_definer
    . (symbol) @name
    (#any-of? @_definer "define")) @variable)

(program
  (list
    . (symbol) @_definer
    . (symbol) @name
    (#any-of? @_definer "define-record-type" "define-structure")) @type)

(program
  (list
    . (symbol) @_definer
    . (list . (symbol) @name)
    (#any-of? @_definer "define-library")) @module)

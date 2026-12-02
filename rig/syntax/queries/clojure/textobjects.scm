; Named units for Clojure, written for Rig.
; A definition that captures a @name is a symbol of the buffer (ENGINE 5.9).
; In a Lisp a definition is a list whose first symbol is a defining word, so
; the queries below pick the words with `#any-of?` on that symbol.  The
; grammar has no node for a definition and a query cannot ask otherwise.
; Only top-level forms count.

(source
  (list_lit
    . (sym_lit name: (sym_name) @_definer)
    . (sym_lit name: (sym_name) @name)
    (#any-of? @_definer "defn" "defn-" "defmacro" "defmulti" "definline")) @function)

(source
  (list_lit
    . (sym_lit name: (sym_name) @_definer)
    . (sym_lit name: (sym_name) @name)
    (#any-of? @_definer "def" "defonce")) @variable)

(source
  (list_lit
    . (sym_lit name: (sym_name) @_definer)
    . (sym_lit name: (sym_name) @name)
    (#any-of? @_definer "defrecord" "deftype")) @type)

(source
  (list_lit
    . (sym_lit name: (sym_name) @_definer)
    . (sym_lit name: (sym_name) @name)
    (#any-of? @_definer "defprotocol" "definterface" "extend-type" "extend-protocol")) @class)

(source
  (list_lit
    . (sym_lit name: (sym_name) @_definer)
    . (sym_lit name: (sym_name) @name)
    (#any-of? @_definer "ns")) @module)

; The methods of a protocol, an interface or an implementation: the lists
; in it, `(area [shape])`.
(source
  (list_lit
    . (sym_lit name: (sym_name) @_definer)
    (list_lit . (sym_lit name: (sym_name) @name)) @function
    (#any-of? @_definer "defprotocol" "definterface" "extend-type" "extend-protocol"
                        "defrecord" "deftype")))

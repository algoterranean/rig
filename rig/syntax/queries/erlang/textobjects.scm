; Named units for Erlang, written for Rig.
; A definition that captures a @name is a symbol of the buffer (ENGINE 5.9).
; The grammar does not group the clauses of a function: each clause is a
; `fun_decl` of its own.  It is captured as @clause too, and the clauses of
; one name that follow one another are one symbol.

(fun_decl clause: (function_clause name: (atom) @name)) @function @clause

(record_decl name: (atom) @name) @type
(type_alias name: (type_name name: (atom) @name)) @type

(pp_define lhs: (macro_lhs name: (_) @name)) @constant

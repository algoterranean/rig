; Highlighting for Erlang, written for Rig.
; Capture names are the editor's fixed vocabulary; each is also a face name.
; A later pattern wins over an earlier one for the same text.

(comment) @comment

[(string) (char)] @string

[(integer) (float)] @number

(atom) @constant

[
  "after" "begin" "case" "catch" "end" "fun" "if" "of" "receive" "try"
  "when" "andalso" "orelse" "and" "or" "not" "div" "rem" "band" "bor"
  "bxor" "bnot" "bsl" "bsr"
] @keyword

(var) @type

(function_clause name: (atom) @function)
(call expr: (atom) @function)
(call expr: (remote fun: (atom) @function))
(remote_module module: (atom) @type)
(fa fun: (atom) @function)

; Lines that start with `-`: the module's attributes and the preprocessor's.
(module_attribute) @decorator
(export_attribute "export" @decorator)
(export_attribute "-" @decorator)
(record_decl "record" @decorator)
(record_decl "-" @decorator)
(pp_define "define" @decorator)
(pp_define "-" @decorator)
(macro_call_expr) @decorator
(record_name) @type

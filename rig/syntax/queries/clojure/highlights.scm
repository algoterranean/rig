; Highlighting for Clojure, written for Rig.
; Capture names are the editor's fixed vocabulary; each is also a face name.
; A later pattern wins over an earlier one for the same text.

(comment) @comment

[(str_lit) (regex_lit) (char_lit)] @string

(num_lit) @number

[(bool_lit) (nil_lit)] @constant
(kwd_lit) @constant

; The head of a form is what is called.
(list_lit . (sym_lit) @function)
(list_lit . (sym_lit) @keyword
  (#match? @keyword "^(def|defn|defn-|defmacro|defmulti|defmethod|defonce|defprotocol|defrecord|deftype|ns|let|if|if-let|if-not|when|when-let|when-not|cond|case|do|fn|loop|recur|for|doseq|dotimes|try|catch|finally|throw|quote|var|and|or|not|require|import|use)$"))

; The name that a `defn` gives.
(list_lit . (sym_lit) @_definer . (sym_lit) @function
  (#match? @_definer "^(defn|defn-|defmacro|defmulti)$"))

(meta_lit) @decorator

; A form that `#_` discards is not read: all of it is a comment.
(dis_expr) @comment

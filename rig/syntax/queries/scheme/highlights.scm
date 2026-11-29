; Highlighting for Scheme, written for Rig.
; Capture names are the editor's fixed vocabulary; each is also a face name.
; A later pattern wins over an earlier one for the same text.

[(comment) (block_comment)] @comment

[(string) (character)] @string
(escape_sequence) @constant

(number) @number

(boolean) @constant

; The head of a form, where it is one of the language's own words.
(list . (symbol) @keyword
  (#match? @keyword "^(define|define-syntax|define-record-type|define-values|define-library|lambda|let|let\\*|letrec|letrec\\*|let-values|if|cond|case|when|unless|else|and|or|not|begin|do|set!|quote|quasiquote|unquote|syntax-rules|import|export|library|call/cc|delay|force|guard|parameterize)$"))

; What `define` names: a variable, or a function with its parameters.
(list . (symbol) @_define . (symbol) @function (#eq? @_define "define"))
(list . (symbol) @_define . (list . (symbol) @function) (#eq? @_define "define"))

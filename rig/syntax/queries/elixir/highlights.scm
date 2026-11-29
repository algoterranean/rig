; Highlighting for Elixir, written for Rig.
; Capture names are the editor's fixed vocabulary; each is also a face name.
; A later pattern wins over an earlier one for the same text.

(comment) @comment

[(string) (charlist) (sigil) (char)] @string
(escape_sequence) @constant
; What is computed inside a string is code again.
(interpolation) @embedded

[(atom) (quoted_atom) (keyword) (quoted_keyword)] @constant

[(integer) (float)] @number

[(nil) (boolean)] @constant

["do" "end" "fn" "after" "catch" "else" "rescue" "when" "and" "or" "not" "in"] @keyword

(alias) @type

(call target: (identifier) @function)
(call target: (dot right: (identifier) @function))

; The words that define things are calls in the grammar.
(call target: (identifier) @keyword
  (#match? @keyword "^(def|defp|defmodule|defmacro|defmacrop|defstruct|defprotocol|defimpl|defguard|defdelegate|defexception|if|unless|case|cond|with|for|try|receive|raise|import|alias|require|use|quote|unquote)$"))

; Module attributes: `@doc "..."`, `@limit 31`, and `@limit` where it is read.
(unary_operator operator: "@" operand: (call target: (identifier) @decorator))
(unary_operator operator: "@" operand: (identifier) @decorator)
(unary_operator operator: "@" @decorator)

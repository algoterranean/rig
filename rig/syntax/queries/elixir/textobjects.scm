; Named units for Elixir, written for Rig.
; A definition that captures a @name is a symbol of the buffer (ENGINE 5.9).
; In Elixir `defmodule` and `def` are not syntax: they are `call`s, so the
; query has to say which calls define something, and it does that with the
; `#any-of?` predicate on the name of the call.  There is no other way.
; Each clause of a function is captured as @clause too, and the clauses of
; one name that follow one another are one symbol.

(call
  target: (identifier) @_definer
  (arguments (alias) @name)
  (#any-of? @_definer "defmodule")) @module

(call
  target: (identifier) @_definer
  (arguments (alias) @name)
  (#any-of? @_definer "defprotocol" "defimpl")) @class

; def name(args), def name, def name(args) when guard
(call
  target: (identifier) @_definer
  (arguments [
    (call target: (identifier) @name)
    (identifier) @name
    (binary_operator left: (call target: (identifier) @name))
  ])
  (#any-of? @_definer "def" "defp" "defmacro" "defmacrop" "defguard" "defguardp" "defdelegate")) @function @clause

; @type t :: ..., @typep, @opaque
(unary_operator
  operand: (call
    target: (identifier) @_attribute
    (arguments (binary_operator left: (identifier) @name)))
  (#any-of? @_attribute "type" "typep" "opaque")) @type

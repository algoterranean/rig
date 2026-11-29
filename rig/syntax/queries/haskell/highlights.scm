; Highlighting for Haskell, written for Rig.
; Capture names are the editor's fixed vocabulary; each is also a face name.
; A later pattern wins over an earlier one for the same text.

(comment) @comment
(haddock) @comment

[(string) (char)] @string

[(integer) (float)] @number

[
  "case" "class" "data" "deriving" "do" "else" "forall" "if" "import" "in"
  "infix" "infixl" "infixr" "instance" "let" "module" "newtype" "of"
  "then" "type" "where"
] @keyword
["qualified" "as" "hiding"] @keyword

(name) @type
(constructor) @type
(module_id) @type

(signature name: (variable) @function)
(function name: (variable) @function)

(pragma) @decorator

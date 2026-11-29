; Highlighting for Emacs Lisp, written for Rig.
; Capture names are the editor's fixed vocabulary; each is also a face name.
; A later pattern wins over an earlier one for the same text.

(comment) @comment

[(string) (char)] @string

[(integer) (float)] @number

["nil" "t"] @constant
((symbol) @constant (#match? @constant "^:"))
((symbol) @decorator (#match? @decorator "^&"))

; The words the grammar knows as the head of a form.
[
  "and" "catch" "cond" "condition-case" "defconst" "defmacro" "defsubst"
  "defun" "defvar" "function" "if" "interactive" "lambda" "let" "or" "progn"
  "quote" "save-current-buffer" "save-excursion" "save-restriction" "setq"
  "setq-default" "unwind-protect" "while"
] @keyword

(function_definition name: (symbol) @function)
; The head of any other form is not marked: a list is as often a list of
; bindings or of parameters as it is a call.
(list . (symbol) @keyword
  (#match? @keyword "^(require|provide|when|unless|dolist|dotimes|pcase|defcustom|defgroup|defface|let\\*|if-let|when-let|with-current-buffer|with-temp-buffer|cl-defun|cl-defmacro|cl-loop|declare|error|signal)$"))

[(unquote) (unquote_splice)] @decorator

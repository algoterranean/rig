; Named units for Zig, written for Rig.
; A definition that captures a @name is a symbol of the buffer (ENGINE 5.9).
; A type is declared as a constant: `const Point = struct { ... };`.  Its
; functions are in the container, and are shown as functions of it.

(function_declaration name: (identifier) @name) @function
(test_declaration (string (string_content) @name)) @function

(variable_declaration
  "const" . (identifier) @name
  [(struct_declaration) (enum_declaration) (union_declaration)
   (opaque_declaration)]) @type

; A constant is a `const` with a declared type or a literal value; the
; others (`const std = @import("std")`) are bindings.
[
  (variable_declaration "const" . (identifier) @name type: (_))
  (variable_declaration "const" . (identifier) @name . "=" . [(integer) (float) (string) (boolean)])
] @constant

; Named units for Perl, written for Rig.
; A definition that captures a @name is a symbol of the buffer (ENGINE 5.9).

(subroutine_declaration_statement name: (bareword) @name) @function
(method_declaration_statement name: (bareword) @name) @function

(class_statement name: (package) @name) @class

; `package Foo;` without a block covers its own line only.
(package_statement name: (package) @name) @module

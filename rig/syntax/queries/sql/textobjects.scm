; Named units for SQL, written for Rig.
; A table, a view and a type are types of the schema; `CREATE FUNCTION` and
; `CREATE PROCEDURE` are functions.  Each is named by the object's name, the
; last part of a qualified name (`shop.orders` is `orders`).

; A definition that captures a @name is a symbol of the buffer (ENGINE 5.9).
(create_table (object_reference name: (identifier) @name)) @type
(create_view (object_reference name: (identifier) @name)) @type
(create_materialized_view (object_reference name: (identifier) @name)) @type
(create_type (object_reference name: (identifier) @name)) @type
(create_function (object_reference name: (identifier) @name)) @function
(create_procedure (object_reference name: (identifier) @name)) @function

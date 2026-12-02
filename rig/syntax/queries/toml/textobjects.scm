; Named units for TOML, written for Rig.
; A table and an array of tables are sections, named by their headers.

; A definition that captures a @name is a symbol of the buffer (ENGINE 5.9).
(table [(bare_key) (dotted_key) (quoted_key)] @name) @section
(table_array_element [(bare_key) (dotted_key) (quoted_key)] @name) @section

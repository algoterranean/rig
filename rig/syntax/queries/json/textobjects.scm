; Named units for JSON, written for Rig.
; A definition that captures a @name is a symbol of the buffer (ENGINE 5.9).

; A key whose value is an object or an array is a section.
(pair key: (string (string_content) @name) value: [(object) (array)]) @section

; Named units for a Dockerfile, written for Rig.
; The grammar has no node that holds a whole stage, only its `FROM`
; instruction, so a stage that has a name (`FROM image AS name`) is a section
; that is its `FROM` line.  A stage with no name has no symbol.

; A definition that captures a @name is a symbol of the buffer (ENGINE 5.9).
(from_instruction as: (image_alias) @name) @section

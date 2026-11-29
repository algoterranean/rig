; Highlighting for JSON, written for Rig.
; Capture names are the editor's fixed vocabulary; each is also a face name.
; A later pattern wins over an earlier one for the same text.

(comment) @comment

(string) @string
(escape_sequence) @constant

(number) @number

[(true) (false) (null)] @constant

; A key, which is a string by its shape and a name by its place.
(pair key: (string) @type)

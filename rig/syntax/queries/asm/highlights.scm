; Highlighting for assembly, written for Rig.
; Capture names are the editor's fixed vocabulary; each is also a face name.
; A later pattern wins over an earlier one for the same text.

[(line_comment) (block_comment)] @comment

(string) @string

[(int) (float)] @number

(label) @function
(meta kind: (meta_ident) @decorator)
(instruction kind: (word) @keyword)
(reg) @type
["byte" "word" "dword" "qword" "ptr" "rel"] @keyword

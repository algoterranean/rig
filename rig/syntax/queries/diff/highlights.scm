; Highlighting for diffs, written for Rig.
; Capture names are the editor's fixed vocabulary; each is also a face name.
; A later pattern wins over an earlier one for the same text.

(comment) @comment

(addition) @string
(deletion) @constant

(location) @decorator
(command) @keyword
[(old_file) (new_file)] @type
(index) @comment
(file_change) @keyword
(similarity) @comment

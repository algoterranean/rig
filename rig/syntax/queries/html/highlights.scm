; Highlighting for HTML, written for Rig.
; Capture names are the editor's fixed vocabulary; each is also a face name.
; A later pattern wins over an earlier one for the same text.

(comment) @comment

(doctype) @decorator

(tag_name) @keyword
(erroneous_end_tag_name) @keyword

(attribute_name) @type
(quoted_attribute_value) @string
(attribute_value) @string

(entity) @constant

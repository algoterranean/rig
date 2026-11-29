; Highlighting for reStructuredText, written for Rig.
; Capture names are the editor's fixed vocabulary; each is also a face name.
; A later pattern wins over an earlier one for the same text.

(comment) @comment

(title) @bold
"adornment" @keyword

(emphasis) @italic
(strong) @bold
[(literal) (literal_block)] @string
[(reference) (standalone_hyperlink) (footnote_reference) (citation_reference) (substitution_reference)] @constant
(interpreted_text) @constant
(role) @function
(target) @decorator

(directive name: (type) @function)
(directive ".." @keyword)
(directive body: (body (content) @string))
(directive body: (body (options) @decorator))

"bullet" @keyword
(field_name) @type

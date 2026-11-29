; Highlighting for what is inside a paragraph of Markdown, written for Rig.
; Capture names are the editor's fixed vocabulary; each is also a face name.
; A later pattern wins over an earlier one for the same text.

(emphasis) @italic
(strong_emphasis) @bold
(strikethrough) @comment

(code_span) @string

[(link_text) (image_description)] @function
[(link_destination) (link_label) (link_title)] @string
[(uri_autolink) (email_autolink)] @string

(html_tag) @keyword

[(backslash_escape) (entity_reference) (numeric_character_reference)] @constant

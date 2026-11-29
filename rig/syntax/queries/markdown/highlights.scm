; Highlighting for Markdown's blocks, written for Rig.  What is inside a
; paragraph is another grammar's (markdown_inline), and what is inside a fence
; is the grammar's of the language the fence names: see injections.scm.
; Capture names are the editor's fixed vocabulary; each is also a face name.
; A later pattern wins over an earlier one for the same text.

(block_quote) @comment

[(atx_heading) (setext_heading)] @heading

[
  (list_marker_minus) (list_marker_plus) (list_marker_star)
  (list_marker_dot) (list_marker_parenthesis)
] @keyword
[(task_list_marker_checked) (task_list_marker_unchecked)] @constant

(thematic_break) @comment
(pipe_table_delimiter_row) @comment

; Text shown as it is.  A fence whose language has a grammar is put back in
; the default face and given that language's faces (injections.scm).
[(fenced_code_block) (indented_code_block)] @string
(info_string) @type

(link_reference_definition) @string
(link_reference_definition (link_label) @function)

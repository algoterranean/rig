; Highlighting for LaTeX, written for Rig.
; Capture names are the editor's fixed vocabulary; each is also a face name.
; A later pattern wins over an earlier one for the same text.

[(line_comment) (block_comment) (comment_environment)] @comment

(command_name) @function

; What names an environment, a section, a file or a label.
(begin name: (curly_group_text (text) @type))
(end name: (curly_group_text (text) @type))
(begin command: _ @keyword)
(end command: _ @keyword)
; A heading's own text.
(section text: (curly_group) @bold)
(subsection text: (curly_group) @bold)
(subsubsection text: (curly_group) @bold)
(chapter text: (curly_group) @bold)
(section command: _ @keyword)
(subsection command: _ @keyword)
(subsubsection command: _ @keyword)
(chapter command: _ @keyword)
(class_include command: _ @keyword)
(package_include command: _ @keyword)
(curly_group_path) @string
(curly_group_path_list) @string
(new_command_definition command: _ @keyword)
(label_definition command: _ @keyword)
(label_reference command: _ @keyword)
(citation command: _ @keyword)
(curly_group_text_list) @constant
(placeholder) @constant

[(inline_formula) (displayed_equation) (math_environment)] @string
(key_value_pair) @decorator

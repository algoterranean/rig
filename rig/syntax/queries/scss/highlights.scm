; Highlighting for SCSS, written for Rig.
; Capture names are the editor's fixed vocabulary; each is also a face name.
; A later pattern wins over an earlier one for the same text.

[(comment) (js_comment)] @comment

(string_value) @string

[(integer_value) (float_value)] @number
(color_value) @number

(plain_value) @constant

(property_name) @type

[(class_selector) (id_selector)] @function
(tag_name) @keyword
(pseudo_class_selector (class_name) @decorator)
(pseudo_element_selector (tag_name) @decorator)
(attribute_name) @type
(nesting_selector) @keyword

(function_name) @function
(mixin_statement name: (identifier) @function)
(include_statement (identifier) @function)

(variable) @constant

(at_keyword) @keyword
[
  "@media" "@import" "@charset" "@namespace" "@supports" "@keyframes"
  "@mixin" "@include" "@function" "@return" "@if" "@else" "@each" "@for"
  "@while" "@use" "@forward" "@extend" "@at-root" "@debug" "@warn" "@error"
] @keyword
(important) @keyword

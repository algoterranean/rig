; Highlighting for YAML, written for Rig.
; Capture names are the editor's fixed vocabulary; each is also a face name.
; A later pattern wins over an earlier one for the same text.

(comment) @comment

[(double_quote_scalar) (single_quote_scalar) (block_scalar)] @string
(escape_sequence) @constant

[(integer_scalar) (float_scalar)] @number
[(boolean_scalar) (null_scalar)] @constant

; A key of a mapping.
(block_mapping_pair key: (flow_node) @type)
(flow_pair key: (flow_node) @type)

[(anchor) (alias) (tag)] @decorator

["---" "..."] @keyword

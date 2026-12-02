; Named units for YAML, written for Rig.
; A definition that captures a @name is a symbol of the buffer (ENGINE 5.9).

; A key whose value is a mapping or a sequence is a section, named for the
; key; a key with a scalar or a block scalar is not.
(block_mapping_pair
  key: (_) @name
  value: [
    (block_node [(block_mapping) (block_sequence)])
    (flow_node [(flow_mapping) (flow_sequence)])
  ]) @section

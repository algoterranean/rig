; What can be folded in YAML, written for Rig (ENGINE 5.9).
; A node captured as @fold that covers more than one line folds from its
; first line to its last.  A key folds with the block under it, a block
; scalar (`|`, `>`) included.

[
  (block_mapping_pair value: (block_node))
  (block_sequence_item (block_node))
  (flow_mapping) (flow_sequence)
] @fold

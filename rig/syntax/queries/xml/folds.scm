; What can be folded in XML, written for Rig (ENGINE 5.9).
; A node captured as @fold that covers more than one line folds from its
; first line to its last.  There are no symbols: nothing in XML has a name
; that an outline would show, so there is no textobjects.scm.

[
  (Comment) (CDSect) (EmptyElemTag)
] @fold

; The white space before an end tag is a node of its own, so an element folds
; down to the node before it, and its end tag stays on show.
(element (content (_) @fold.end . (CharData) .)) @fold

; An element that holds one thing, a text, folds over its end tag as well.
(element (content . (_) .)) @fold

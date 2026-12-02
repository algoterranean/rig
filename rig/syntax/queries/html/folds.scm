; What can be folded in HTML, written for Rig (ENGINE 5.9).
; A node captured as @fold that covers more than one line folds from its
; first line to its last.  There are no symbols: nothing in HTML has a name
; that an outline would show, so there is no textobjects.scm.

(comment) @fold

; An element folds down to its last child, and its end tag stays on show.
; (The text of a `<script>` or `<style>` ends on the line of its end tag,
; which a fold of them hides along with it.)
(_ (_) @fold.end . (end_tag)) @fold

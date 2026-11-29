; Highlighting for TOML, written for Rig.
; Capture names are the editor's fixed vocabulary; each is also a face name.
; A later pattern wins over an earlier one for the same text.

(comment) @comment

(string) @string

[(integer) (float)] @number
[(local_date) (local_time) (local_date_time) (offset_date_time)] @number

(boolean) @constant

; A key, bare or dotted or in quotes.
(pair [(bare_key) (dotted_key) (quoted_key)] @type)

; The heading of a table: its name, which is the first thing in it.
(table . (_) @keyword)
(table_array_element . (_) @keyword)

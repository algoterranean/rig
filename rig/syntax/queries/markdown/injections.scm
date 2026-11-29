; The languages inside Markdown's blocks.

; A paragraph, a heading, a cell: marks of emphasis, code, links.
((inline) @injection.content
  (#set! injection.language "markdown_inline"))
((pipe_table_cell) @injection.content
  (#set! injection.language "markdown_inline"))

; A fence that names its language.
((fenced_code_block
  (info_string (language) @injection.language)
  (code_fence_content) @injection.content)
  (#set! injection.embedded "yes"))

((html_block) @injection.content
  (#set! injection.language "html"))

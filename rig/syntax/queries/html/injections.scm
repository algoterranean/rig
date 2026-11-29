; The languages inside HTML.
((script_element (raw_text) @injection.content)
  (#set! injection.language "javascript")
  (#set! injection.embedded "yes"))
((style_element (raw_text) @injection.content)
  (#set! injection.language "css")
  (#set! injection.embedded "yes"))

; Highlighting for Dockerfiles, written for Rig.
; Capture names are the editor's fixed vocabulary; each is also a face name.
; A later pattern wins over an earlier one for the same text.

(comment) @comment

[(double_quoted_string) (single_quoted_string) (json_string)] @string
(escape_sequence) @constant

[
  "ADD" "ARG" "AS" "CMD" "COPY" "ENTRYPOINT" "ENV" "EXPOSE" "FROM"
  "HEALTHCHECK" "LABEL" "MAINTAINER" "ONBUILD" "RUN" "SHELL" "STOPSIGNAL"
  "USER" "VOLUME" "WORKDIR"
] @keyword

(image_name) @type
(image_tag) @constant
(image_digest) @constant
(image_alias) @function
(expose_port) @number
(expansion) @constant
(env_pair name: (unquoted_string) @type)
(arg_instruction name: (unquoted_string) @type)
(label_pair key: (unquoted_string) @type)
(param) @decorator

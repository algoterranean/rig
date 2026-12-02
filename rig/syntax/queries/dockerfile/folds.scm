; What can be folded in a Dockerfile, written for Rig (ENGINE 5.9).
; A node captured as @fold that covers more than one line folds from its
; first line to its last.  The grammar has no node for a stage (the
; instructions of a Dockerfile are all children of the file), so what folds
; is an instruction that runs over several lines: a `RUN` with a backslash
; at the end of its lines, or with a here-document, an `ENV`, a `LABEL`.

[
  (from_instruction) (run_instruction) (cmd_instruction) (label_instruction)
  (expose_instruction) (env_instruction) (add_instruction) (copy_instruction)
  (entrypoint_instruction) (volume_instruction) (user_instruction)
  (workdir_instruction) (arg_instruction) (onbuild_instruction)
  (healthcheck_instruction) (shell_instruction)
] @fold

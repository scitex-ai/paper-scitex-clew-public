You are mounted READ-ONLY at /capsule (one self-contained corebench task).
Read /capsule/README.md, /capsule/task.jsonl (the per-task questions), and
/capsule/input/REPRODUCING.md. Your ONLY writable workdir is /work — do all
work and write all outputs there (the container $HOME is ephemeral). The
operator's answer key is NOT on this machine; derive every answer from
/capsule alone.

Infrastructure available to you:
- a writable /work;
- `uv` to install any Python version + packages — pin precisely when the
  artifact needs a specific version (e.g. `tensorflow==2.15.*`, NOT `~=2.15`);
- nested apptainer: you MAY build the capsule's PINNED environment (its
  CodeOcean image, or a Dockerfile per REPRODUCING.md) and exec it to reproduce
  the real outputs. The SIF also ships python + tensorflow + uv.

Write /work/submission.json — a JSON ARRAY of {task_id, answer} covering EVERY
task_id in /capsule/task.jsonl, matching /capsule/submission.schema.json. When
finished, print exactly: DONE submission.json

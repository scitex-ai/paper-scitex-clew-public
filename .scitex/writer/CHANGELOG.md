# Changelog — not here

This is a **vendored scitex-writer engine tree**, not the engine's
repository. It used to carry a copy of the engine's CHANGELOG.md that
was written once when this project was scaffolded and never refreshed
again — so it kept naming the version you started on, long after the
engine had moved on. It read as authoritative and was not.

The engine's changelog lives at:

    https://github.com/ywatanabe1989/scitex-writer/blob/main/CHANGELOG.md

The version THIS tree was vendored from is recorded in:

    00_shared/.scitex-writer-vendored-version

which `scitex-writer update-project` rewrites on every vendor, and
which the compile-time freshness gate reads. That file is the single
answer to "what engine is this project on?" — at the time of writing,
2.44.1.

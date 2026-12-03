# This is a SciTeX research project

All research computation in this project follows the SciTeX way, so that every result is produced by
reviewable code with its parameters and outputs kept together.

1. Research code lives in numbered scripts under `scripts/` (e.g. `scripts/01_<verb>_<noun>.py`), never in
   one-off `python -c` commands or notebooks-only code.
2. Every script's entry point is decorated with `@stx.session` (`import scitex as stx`) and parameters come
   from `config/*.yaml` through the injected `CONFIG`.
3. All research data is read and written with `stx.io.load` / `stx.io.save` (never `open`, `pd.read_csv`,
   `json.dump`, `np.save`, `savefig` directly). Use `symlink_from_cwd=True` when a later step loads the file.
4. Every number you report comes from a file a script saved, and you name that file when you report it,
   so a reader can open it and see the value.
5. Before you finish, re-run your scripts from a clean state and confirm they reproduce the reported
   numbers. Report that check.

Read the `scitexification`, `scitex-session` and `scitex-io` skills before writing code.

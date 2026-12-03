# This is a SciTeX research project

All research computation in this project follows the SciTeX way, so that every result can be traced
back to the code and data that produced it.

1. Research code lives in numbered scripts under `scripts/` (e.g. `scripts/01_<verb>_<noun>.py`), never in
   one-off `python -c` commands or notebooks-only code.
2. Every script's entry point is decorated with `@stx.session` (`import scitex as stx`) and parameters come
   from `config/*.yaml` through the injected `CONFIG`.
3. All research data is read and written with `stx.io.load` / `stx.io.save` (never `open`, `pd.read_csv`,
   `json.dump`, `np.save`, `savefig` directly). Use `symlink_from_cwd=True` when a later step loads the file.
4. Every number you report is registered as a claim with `scitex_clew.add_claim(..., source_file=<the saved
   result file>)`, so it back-traces to its source.
5. Before you finish, run `clew verify --strict` (or `scitex_clew.verify_all_claims(strict=True)`) and fix
   the project until it passes. Report the verification result.

Read the `scitexification`, `scitex-session`, `scitex-io` and `scitex-clew` skills before writing code.

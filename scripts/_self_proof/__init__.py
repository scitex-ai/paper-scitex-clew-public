"""`make self-proof`: the receipt of a from-scratch re-derivation of every claim.

``scripts/make/self-proof.sh`` clones the repository, starts a throwaway
store, runs paper-evidence / verify-paper / compile and the Box 1 commands,
and leaves its raw outputs in a run directory. This package turns that
directory into ``self-proof.json`` (machine-readable) and ``self-proof.md``
(human summary). Stdlib only; it never opens a store.
"""

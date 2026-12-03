# Legacy supplementary sources (not built)

Moved here on 2026-11-25 by the manuscript rewrite. The former supplementary
described the SciTeX ecosystem paper (tamper trials, I/O formats, MCP tools,
compilation options), and three figure captions (`01_eeg_signal_comparison`,
`03_ripple_distributions`, `05_case_study`) came from another paper. None of it
tests E1-E5.

Known error kept on record: `contents/results.tex` S5 says "Nineteen of the 20
tested formats passed ... (19/27)" and "the remaining 8 formats are
intentionally asymmetric". The evidence (`data/exp_round_trip_io/summary.json`)
has 27 both-direction formats, 20 tested, 19 passed, 1 error, 7 skipped, and
the producing run exited 1. Rewrite from the summary before reusing it.

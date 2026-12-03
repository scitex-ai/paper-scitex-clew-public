"""Solver runs launched through scitex-agent-container (SAC).

The operator's ruling (2026-11-18): solver agents are launched through SAC,
which owns permissions and scope (group ``solver`` = non-bypassable jail).
This package is the thin driver around ``sac agents start|stop|delete``;
arm definitions, the store pin, the environment assertion and the
manipulation check are shared with scripts/_runner.
"""

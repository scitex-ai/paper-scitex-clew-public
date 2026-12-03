# E4 sealed review server probe

A synthetic reference report was staged read-only in the pinned solver
image, `solver-59f88c8c2b5d.sif`. SAC 0.42.0 ran a Python MCP client with
`sac sandbox exec`, an empty egress allowlist, and a temporary run root.
The client started the image's `scitex-live-paper mcp start` command over
stdio. The environment contained no store DSN or PostgreSQL credentials.

The client initialized the server, listed the tools, requested the review
packet, and fetched one of the synthetic claims by its registered ID. Both
tool responses passed the packet and identity checks. The supervisor
finalized run `20261120T211413Z-74353a` with exit code 0 and no allowed
egress. Four loopback DNS requests were blocked.

This probe covers the MCP transport and review tools in the sealed solver
image. The protocol probe used no model and no held-out material.

## Live Hermes qualification

A second run used the normal SAC reader adapter with the pinned
Muse Spark 1.3 configuration and the same synthetic evidence report.
SAC 0.42.0 used a dedicated Python installation under scratch. The
recorded run `r8239ff506738` reached `DONE` in 10 seconds and finalized
after the normal runner stop. Its tool-call log contains both the review
and individual claim requests. The answer matches the requested claim ID
and its supported state. The staged report and collected report have
identical bytes.

This qualifies the store-free MCP launch in the synthetic Hermes reader.
It supplies no observations for the readability study.

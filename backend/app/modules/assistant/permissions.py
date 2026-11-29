"""Permission keys of the Assistant module, and the read permissions its tools need.

The tools run with the asking user's permissions: a Discovery tool needs Discovery read and a
Risk tool needs Risk read. Those two keys belong to the other modules; they are only named
here (as strings), never imported.
"""

USE = "assistant.use"
MANAGE = "assistant.manage"

DISCOVERY_READ = "discovery.read"
RISK_READ = "risk.read"

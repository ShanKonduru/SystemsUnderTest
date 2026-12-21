"""Harbor demo AUT - monitoring API (DESIGN.md section 8).

Read-only view of the claims pipeline: the SQLite database, the MSMQ queues and the
Windows services. The only write is the demo POST /api/claims, which sends a ClaimSubmit
to harbor.claims.intake exactly as an external system would.
"""

__version__ = "1.0.0"

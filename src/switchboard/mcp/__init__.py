"""The boundary between the agents and the store's two systems, as two MCP servers.

Who is asking, and with what authority, is decided here by a signed token and never by a tool
argument. A model cannot claim another customer's email address, the specialist role or an
idempotency key, because no tool has a parameter for any of them.
"""

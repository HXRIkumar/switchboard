"""Serve one of the MCP servers over HTTP: `python -m switchboard.mcp commerce --port 8201`."""

from __future__ import annotations

import argparse

import uvicorn

from fernhill.commerce.service import CommerceService
from fernhill.db import Database
from fernhill.helpdesk.service import HelpdeskService
from fernhill.ports import InProcessCommerce, InProcessHelpdesk
from switchboard.config import get_settings
from switchboard.mcp.servers import commerce_server, helpdesk_server

parser = argparse.ArgumentParser()
parser.add_argument("server", choices=["commerce", "helpdesk"])
parser.add_argument("--host", default="127.0.0.1")
parser.add_argument("--port", type=int, default=8201)
args = parser.parse_args()

settings = get_settings()
db = Database(str(settings.data_dir / f"fernhill-{args.server}.db"))
if args.server == "commerce":
    server = commerce_server(InProcessCommerce(CommerceService(db)), settings.mcp_jwt_secret)
else:
    server = helpdesk_server(InProcessHelpdesk(HelpdeskService(db)), settings.mcp_jwt_secret)
uvicorn.run(server.http_app(stateless_http=True, json_response=True), host=args.host, port=args.port)

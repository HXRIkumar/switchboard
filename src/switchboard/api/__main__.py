"""`python -m switchboard.api [--host HOST] [--port PORT]`"""

import argparse

import uvicorn

from switchboard.api import create_app

parser = argparse.ArgumentParser()
parser.add_argument("--host", default="127.0.0.1")
parser.add_argument("--port", type=int, default=8000)
args = parser.parse_args()
uvicorn.run(create_app(), host=args.host, port=args.port, timeout_graceful_shutdown=3)

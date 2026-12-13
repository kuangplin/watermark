#!/bin/sh
# Use the lab's existing MCP environment. Only the child tool process opens DuckDB.
set -eu
here=$(CDPATH='' cd "$(dirname "$0")" && pwd)
exec "$here/../Watermark-Lab/.agent/bin/python" "$here/mcp_server.py"

#!/bin/sh
set -eu
lab=$(CDPATH='' cd "$(dirname "$0")" && pwd)
. "$lab/env.sh"
exec "$lab/.agent/bin/python" "$lab/agent.py"

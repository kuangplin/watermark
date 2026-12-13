#!/bin/bash
# The hook exports only tracked inputs. Full runs build a new private Watermark project.
set -euo pipefail
cd "$(dirname "$0")/.."
mode=${1:-full}
case "$mode" in fast|full|browser) ;; *) echo "Usage: $0 [fast|full|browser]" >&2; exit 2 ;; esac
py="$PWD/.venv/bin/python"
for script in meridian/*.sh; do bash -n "$script"; done
"$py" -m ruff check --target-version py39 --select F,E4,E7,E9,I meridian
"$py" -m ruff format --line-length 106 --target-version py39 --check meridian
node_modules/.bin/prettier --check --print-width 110 'meridian/web/*.{tsx,ts,mts,css}'
"$py" -m mypy --exclude '(mcp_server|test_mcp)\.py' meridian
"$py" -m meridian.course
tests=(meridian.tests.test_offline meridian.tests.test_tools)
if [[ "$mode" = fast ]]; then
    "$py" -m unittest "${tests[@]}"
    exit
fi
export COVERAGE_RCFILE="$PWD/meridian/coverage.ini" COVERAGE_FILE="$PWD/meridian/.coverage"
"$py" -m coverage run -m unittest -v "${tests[@]}" meridian.tests.test_live
"$py" -m coverage report
agent="$PWD/Watermark-Lab/.agent/bin/python"
"$agent" -m mypy --python-version 3.12 --strict meridian/mcp_server.py meridian/test_mcp.py
"$agent" meridian/test_mcp.py
if [[ "$mode" = browser ]]; then node meridian/web/review.mts; fi

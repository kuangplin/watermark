#!/bin/zsh
set -eu
lab="${0:A:h}"
source "$lab/env.sh"
watermark semantic discover returns_analytics
watermark semantic query returns_analytics --metric returned_units --group-by store
watermark semantic ontop returns_analytics
"$lab/.agent/bin/python" "$lab/test_agent.py"
echo "Finished. See README.md for the exercises."

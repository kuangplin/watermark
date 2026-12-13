#!/bin/zsh
set -eu
cd "${0:A:h}"
url='http://127.0.0.1:8765/#department'
if curl -fsS http://127.0.0.1:8765/ 2>/dev/null | grep -q 'Graph Lab'; then
  open "$url"
else
  (for count in {1..60}; do
     if curl -fsS http://127.0.0.1:8765/ 2>/dev/null | grep -q 'Graph Lab'; then open "$url"; exit; fi
     sleep 0.25
   done) &
  echo "Keep this window open for Graph Lab. Press Control-C to stop."
  exec .venv/bin/python server.py
fi

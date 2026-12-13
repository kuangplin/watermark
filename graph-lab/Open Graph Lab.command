#!/bin/zsh
set -e
cd "${0:A:h}"
url=http://127.0.0.1:8765
if ! curl -fsS "$url" 2>/dev/null | grep -q 'Graph Lab'; then
  if [[ ! -x .venv/bin/python ]]; then
    python3 -m venv .venv
    .venv/bin/python -m pip install -r requirements.txt
  fi
  (for count in {1..60}; do
     if curl -fsS "$url" 2>/dev/null | grep -q 'Graph Lab'; then open "$url"; exit; fi
     sleep 0.25
   done) &
  echo "Graph Lab runs while this window is open. Press Control-C to stop."
  exec .venv/bin/python server.py
else
  open "$url"
fi

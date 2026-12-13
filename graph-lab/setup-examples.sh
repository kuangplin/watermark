#!/usr/bin/env bash
# Provision the checked-in examples without regenerating contracts or replacing existing releases.
set -euo pipefail
cd "$WATERMARK_HOME/graph-lab"
lab=$PWD
py="$lab/.venv/bin/python"
host="$WATERMARK_HOME/.venv/bin/python"
if [[ -f Retail/checkout.txt && ! "$(cat Retail/checkout.txt)" -ef "$WATERMARK_HOME" ]]; then
    echo "Retail/checkout.txt selects another framework. Review it before continuing." >&2
    exit 1
fi
printf '%s\n' "$WATERMARK_HOME" > Retail/checkout.txt

publish() {
    local name=$1 metric=${2:-} state
    echo "Checking $name in $PWD"
    state=$(watermark status "$name" | "$py" -c '
import json, sys
s = json.load(sys.stdin)
if s["report_error"] or s["incidents"] or (s["active"] and s["changed"]):
    sys.exit("Review existing publication with watermark status " + s["pipeline"])
print("existing" if any(s[k] is not None for k in ("active", "generation", "latest", "report")) else "new")')
    if [[ $state == new ]]; then
        if [[ $name == store_returns ]]; then
            (cd "$WATERMARK_HOME" && "$host" -c 'from demo.store_returns.seed import seed; import sys; seed(sys.argv[1])' "$OLDPWD/.watermark/local/sources/store_returns.sqlite")
        fi
        watermark run "$name" >/dev/null
    fi
    watermark verify "$name" --env local >/dev/null
    if [[ -n $metric ]]; then
        local active
        active=$(watermark semantic catalog | "$py" -c 'import json,sys; print(sys.argv[1] in json.load(sys.stdin)["products"])' "$metric")
        if [[ $active == False ]]; then
            watermark semantic deploy "$metric" --follow >/dev/null
        fi
        watermark semantic discover "$metric" >/dev/null
    fi
}
(
    cd Retail/project
    for name in sales returns inventory; do publish "$name" "${name}_analytics"; done
)
(
    cd Watermark-Lab/project
    publish store_returns returns_analytics
)
if [[ ! -e Watermark-Lab/env.sh ]]; then
    {
        printf 'export PATH=%q:"$PATH"\n' "$WATERMARK_HOME"
        printf 'export JAVA_HOME=%q\nexport ONTOP_CLI=%q\n' "$JAVA_HOME" "$ONTOP_CLI"
        printf 'cd %q\n' "$lab/Watermark-Lab/project"
    } > Watermark-Lab/env.sh
fi
Watermark-Lab/.agent/bin/python Watermark-Lab/test_agent.py
(
    cd Retail/department/project
    for folder in pipelines/*; do publish "${folder##*/}"; done
    cd ..
    "$py" run.py
)

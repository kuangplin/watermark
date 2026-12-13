#!/bin/bash
# The hook runs in an exported index with only development dependencies linked.
set -euo pipefail
cd "$(dirname "$0")/../.."
mode=${1:-full}
case "$mode" in fast|full|browser) ;; *) echo "Usage: $0 [fast|full|browser]" >&2; exit 2 ;; esac
py="$PWD/.venv/bin/python"
# Keep our own warnings visible while RDFLib 7.1 uses pyparsing's older method names.
export PYTHONWARNINGS="${PYTHONWARNINGS:-ignore::DeprecationWarning:rdflib.plugins.sparql.parser,ignore::DeprecationWarning:rdflib.plugins.sparql.parserutils,ignore::DeprecationWarning:pyparsing.util}"
for script in .githooks/pre-commit Retail/department/*.sh; do bash -n "$script"; done
"$py" docs/check_links.py
"$py" -m mypy
(cd Retail && "$py" -m mypy --strict build.py changes.py tools.py)
"$py" evaluate.py
"$py" -m unittest test_lab
node_modules/.bin/tsc
node node_modules/vite/bin/vite.js build
(
    cd Retail/department
    "$py" -m mypy contracts.py graph.py gate.py publish.py run.py test*.py
    if [[ "$mode" = fast ]]; then
        # The reviewed runner reads a launcher path during import. Always isolate that
        # setting so the hook, CI and a portable copy need no configured checkout.
        temp=$(mktemp -d)
        trap 'rm -rf "$temp"' EXIT
        mkdir "$temp/department"
        cp *.py *.yaml *.sql *.rq *.ttl *.sig *.pem approved.json cutoffs.json versions.json fixture.json "$temp/department/"
        ln -s "$PWD/project" "$temp/department/project"
        printf '%s\n' "$temp/unused" > "$temp/checkout.txt"
        cd "$temp/department"
        "$py" -m unittest test_department.Offline
        exit
    fi
    if [[ -n "${AIRFLOW_PYTHON:-}" ]]; then
        "$py" -m mypy --python-executable "$AIRFLOW_PYTHON" schedule.py mac_runner.py
    fi
    # The recovery test owns the local writer lock. Never parallelize with a refresh.
    "$py" -m coverage erase
    "$py" -m coverage run -m unittest -v test_department test_publish
    "$py" -m coverage combine
    "$py" -m coverage report -m
)
bash meridian/check.sh "$mode"
if [[ "$mode" = browser ]]; then
    node review.mts
fi

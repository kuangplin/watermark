# scripts

Development checks, installation and formatting commands.

## Directory map

| Entry | Purpose |
|---|---|
| [setup](setup) | Bootstrap and verify the local lab, agent tools and optional scheduler. |
| [check-coverage](check-coverage) | Runs the Python suite and enforces framework and project coverage. |
| [check-staged](check-staged) | Validates the Git index as an isolated candidate. |
| [check-types](check-types) | Runs mypy across all authored Python in the checkout. |
| [coverage.ini](coverage.ini) | Records branches and subprocesses, including CLI calls. |
| [format-assets](format-assets) | Checks or formats web assets and configuration files. |
| [format-code](format-code) | Runs the repository formatting and documentation checks. |
| [git_gate.py](git_gate.py) | Run Watermark's fast checks against the content Git will commit. |
| [install-git-hooks](install-git-hooks) | Installs the repository-managed Git hook. |
| [install-runtime](install-runtime) | Installs pinned local container tooling on Apple Silicon. |

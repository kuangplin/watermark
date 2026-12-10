# Keep operator documentation aligned with public interfaces
- [x] Reproduce staged interface/document drift with an isolated Git hook.
  Baseline .venv/bin/python -m unittest discover -s tests -p test_git_gate.py -k staged_interface failed because the staged launcher changed while Git's gate returned success with empty diagnostics.
- [x] Check concrete interface references in each selected tree; update operator guides and instructions.
  Reviewed AGENTS.md and docs/verification.md for per-change review and remediation; added checked reference sections to docs/{contracts,operations,setup}.md.
- [x] Verify focused tests and working-tree checks.
  Ten real-index/hook tests passed, including changed CLI defaults, validator field names and partial staging of the setup guide. scripts/format-code reported no diagnostics. scripts/check-staged reported an empty real index; isolated hook tests exercised staged changes.

# Enforce source formatting and documentation
- [x] Apply deterministic formatting across authored source files
  Working-tree and staged checks both returned zero diagnostics. Both demo products passed independent verification.
- [x] Enforce Python and SQL documentation
  Negative tests reject absent docstrings, including on private methods and tests, and SQL without a purpose header. Generated product files pass.
- [x] Enforce architectural dependency direction
  The checker now rejects all nine baseline violations and accepts all five permitted examples. Shared row typing lives in the pipeline core.
- [x] Verify the repository and both example products
  The project owner confirmed completion on 2026-12-10.

# Ownership test vectors

One directory per case, shared with the platform's `osp` tests: `arguments.json` holds the recipe
arguments (`argv`) and, for a refused edit, the expected `error` fragment; `input/` holds
`catalog-info.yaml` and `CODEOWNERS` before the edit; `expected/` holds both after it, byte for byte.
A case without `expected/` must leave both files unchanged.

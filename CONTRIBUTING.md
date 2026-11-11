# Contributing

Placeholder: contribution terms will be set when the repository is licensed and opened.

For now (internal):

- Branch from `main` and open a PR.
- Before a PR: `uv run ruff check .` and `uv run pytest -q` (both run in CI, $0, offline).
- No model calls, VMs or paid runs in tests or CI. Paid runs go through the cost guard with an
  explicit `--cap-usd`, and only with an approved budget.
- Never commit run data (run dirs, transcripts, `index.jsonl`), keys, `.env` files, fleet state
  or benchmark data. Benchmark data is fetched at setup from pinned upstream commits.
- Never change a pre-registered document under `prereg/`: its sha256 is pinned in a config.
  Register a new document instead.
- Keep paths configurable (an env var with a documented default); no user-home paths, hostnames
  or site-specific cloud names in code.

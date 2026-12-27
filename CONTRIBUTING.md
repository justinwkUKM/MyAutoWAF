# Contributing to MyAutoWAF

Thank you for helping improve **MyAutoWAF**. This repository is an open-source, hands-on laboratory for building, evaluating, and safely deploying stateful web application firewall policies.

## Branch roles

MyAutoWAF uses two long-lived branches with distinct responsibilities:

- **`main`** — Course lessons (`lessons/`), deterministic synthetic traffic generator (`scripts/generate_traffic.py`), the live local teaching proxy and *Forma* demo storefront (`deployment/`, `storefront/`), and generator/deployment checks (`tests/`). Student practice notes live in `practice/` (gitignored).
- **`solutions`** — Complete pure-Python reference implementation (`myautowaf/`), benchmark/capstone code, walkthroughs, and full acceptance tests.

Target **`main`** for lesson improvements, synthetic generator changes, deployment lab fixes, and documentation updates. Target **`solutions`** only when updating the reference implementation or its acceptance suite. Keep `main` free of reference answers that spoil student assignments.

## Opening issues

Before opening a pull request for a substantial change, open an issue describing:

- The lesson, script, or deployment component affected.
- Expected vs. observed behavior (include exact commands, Python version, and OS if reporting a bug).
- For curriculum or benchmark changes, how the change preserves reproducibility and clear separation between simulated and live behavior.

## Pull request guidelines

1. Fork the repository and create a focused branch off `main` (or `solutions` for reference code).
2. Keep pull requests scoped to one logical change.
3. Run the test suite locally before pushing:
   ```bash
   PYTHONPATH=. .venv/bin/pytest -v
   ```
   (Matches CI’s `PYTHONPATH=. pytest -q tests` command.)
4. If you edited Markdown files, verify that all relative links resolve cleanly (the same check runs in `.github/workflows/ci.yml`).
5. If you modified `deployment/` or `storefront/`, run `bash -n deployment/deploy-cloud.sh` and `python tests/check_deployment.py` when Docker is available.

## Data hygiene and secrets

- **Never commit secrets, credentials, API keys, cloud project IDs, or private certificates.**
- **Never commit real production traffic logs, customer IP addresses, or live site captures.** All fixtures, examples, and tests must use deterministic synthetic data (`scripts/generate_traffic.py`) or clearly fictional placeholder values.
- Do not commit files from `practice/` or `generated/` — keep personal lab notes and generated artifacts out of pull requests.

## Security issues

Do **not** open a public issue or pull request for security vulnerabilities. Follow the private reporting process in [`SECURITY.md`](SECURITY.md).

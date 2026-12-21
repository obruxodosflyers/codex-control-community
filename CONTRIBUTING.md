# Contributing

1. Never commit real account data, credentials, databases or OAuth links.
2. Create a virtual environment and install `.[dev]`.
3. Run `python -m pytest -q` and `python -m ruff check src tests`.
4. Keep authentication on official Codex mechanisms and include tests for migrations and failures.
5. Report security issues privately as described in `SECURITY.md`.

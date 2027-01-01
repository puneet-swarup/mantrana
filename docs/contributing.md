# Contributing

The full guide is [CONTRIBUTING.md](https://github.com/puneet-swarup/mantrana/blob/main/CONTRIBUTING.md)
in the repository. This page is the short version.

## Setup and checks

```bash
pip install -e ".[dev]"

pytest -q                              # the test suite
ruff check src tests main.py           # lint
ruff format --check src tests main.py  # formatting
mypy src main.py                       # types (strict)
mkdocs build --strict                  # this site (pip install mkdocs-material)
python scripts/check_links.py          # every Markdown link and #anchor resolves
```

CI runs the tests on Python 3.10, 3.11 and 3.12; a pull request is merged only
when every job is green.

## Commits and pull requests

- [Conventional Commits](https://www.conventionalcommits.org/): `feat:`, `fix:`,
  `test:`, `docs:`, `ci:`, `refactor:`, `chore:`.
- Branch from `main`, keep the pull request small, fill in the template.
- A change to behaviour updates the README, the docs page and `CHANGELOG.md` in
  the same pull request.

## Rules the codebase depends on

- Config-driven: no model names, prompts or role lists in Python.
- The orchestrator depends on the `ModelClient` protocol only.
- forge-agent stays an independent tool — see
  [ADR 0001](adr/0001-boundary.md).
- A decision gets an ADR in `docs/adr/`, with the alternative it rejected.
- A bug fix comes with a test that fails without it; tests never touch the
  network.
- No secrets in the repository.

Security problems go through [SECURITY.md](https://github.com/puneet-swarup/mantrana/blob/main/.github/SECURITY.md),
not a public issue.

By taking part you agree to the [Code of Conduct](https://github.com/puneet-swarup/mantrana/blob/main/CODE_OF_CONDUCT.md).

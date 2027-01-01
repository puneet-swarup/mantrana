# Contributing to Mantrana

Thanks for taking the time to contribute. This guide covers the setup, the
checks a pull request has to pass, and the few rules the codebase depends on.

## Setup

Python 3.10 or newer.

```bash
git clone https://github.com/puneet-swarup/mantrana.git
cd mantrana
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
```

That installs the package, the dev tools (pytest, ruff, mypy) and the two
runtime dependencies (`pyyaml`, `pydantic`).

Run the council without any model — no browser, no API key, under a second:

```bash
python main.py
python main.py --workspace loan_management   # a named workspace profile
```

`python main.py --live` drives a real model through
[forge-agent](https://github.com/puneet-swarup/forge-agent), which has to be on
`PATH`; see the README.

## Checks

Every pull request runs these, and so should you before you push:

```bash
pytest -q                              # the test suite
ruff check src tests main.py           # lint
ruff format --check src tests main.py  # formatting
mypy src main.py                       # types (strict)
mkdocs build --strict                  # the docs site (pip install mkdocs-material)
python scripts/check_links.py          # every Markdown link and #anchor resolves
```

CI runs the tests on Python 3.10, 3.11 and 3.12. A pull request is merged only
when every job is green.

## Where things live

| Path | What |
|---|---|
| `src/mantrana/` | the engine: loop, router, agents, session, clients, contract, artifacts, workspace |
| `config/` | the default workspace: `council.yaml`, `models.yaml` |
| `prompts/` | the moderator protocol and the role catalog |
| `workspaces/<name>/` | a named workspace: its own `council.yaml`, roles, outcome, templates |
| `tests/` | the test suite |
| `docs/` | architecture, phases, ADRs |

## Rules the codebase depends on

- **Config-driven.** No model names, prompts or role lists in Python. A new
  role is a Markdown file plus a `council.yaml` stanza; a new model is a
  `models.yaml` entry.
- **The orchestrator depends on the `ModelClient` protocol only.** A new client
  is a class with `query`, `is_available` and `close`; nothing else changes.
- **forge-agent stays an independent tool.** It is not a mantrana component: no
  mantrana-shaped contracts, flags or sentinels in it. The boundary is
  [ADR 0001](docs/adr/0001-boundary.md).
- **Decisions get an ADR.** A change to a boundary, a format or a stored
  artifact gets a short record in `docs/adr/` with the alternative it rejected.
- **Tests prove the change.** A bug fix comes with a test that fails without it;
  a behaviour change comes with a test for the new behaviour. Tests never touch
  the network — use `FakeClient` and `tmp_path`.
- **No secrets in the repository**, ever — not in code, not in a test, not in a
  transcript or a commit message.

## Commits

[Conventional Commits](https://www.conventionalcommits.org/): a type, an optional
scope, then what changed and why.

```
feat: stage 3 — workspace profiles, the response contract, and artifacts
fix: the stage 3 review findings
test: pin the broken-pipe reap and the late stderr drain
docs: architecture covers the workspace layer
ci: fix the empty docs workflow (mkdocs build) and dedupe mkdocs.yml
```

Types in use: `feat`, `fix`, `test`, `docs`, `ci`, `refactor`, `chore`.
Keep one idea per commit.

## Pull requests

1. Branch from `main` — `feat/<topic>`, `fix/<topic>`, `docs/<topic>`.
2. Keep it small enough to review in one sitting.
3. Fill in the pull request template: what changed, why, and what you ran.
4. Make sure the checks above pass locally before you push.
5. Wait for CI. If a job fails, fix it rather than re-running it.
6. A change to behaviour updates the docs in the same pull request: the README,
   the relevant page under `docs/`, and `CHANGELOG.md`.

## Reporting a bug or asking for a feature

Open an issue with the form — the bug report asks for what you ran, what you
expected and what happened instead. Include the `Transcript:` path the run
printed when there is one; the transcript is the most useful thing you can send.

**Security problems go through [SECURITY.md](.github/SECURITY.md)**, not a public
issue.

## Code of conduct

By taking part you agree to the [Code of Conduct](CODE_OF_CONDUCT.md).

## License

Contributions are licensed under the Apache License 2.0, the same as the
project.

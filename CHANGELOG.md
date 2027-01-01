# Changelog

All notable changes to Mantrana are documented here. Format follows Keep a Changelog. Versioning follows Semantic Versioning.

## [Unreleased]

### Added
- **Routing switch (stage 4)**: `loop.routing: dynamic | fixed` and
  `loop.fixed_panel` in `council.yaml`. In `fixed` the same panel speaks every
  round and the moderator is called once, to synthesise; a fixed routing with no
  panel (or an unknown role) is a config error.
- **Routing evidence set**: `evals/routing_problems.yaml` (20 real problems) and
  `scripts/routing_eval.py`, which runs both modes per problem and scores one
  metric — did a routed role add a distinct claim the fixed panel would have
  missed? `docs/routing-evidence.md` states the method, the pre-registered
  decision gate and what the dry run does and does not show.
- **Workspaces**: `workspaces/<name>/` holds a workspace's own `council.yaml`,
  role mandates, outcome profile and artifact templates; `--workspace <name>`
  selects it (`config/` + `prompts/` remain the `default` workspace). One
  example ships: `workspaces/loan_management/`.
- **Response contract**: `contract: [POSITION, RISKS, RECOMMENDATION,
  CONFIDENCE]` on a role asks for a sectioned reply; `contract.parse_sections`
  reads it back and `Ledger.from_log` collects the council's positions,
  critiques, risks, recommendations and confidence. An unknown section name in
  `contract:` is a config error; an unknown header in a reply opens its own
  section instead of joining the one above.
- **Artifacts**: an outcome profile (`outcomes/<id>.json`) names the templates;
  the run renders them with `string.Template` and writes `ledger.json` and
  `artifacts/<output>` into the session directory. `final.md` is written first,
  so an artifact error is a SYSTEM line, not a lost synthesis.
- **Sessions on disk**: every run writes `sessions/<timestamp>-<slug>/` —
  `session.json`, `transcript.jsonl` and `transcript.md` appended as the run
  goes, `final.md` on a completed run. `--sessions-dir` chooses the root.
- **Chat threads**: `ForgeChatClient` keeps one `forge-agent --chat` process per
  role for the whole session; a role's first turn sends its mandate, the problem
  and the debate so far, later turns send only the entries since its last turn.
  `chat: false` in models.yaml keeps the one-shot `--ask` path.
- **Visible by default**: the browser window is the debate (`headless: true` in
  models.yaml for CI).
- **Human in the loop**: `--interactive` pauses between rounds — guidance is
  appended as `[HUMAN]`, `quit` stops the run and leaves the transcript.
- `ForgeAgentClient`: one prompt in on stdin, one reply out on stdout, through
  `forge-agent --ask` (browser chat UI, no API key).
- `build_clients()` — the council now honours the `model:` names in `config/council.yaml`.
- `main.py --live` runs the council through the configured clients; the default stays the fake script.
- ADR 0001: engine/transport boundary and the workspace layer. ADR 0003:
  workspace profiles, the response contract and artifacts.
- Router: parametric targets (`@SME-payments`), whole-word invariant keywords,
  invariant order preserved, invariants enforced on every round.
- `extract_final(strict=True)` raises `MissingFinalError` instead of echoing a routing line.

### Fixed
- The forge clients start their child in its own process group and kill the
  group: a timeout or an oversized reply no longer leaves a Chromium behind.
- Child stderr quoted in an error is redacted (tokens, keys, passwords) and
  truncated to 200 characters before it reaches the terminal or CI logs.
- A reply over the 8 MiB line limit, a non-JSON line, a non-object line and an
  id mismatch all discard the child, so the next query starts clean.
- The role catalog reached the moderator twice and every agent received it; now the moderator sees it once and agents not at all.
- `max_turns` is checked inside the per-target loop, so the turn budget can actually stop a round.
- A `@CODER` route no longer fabricates a CODER log entry or drops the other targets.
- An unknown role is logged `UNAVAILABLE` and the council continues; a missing *agent* client is skipped instead of raising `KeyError` (a missing moderator client still raises).
- Package imports use `mantrana.*` (tests: `pythonpath = ["src"]`).

### Removed
- `config/sites/*.yaml` (dead browser selectors — forge-agent owns the browser).
- Dead config: `fallback_model`, `loop.pin`, `alarms`.

### Documentation
- `scripts/check_links.py`: every relative Markdown link and `#anchor` in the repo
  must resolve; run in CI as the `links` job.
- Architecture, phases, and changelog documentation.
- mkdocs configuration for the documentation site (theme/nav deduplicated; `mkdocs build --strict` in CI).


## [0.0.1] - 2026-10-03

### Added
- Council orchestrator loop with bootstrap, route rounds, and forced synthesis.
- Router for the moderator protocol (@NAME, start and final blocks) with invariant enforcement.

- Shared conversation log with pinning and trimming.
- ChatAgent and ToolAgent, model-agnostic.
- FakeClient for deterministic, dependency-free runs.
- Config loader (Pydantic) and YAML-driven role/model/invariant definitions.

- Role catalog and per-role mandate prompts.
- Unit tests for router, log, and orchestrator.

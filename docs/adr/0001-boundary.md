# ADR 0001 — Engine/transport boundary and the workspace layer

- Status: Accepted
- Date: 2026-12-31

## Context

Three repositories exist:

- **mantrana** (this repo) — the deliberation engine: moderator routing, a shared
  conversation log, role agents, a model seam. Public.
- **forge-agent** — an independent product: a CLI that drives web AI chat UIs
  through browser automation (8 adapters, turn-boundary detection, sessions).
- **ai-council** — the June–July 2026 predecessor: a debate engine plus a
  governance tree (`council-os`), project workspaces and runtime reports. Now
  archived.

The first requirement for mantrana said "free web LLMs via browser automation".
That is forge-agent's job. mantrana must not grow a second browser layer.

## Decision

1. **forge-agent owns the browser transport. mantrana never implements browser
   automation.** No selectors, no Playwright, no login handling in this repo.
   `config/sites/*.yaml` are deleted.

2. **mantrana talks to a model through `ModelClient`.** The default live client
   is `ForgeChatClient` — one long-lived `forge-agent --chat` process per role,
   one conversation kept across turns (see ADR 0002). `ForgeAgentClient` runs
   `forge-agent --ask` one query per call and is the `chat: false` path. A local
   Ollama client is the next client to add; `FakeClient` stays for tests and
   the demo.

3. **forge-agent gains a generic single-turn mode, `--ask`.** It is a general
   capability of a chat driver, not a mantrana customisation: no
   mantrana-named sentinels, no mantrana-only flags. Contract in
   forge-agent `docs/ASK_MODE.md`.

4. **mantrana owns the deliberation layer**: router, log, roles, prompts,
   the council loop, workspace profiles, sessions and artifacts.

5. **A workspace profile is a folder** (the agreed next step — not built yet).
   It is what makes the council multi-domain:

   ```text
   workspaces/<name>/
     council.yaml        roles, invariants, loop budget, model bindings
     roles/*.md          one mandate per role
     outcomes/*.json     outcome profiles (which artifacts a session produces)
     templates/artifacts/*.md
     sessions/           written by the session writer
   ```

6. **What is ported from ai-council** (read-only source): `SessionWriter`, as
   `src/mantrana/session.py`. Planned for the workspace stage (not built yet):
   `OutcomeProfile`, `ArtifactSpec`, `OutcomeRegistry`, `ArtifactRenderer`,
   the seven-section response contract and the ledger data model.
   **What is not ported**: the count-based consensus rule, the keyword
   member-performance scoring, the mock provider, and the whole `council-os`
   governance tree.

## Consequences

- Running the browser path requires forge-agent on PATH (Node + a browser).
  Running without it stays possible: `python main.py` uses the scripted FakeClient,
  and a local Ollama client is the next client to add.
- Superseded by ADR 0002: a role's thread is one long-lived `forge-agent --chat`
  process, so a turn costs a browser turn, not a process launch. The one-shot
  `--ask` client remains for `chat: false`.
- The model names in `config/council.yaml` (`model: deepseek`) are resolved
  through `config/models.yaml`, so a role can be moved between the fake client,
  forge-agent and Ollama without touching the loop.

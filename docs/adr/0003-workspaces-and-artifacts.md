# ADR 0003 — Workspace profiles, the response contract, and artifacts

Status: accepted

## Context

One council config (`config/council.yaml`) and one set of prompts served every
problem. A real engagement — a loan platform, a costing model — needs its own
roles, its own mandates, and an output: a document a person can hand over.

The retired ai-council had outcome profiles and artifact templates, but they
were built on a `format_map` template that crashed on a missing key and on a
ledger parsed from a response contract nothing enforced.

## Decision

1. **A workspace is a directory** — `workspaces/<name>/` holds `council.yaml`
   (roles, loop, invariants, `outcome`), `roles/*.md`, `outcomes/*.json` and
   `templates/artifacts/*.md`. Paths inside `council.yaml` are relative to the
   workspace root. The repo's own `config/` + `prompts/` remain the `default`
   workspace (`--workspace` omitted, or `default`).
2. **The response contract is opt-in per role** — `contract: [POSITION, RISKS,
   RECOMMENDATION, CONFIDENCE]` in `council.yaml` adds a format block to that
   role's prompt. `contract.parse_sections` reads the reply back into sections
   (markdown-wrapped headers and the plural names included); a name the table
   does not know is a config error at load, and an unknown header in a reply —
   an ALL-CAPS `NAME:` line — opens its own section rather than joining the one
   above it. The ledger reads the known sections only, so a prose line in that
   shape (`COST: 3 lakh`) starts a section that is ignored rather than one that
   is misfiled. A role without a
   contract answers free-form, exactly as before, and its text still lands in
   the transcript.
3. **The ledger is derived, never required** — `Ledger.from_log` collects every
   role's sections from the log. A run with no sections writes an empty ledger.
4. **Artifacts are rendered from `string.Template`** with `safe_substitute`,
   which never raises: an unknown or malformed placeholder is left as written.
   Rendering fails only on a missing or unreadable template; the orchestrator
   catches that and records a SYSTEM line — `final.md` is written first and
   never depends on the artifacts. The context is the problem, the final
   synthesis, the date, the participants and one bullet list per ledger section.
5. **The run writes them itself** — every completed run writes `ledger.json`
   (empty when no role used a contract); when the workspace names an outcome the
   session directory also gets `artifacts/<output>`, alongside the transcript and
   `final.md`. `session.json` records the workspace and the outcome id.

## Consequences

- A workspace is portable: copy the directory, it runs.
- Two runs of the same workspace are comparable — same roles, same contract,
  same artifact shape.
- The moderator protocol and the role catalog stay shared (`prompts/`), so a
  workspace cannot drift into its own dialect of the loop.
- Not ported from ai-council: `consensus.py`, the moderator's count rules,
  keyword-scored performance, the mock provider, `council-os/`.

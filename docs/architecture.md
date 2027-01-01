# Architecture

Mantrana is an orchestration framework for **multi-agent deliberation**. A moderator model reads a shared conversation log and dynamically decides which role speaks next. This document explains how the pieces fit together.

## Design principle

> **Structure is code, behavior is config.**

If changing behavior requires editing Python, it belongs in a config file instead. The Python layer defines *how* the council runs. YAML and Markdown define *what* it runs: which roles exist, which model backs each role, which invariants are enforced, and what each role is told.

No model names, prompts, or DOM selectors appear in `src/mantrana/`.

## Component map

    main.py                 loads config, builds clients, calls run_council()
        |
        v
    orchestrator.py         the council loop - pure structure
        |
        +--> router.py       @NAME / start / final / invariants
        +--> agents.py       ChatAgent, ToolAgent
        +--> log.py          pinned entries, trimmed render
        +--> clients/        ModelClient protocol (external seam)

The council loop lives entirely in run_council() in orchestrator.py. It proceeds in three stages.

### 1. Bootstrap

The problem statement and the full role catalog are pinned to the log. Pinned entries are never trimmed.

The moderator is asked, via the bootstrap phase prompt, to select an opening panel of 3-5 roles using a start block of @NAME tags.

router.parse_start() extracts the tags. router.enforce_invariants() then unions those picks with any roles that must be present. Each selected role is invoked in order.

### 2. Route rounds

For each subsequent round the moderator reads the updated log and replies with either a routing line (an @NAME tag plus a question) or a final synthesis wrapped in final tags.

If the reply contains a final block, the loop ends and returns the synthesis. If it routes to @CODER, the loop appends a SYSTEM note (the tool loop is Phase 2) and continues with the other targets. Invariants are enforced on every round, not only the bootstrap panel; the moderator's order is preserved. Otherwise each targeted role is invoked in turn.

### 3. Forced synthesis

If the round budget (loop.max_rounds) or turn budget (loop.max_turns) is exhausted before the moderator closes, the orchestrator appends a SYSTEM entry and asks the moderator one final time for a synthesis.

The council always ends with a synthesis — or raises `MissingFinalError` if the moderator's final reply has no `<final>` block, rather than echoing a routing line as the answer.

## Invariants

The moderator has judgment, but it is not trusted blindly. config/council.yaml defines invariants the router enforces on top of the moderator's choices.

- always_include: roles that must appear in every round's panel (e.g. CRITIC).
- per_domain: keyword-triggered rules. If the problem text matches any keyword, the listed roles are forced in (e.g. loan/payment/kyc implies COMPLIANCE).

This keeps structural guarantees in config while letting the moderator adapt the panel to the problem.

## The conversation log

log.py is the single source of truth for the session. Two kinds of entry:

- Pinned: the role catalog and the problem statement. Always rendered.
- Unpinned: moderator lines and agent responses. Trimmed to the most recent loop.log_trim_after entries when rendered.

render() shows everything (used for the final printed log). render_trimmed() is what gets fed to models, keeping prompts bounded while preserving the pinned context. render_trimmed(exclude=('CATALOG',)) is what an agent gets: the role catalog is moderator-only material.

Every `append()` also reaches the session writer (`Log.on_append`), so the
transcript on disk is never behind the log: `sessions/<timestamp>-<slug>/`
holds `session.json`, `transcript.jsonl`, `transcript.md` and `final.md`
(docs/adr/0002-sessions-and-threads.md).

### Threads and the human

A threaded client (`ForgeChatClient`, forge-agent `--chat`) keeps the role's own
chat open: the first turn carries the mandate, the problem and the debate so
far; later turns carry only the entries added since that role last spoke
(`ChatAgent.thread_prompt`). One-shot clients (fake, `--ask`) still receive
the trimmed log every time.

`run_council(..., human_input=...)` calls the hook before each route round; the
line is appended as `[HUMAN]` and the moderator sees it. `main.py --interactive`
wires it to stdin.

## The model seam

The entire dependency on an external model is one protocol:

    class ModelClient(Protocol):
        async def query(self, prompt: str) -> str: ...
        async def is_available(self) -> bool: ...
        async def close(self) -> None: ...

Three implementations sit behind the protocol today:

- FakeClient — scripted responses, no network access. The default for tests and the demo.
- ForgeChatClient — the default live client: one long-lived `forge-agent --chat` process per role, one conversation kept across turns (docs/adr/0002).
- ForgeAgentClient — `forge-agent --ask`, one prompt in on stdin and one reply out on stdout per call; the `chat: false` path.

Both forge clients drive a web chat UI with no API key; forge-agent owns the browser and mantrana never drives one (docs/adr/0001-boundary.md). A local Ollama client is the next implementation to add.

Because the orchestrator only depends on the protocol, no orchestration code changes when a real client is plugged in.

## Configuration

- config/council.yaml: roles, models, loop budget, invariants
- config/models.yaml: model name -> client kind (fake | forge) + forge adapter name
- prompts/moderator.md: the moderator protocol
- prompts/role_catalog.md: the full panel shown to the moderator
- prompts/roles/*.md: one mandate per role

config.py loads council.yaml into Pydantic models and reads prompt files from disk. Adding a role is adding a Markdown file and a YAML stanza, with no Python changes.

## Workspaces and artifacts

A workspace is a directory (`workspaces/<name>/`) with its own `council.yaml`,
role mandates, an outcome profile and artifact templates; `--workspace <name>`
selects it. A role may ask for a sectioned reply (`contract:`), which
`contract.py` parses back into a ledger (`ledger.json`); `artifacts.py` renders
the workspace's templates from it (`artifacts/<output>`). `final.md` is written
first, so an artifact error is a SYSTEM line and never a lost synthesis. See
docs/adr/0003-workspaces-and-artifacts.md.

## What lives where

- Loop control, phase transitions: orchestrator.py
- Protocol parsing, invariant enforcement: router.py
- Agent behavior, prompt assembly: agents.py
- Log storage, pinning, trimming: log.py
- Sectioned replies and the ledger: contract.py
- Outcome profiles and artifact rendering: outcomes.py, artifacts.py
- Workspace profiles: workspace.py

- Config schema and loading: config.py
- External model I/O: clients/
- Behavior (roles, models, prompts): config/, prompts/, workspaces/

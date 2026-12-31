# Phases

Mantrana is built in phases. Each phase is independently testable and leaves the system runnable. The guiding rule: prove logic on fakes, then plug in reality.

| Phase | Status | What |
|:---:|:---:|---|
| 0 | Done | Orchestrator skeleton, fake client, full loop validation |
| 1 | Done | Real model behind the client seam (ForgeChatClient / ForgeAgentClient), wired factory, sessions on disk, chat threads, human pause (ADR 0002) |
| 2 | Planned | CODER tool loop |
| 3 | Planned | Multi-model diversity: Qwen, Gemini, Claude |
| 4 | Planned | Codex-like features: file tree, diff view, plan mode |

## Phase 0: Skeleton (Done)

Goal: validate the full council loop with zero external dependencies.

- Shared conversation log with pinning and trimming.
- Router that parses the moderator protocol and enforces invariants.

- ChatAgent and ToolAgent, both model-agnostic.
- Orchestrator running bootstrap, route rounds, and forced synthesis.
- FakeClient returning scripted responses, so the loop runs in under a second with no network.

Exit criteria met: python main.py prints a full council log and a synthesis; the unit tests for router, log, and orchestrator pass.

## Phase 1: A real model behind the client seam (Done)

Goal: replace FakeClient with a real model behind the same ModelClient protocol.

- ForgeChatClient (default) keeps one `forge-agent --chat` thread per role; ForgeAgentClient runs `forge-agent --ask` one prompt per call (`chat: false`). Both are the browser path, no API key; forge-agent owns the browser.
- A client factory that reads config/models.yaml and maps model names to client classes, plus build_clients() that honours the `model:` names in council.yaml.
- main.py --live uses those bindings; main.py without it stays on the fake script.
- The router parses every target the catalog advertises (including @SME-payments), invariants bind every round, and a missing <final> raises instead of echoing a routing line.

Exit criteria met: python main.py runs on fakes; python main.py --live runs the council through forge-agent.

## Phase 2: CODER tool loop (Planned)

Browser automation is no longer mantrana's work: forge-agent owns the browser and
mantrana reaches it through ForgeChatClient / ForgeAgentClient (see docs/adr/0001-boundary.md).

What remains in Phase 2 is @CODER:

- Parse tool_call blocks from the model into a ToolCall dataclass; test the parser first.
- Dispatch to a tool registry (write_file, read_file, run_shell, raise_alarm), sandboxed to the workspace.
- Replace the SYSTEM note the orchestrator writes today when the moderator routes to @CODER.

Exit criteria: @CODER writes a file in the workspace and logs the call; nothing runs outside the workspace.

## Phase 3: Multi-Model Diversity (Planned)

Goal: bind different roles to different models so the council is diverse by construction.

- Add adapters for Gemini and Claude (qwen is bound in config/models.yaml; forge-agent supplies the adapter).
- Route each role to a model via config/models.yaml.

- Optional per-role fallback models when a primary is unavailable.

Exit criteria: a single council run spans at least two distinct model backends.

## Phase 4: Codex-like Features (Planned)

Goal: a richer operator experience around the council.

- A file tree and diff view for CODER edits.
- A plan mode where the council drafts a plan before execution.
- Session replay from the pinned and unpinned log.

Exit criteria: a human can watch, inspect, and steer a council session turn by turn.

## Phase summary

Phase 0 proves the loop. Phase 1 proves the seam (forge-agent --chat / --ask, no API key). Phase 2 makes the coder real.

Phases 3 and 4 add diversity and ergonomics. Each phase keeps the previous phases green.
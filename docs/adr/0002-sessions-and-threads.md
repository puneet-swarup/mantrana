# ADR 0002 — Sessions, chat threads, and the human in the loop

- Status: Accepted
- Date: 2026-12-31
- Supersedes the "one query per process" assumption in ADR 0001 §2.

## Context

The first working version of the loop had three problems a human notices
immediately:

1. **The browser was headless.** Nobody could watch the debate, so drift and a
   confused member were invisible until the synthesis was already written.
2. **Every turn re-sent the whole log.** Each `forge-agent --ask` call is a
   fresh process and a fresh chat (`newChat()`), so the model's own memory was
   thrown away and the orchestrator paid for the context again on every turn.
3. **The debate lived only in memory.** `run_council` returned the log and
   `main.py` printed it at the end: a crash lost it, and a human had no way to
   see it while it ran or to say anything into it.

## Decision

### 1. A session is a directory on disk, written as the run goes

```
sessions/<YYYYMMDD-HHMMSS>-<slug>/
  transcript.jsonl    one JSON object per entry, appended the moment it happens
  transcript.md       the same, human-readable, appended per entry
  final.md            the synthesis, when the run ends
  session.json        the problem and the run settings
```

The writer is attached to the log (`Log.on_append`): every entry appended to the
debate is on disk the moment it is appended. The pinned problem is in
`session.json` and the transcript header; the role catalog is not written.
`final.md` exists on a completed run. `tail -f transcript.md` is the live view.
`--sessions-dir` chooses where the directory goes (default `./sessions`).

### 2. A role's chat thread is kept, not rebuilt

forge-agent gains a long-lived **`--chat`** mode: one browser, one conversation,
many turns. The caller writes one JSON object per line on stdin
(`{"id", "prompt"}`) and reads one per line on stdout (`{"id", "reply"}`).

`ForgeChatClient` keeps one `--chat` process per role for the whole session:

- **first turn** for a role: its mandate, the problem, everything said so far;
- **later turns**: only the entries added since that role's last turn, plus the
  moderator's ask.

So the model's context lives in its thread, and the orchestrator sends the
delta. `--ask` (one-shot) stays for callers that want a single question.

### 3. The browser is visible by default

`headless` defaults to **false** for the council: one window per role is the
debate, and a human can watch it. `headless: true` in `config/models.yaml`
turns it off for CI or an unattended run.

### 4. The human can speak between rounds

`python main.py --interactive` pauses after each round and reads one line (the
live view is `tail -f transcript.md`):

- empty line → continue;
- any text → appended to the log as `[HUMAN]: ...`, seen by the moderator and
  by every role's next delta;
- `quit` → stop the run; the transcript on disk is the result.

The pause is a callback (`human_input(round_number) -> str | None`) passed to
`run_council`, so a different front end can supply it.

## Consequences

- A crashed or stopped run leaves a readable transcript; the debate is never
  only in memory.
- Per-turn prompts shrink to the delta. The pinned problem and the role mandate
  are sent once per thread.
- One browser window per role (visible). `headless: true` in `config/models.yaml` is the opt-out for CI.
- A human typing directly into a role's chat window is *not* a supported
  channel: the orchestrator would read that message as the role's reply. Use
  the pause.

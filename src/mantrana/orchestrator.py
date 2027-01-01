"""The council loop. Structure only — no model names, no prompts, no selectors."""

import re
from collections.abc import Callable
from contextlib import suppress
from pathlib import Path

from .agents import ChatAgent, ToolAgent
from .artifacts import ArtifactRenderer
from .clients.base import ModelClient
from .config import CouncilConfig
from .contract import Ledger
from .log import Log
from .outcomes import OutcomeProfile
from .router import Router
from .session import SessionWriter


def build_moderator_prompt(config: CouncilConfig, root: Path, log: Log, phase: str) -> str:
    """The moderator sees the log (which carries the pinned catalog) plus its protocol."""
    mod_prompt = config.read_prompt(root, config.moderator.prompt)
    configured = ", ".join(config.agents)
    return (
        f"{mod_prompt}\n\n"
        f"## Configured roles\n{configured}\n\n"
        f"## Current log\n{log.render_trimmed()}\n\n"
        f"## Phase: {phase}"
    )


def build_agents(
    config: CouncilConfig, root: Path, clients: dict[str, ModelClient]
) -> dict[str, ChatAgent]:
    agents: dict[str, ChatAgent] = {}
    for role, acfg in config.agents.items():
        client = clients.get(role)
        if client is None:
            # No client for this role: leave it out so it is logged UNAVAILABLE
            # rather than crashing the run.
            continue
        prompt = config.read_prompt(root, acfg.prompt)
        if acfg.type == "tool_agent":
            agents[role] = ToolAgent(role, acfg, prompt, client)
        else:
            agents[role] = ChatAgent(role, acfg, prompt, client)
    return agents


def ask_for(reply: str, role: str) -> str:
    """The moderator's line that addresses this role, or a generic ask."""
    pattern = re.compile(rf"@{re.escape(role)}(?![A-Za-z0-9_\-])", re.I)
    for line in reply.splitlines():
        if pattern.search(line):
            return line.strip()
    return f"Address the current problem from your role as {role}."


async def invoke_role(
    role: str,
    log: Log,
    agents: dict[str, ChatAgent],
    router: Router,
    ask: str,
) -> None:
    resolved, qualifier = router.resolve(role, agents)
    agent = agents.get(resolved)
    if agent is None:
        log.append(role, "UNAVAILABLE")
        return
    if qualifier:
        ask = f"{ask}\n(Your specialisation: {qualifier}.)"
    response = await agent.respond(log, ask)
    log.append(role, response.text)


def strip_coder(targets: list[str], log: Log) -> list[str]:
    """Drop @CODER and say why: its tool loop is Phase 2, the others still speak."""
    if "CODER" not in targets:
        return targets
    log.append("SYSTEM", "CODER requested: the tool loop is Phase 2. Skipping CODER this round.")
    return [t for t in targets if t != "CODER"]


def _write_artifacts(
    writer: SessionWriter,
    log: Log,
    problem: str,
    final: str,
    outcome: OutcomeProfile | None,
    renderer: ArtifactRenderer | None,
) -> None:
    """Write ledger.json and the workspace's artifacts. Never raises.

    The run has already converged and final.md is on disk; a missing template or
    a bad output name is recorded as a SYSTEM line and the run still succeeds.
    """
    try:
        ledger = Ledger.from_log([(e.who, e.text) for e in log.entries])
        writer.write_ledger(ledger)
        if outcome is not None and renderer is not None:
            for artifact in renderer.render(outcome, problem, final, ledger):
                writer.write_artifact(artifact.filename, artifact.content)
    except Exception as exc:  # noqa: BLE001 - an artifact must never cost the synthesis
        with suppress(Exception):
            log.append("SYSTEM", f"artifact rendering failed: {exc}")


async def run_council(
    problem: str,
    config: CouncilConfig,
    root: Path,
    clients: dict[str, ModelClient],
    writer: SessionWriter | None = None,
    human_input: Callable[[int], str | None] | None = None,
    outcome: OutcomeProfile | None = None,
    renderer: ArtifactRenderer | None = None,
) -> tuple[str, Log]:
    router = Router(config)
    agents = build_agents(config, root, clients)
    moderator = clients.get("moderator")
    if moderator is None:
        raise KeyError("no client provided for the moderator role")

    log = Log(
        trim_after=config.loop.log_trim_after,
        on_append=writer.write if writer is not None else None,
    )
    log.pin("CATALOG", config.read_catalog(root))
    log.pin("PROBLEM", problem)

    def exhausted() -> bool:
        return log.turn_count() >= config.loop.max_turns

    # The moderator may also be a chat thread: full prompt on its first call,
    # the delta since its last call after that.
    moderator_threaded = bool(getattr(moderator, "threaded", False))
    moderator_seen = 0
    moderator_turns = 0

    def moderator_prompt(phase: str) -> tuple[str, int, int]:
        """Return (prompt, seen_after, turns_after) — commit after the reply arrives."""
        if not moderator_threaded:
            return (
                build_moderator_prompt(config, root, log, phase),
                moderator_seen,
                moderator_turns,
            )
        # The moderator's own previous replies are already in its thread.
        entries = [e for e in log.entries[moderator_seen:] if e.who != "MODERATOR"]
        next_seen = len(log.entries)
        first = moderator_turns == 0
        parts: list[str] = []
        if first:
            parts.append(config.read_prompt(root, config.moderator.prompt))
            parts.append(f"## Configured roles\n{', '.join(config.agents)}")
            parts.append(
                "## Conversation log\n" + "\n".join(f"[{e.who}]: {e.text}" for e in entries)
            )
        else:
            body = "\n".join(f"[{e.who}]: {e.text}" for e in entries) or "(nothing new)"
            parts.append(f"## Since your last turn\n{body}")
        parts.append(f"## Phase: {phase}")
        return "\n\n".join(parts), next_seen, moderator_turns + 1

    final: str | None = None
    try:
        if config.loop.routing == "fixed":
            # The control arm: the same panel speaks every round, in the
            # configured order, with no moderator routing. The moderator is
            # called once, at the end, to synthesise.
            log.append(
                "SYSTEM",
                f"routing: fixed — panel {', '.join(config.loop.fixed_panel)}",
            )
            for round_number in range(config.loop.max_rounds):
                if exhausted():
                    break
                if human_input is not None and round_number > 0:
                    guidance = human_input(round_number)
                    if guidance:
                        log.append("HUMAN", guidance)
                for role in config.loop.fixed_panel:
                    if exhausted():
                        break
                    await invoke_role(
                        role,
                        log,
                        agents,
                        router,
                        f"Address the current problem from your role as {role}.",
                    )
        else:
            # Turn 1 — bootstrap
            mod_prompt, seen_after, turns_after = moderator_prompt("bootstrap")
            mod_reply = await moderator.query(mod_prompt)
            moderator_seen, moderator_turns = seen_after, turns_after
            log.append("MODERATOR", mod_reply)

            targets = router.parse_start(mod_reply)
            if not targets:
                targets = ["ARCHITECT", "CRITIC"]
            targets = strip_coder(targets, log)
            targets = router.enforce_invariants(targets, problem)

            for target in targets:
                if exhausted():
                    break
                await invoke_role(target, log, agents, router, ask_for(mod_reply, target))

            # Subsequent rounds
            for round_number in range(1, config.loop.max_rounds):
                if exhausted():
                    break

                # The human may speak between rounds: the line is appended as
                # [HUMAN] and the moderator (and every delta prompt) sees it.
                if human_input is not None:
                    guidance = human_input(round_number)
                    if guidance:
                        log.append("HUMAN", guidance)

                mod_prompt, seen_after, turns_after = moderator_prompt("route")
                mod_reply = await moderator.query(mod_prompt)
                moderator_seen, moderator_turns = seen_after, turns_after
                log.append("MODERATOR", mod_reply)

                if router.is_final(mod_reply):
                    final = router.extract_final(mod_reply)
                    break

                next_targets = strip_coder(router.parse_targets(mod_reply), log)
                next_targets = router.enforce_invariants(next_targets, problem)

                if not next_targets:
                    continue

                for target in next_targets:
                    if exhausted():
                        break
                    await invoke_role(target, log, agents, router, ask_for(mod_reply, target))

        if final is None:
            # Force final
            log.append("SYSTEM", "Round budget reached. Forcing synthesis.")
            force_prompt = (
                moderator_prompt("force_final")[0]
                + "\n\nYou have exceeded the round budget. "
                + "Synthesize the council's input now. "
                + "Reply ONLY with <final>your synthesis</final>."
            )
            final_reply = await moderator.query(force_prompt)
            log.append("MODERATOR", final_reply)
            final = router.extract_final(final_reply, strict=True)
    finally:
        # The synthesis is already in hand: write it before anything can hang
        # or die in the client shutdown below — and before the artifacts, so a
        # broken template or output name can never cost the final.md.
        if writer is not None and final is not None:
            writer.write_final(final)
            _write_artifacts(writer, log, problem, final, outcome, renderer)
        # A chat client holds a browser process open for the session: close it.
        for client in clients.values():
            close = getattr(client, "close", None)
            if close is not None:
                # One bad close must not leave the rest of the browsers open.
                # BaseException: CancelledError is not an Exception.
                with suppress(BaseException):
                    await close()

    return final, log

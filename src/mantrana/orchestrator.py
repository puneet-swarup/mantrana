"""The council loop. Structure only — no model names, no prompts, no selectors."""

import re
from pathlib import Path

from .agents import ChatAgent, ToolAgent
from .clients.base import ModelClient
from .config import CouncilConfig
from .log import Log
from .router import Router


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


async def run_council(
    problem: str,
    config: CouncilConfig,
    root: Path,
    clients: dict[str, ModelClient],
) -> tuple[str, Log]:
    router = Router(config)
    agents = build_agents(config, root, clients)
    moderator = clients.get("moderator")
    if moderator is None:
        raise KeyError("no client provided for the moderator role")

    log = Log(trim_after=config.loop.log_trim_after)
    log.pin("CATALOG", config.read_catalog(root))
    log.pin("PROBLEM", problem)

    def exhausted() -> bool:
        return log.turn_count() >= config.loop.max_turns

    # Turn 1 — bootstrap
    mod_prompt = build_moderator_prompt(config, root, log, "bootstrap")
    mod_reply = await moderator.query(mod_prompt)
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
    for _ in range(1, config.loop.max_rounds):
        if exhausted():
            break

        mod_prompt = build_moderator_prompt(config, root, log, "route")
        mod_reply = await moderator.query(mod_prompt)
        log.append("MODERATOR", mod_reply)

        if router.is_final(mod_reply):
            return router.extract_final(mod_reply), log

        next_targets = strip_coder(router.parse_targets(mod_reply), log)
        next_targets = router.enforce_invariants(next_targets, problem)

        if not next_targets:
            continue

        for target in next_targets:
            if exhausted():
                break
            await invoke_role(target, log, agents, router, ask_for(mod_reply, target))

    # Force final
    log.append("SYSTEM", "Round budget reached. Forcing synthesis.")
    force_prompt = (
        build_moderator_prompt(config, root, log, "force_final")
        + "\n\nYou have exceeded the round budget. "
        + "Synthesize the council's input now. "
        + "Reply ONLY with <final>your synthesis</final>."
    )
    final_reply = await moderator.query(force_prompt)
    log.append("MODERATOR", final_reply)
    return router.extract_final(final_reply, strict=True), log

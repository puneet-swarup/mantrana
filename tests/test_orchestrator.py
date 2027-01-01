import asyncio
import json
from pathlib import Path

import pytest

from mantrana.agents import ChatAgent
from mantrana.clients.fake import FakeClient
from mantrana.config import CouncilConfig
from mantrana.log import Log
from mantrana.orchestrator import build_moderator_prompt, run_council
from mantrana.router import MissingFinalError

SCRIPT: dict[str, list[str]] = {
    "moderator": [
        "<start>\n@ARCHITECT — design\n@CRITIC — critique\n</start>",
        "<final>final synthesis</final>",
    ],
    "ARCHITECT": ["ARCHITECT: my design"],
    "CRITIC": ["CRITIC: my critique"],
    "SME": ["SME: invariants"],
    "COMPLIANCE": ["COMPLIANCE: requirements"],
    "CODER": ["no code requested"],
}


@pytest.fixture
def root() -> Path:
    return Path(__file__).parent.parent


@pytest.fixture
def config(root: Path) -> CouncilConfig:
    return CouncilConfig.load(root)


def test_council_terminates_with_final(root: Path, config: CouncilConfig) -> None:
    clients = {
        role: FakeClient(role, SCRIPT.get(role, []))
        for role in ["moderator", *config.agents.keys()]
    }
    final, log = asyncio.run(run_council("build a thing", config, root, clients))
    assert final == "final synthesis"
    assert any(e.who == "ARCHITECT" for e in log.entries)
    assert any(e.who == "CRITIC" for e in log.entries)


def test_council_pins_problem_and_catalog(root: Path, config: CouncilConfig) -> None:
    clients = {
        role: FakeClient(role, SCRIPT.get(role, []))
        for role in ["moderator", *config.agents.keys()]
    }
    _, log = asyncio.run(run_council("build a thing", config, root, clients))
    pinned = [e for e in log.entries if e.pinned]
    who = {e.who for e in pinned}
    assert "PROBLEM" in who
    assert "CATALOG" in who


# ── invariants, budgets, CODER, strict final, prompt hygiene ────────────────


def make_clients(config: CouncilConfig, script: dict[str, list[str]]) -> dict[str, FakeClient]:
    return {
        role: FakeClient(role, script.get(role, []))
        for role in ["moderator", *config.agents.keys()]
    }


def test_invariants_bind_every_round_not_only_bootstrap(root: Path, config: CouncilConfig) -> None:
    script = {
        "moderator": [
            "<start>\n@ARCHITECT — design\n</start>",
            "@ARCHITECT — follow up",
            "<final>done</final>",
        ],
        "ARCHITECT": ["ARCHITECT: one", "ARCHITECT: two"],
        "CRITIC": ["CRITIC: c1", "CRITIC: c2"],
        "COMPLIANCE": ["COMPLIANCE: r1", "COMPLIANCE: r2"],
    }
    final, log = asyncio.run(
        run_council("design a loan system", config, root, make_clients(config, script))
    )
    assert final == "done"
    # round 2 named only ARCHITECT; the invariants still put CRITIC and COMPLIANCE in
    assert sum(1 for e in log.entries if e.who == "COMPLIANCE") == 2
    assert sum(1 for e in log.entries if e.who == "CRITIC") == 2


def test_max_turns_stops_the_loop_mid_round(root: Path, config: CouncilConfig) -> None:
    config.loop.max_turns = 2
    script = {
        "moderator": [
            "<start>\n@ARCHITECT — design\n@CRITIC — critique\n</start>",
            "<final>forced</final>",
        ],
        "ARCHITECT": ["ARCHITECT: a"],
        "CRITIC": ["CRITIC: b"],
    }
    final, log = asyncio.run(
        run_council("build a thing", config, root, make_clients(config, script))
    )
    assert final == "forced"
    # moderator reply = turn 1, ARCHITECT = turn 2 -> CRITIC is skipped
    assert not any(e.who == "CRITIC" for e in log.entries)


def test_coder_request_is_logged_as_system_and_other_targets_still_speak(
    root: Path, config: CouncilConfig
) -> None:
    script = {
        "moderator": [
            "<start>\n@ARCHITECT — design\n</start>",
            "@CODER — write it\n@ARCHITECT — review the shape",
            "<final>done</final>",
        ],
        "ARCHITECT": ["ARCHITECT: a", "ARCHITECT: b"],
        "CRITIC": ["CRITIC: c"],
    }
    final, log = asyncio.run(
        run_council("build a thing", config, root, make_clients(config, script))
    )
    assert final == "done"
    assert any(e.who == "SYSTEM" and "CODER" in e.text for e in log.entries)
    assert not any(e.who == "CODER" for e in log.entries)
    assert sum(1 for e in log.entries if e.who == "ARCHITECT") == 2


def test_missing_final_raises_instead_of_echoing_the_routing_line(
    root: Path, config: CouncilConfig
) -> None:
    script = {
        "moderator": [
            "<start>\n@ARCHITECT — design\n</start>",
            "@ARCHITECT — one",
            "@ARCHITECT — two",
            "@ARCHITECT — still no final block",
        ],
        "ARCHITECT": ["ARCHITECT: a", "ARCHITECT: b", "ARCHITECT: c"],
    }
    with pytest.raises(MissingFinalError):
        asyncio.run(run_council("build a thing", config, root, make_clients(config, script)))


def test_unknown_role_is_logged_unavailable_and_the_council_continues(
    root: Path, config: CouncilConfig
) -> None:
    script = {
        "moderator": ["<start>\n@PM — what is the scope?\n</start>", "<final>done</final>"],
        "CRITIC": ["CRITIC: c"],
    }
    final, log = asyncio.run(
        run_council("build a thing", config, root, make_clients(config, script))
    )
    assert final == "done"
    assert any(e.who == "PM" and e.text == "UNAVAILABLE" for e in log.entries)


def test_parametric_role_runs_as_its_base_role(root: Path, config: CouncilConfig) -> None:
    script = {
        "moderator": [
            "<start>\n@SME-payments — what are the invariants?\n</start>",
            "<final>ok</final>",
        ],
        "SME": ["SME: invariants"],
        "CRITIC": ["CRITIC: c"],
    }
    _, log = asyncio.run(run_council("build a thing", config, root, make_clients(config, script)))
    assert any(e.who == "SME-PAYMENTS" and e.text == "SME: invariants" for e in log.entries)


def test_moderator_sees_the_catalog_once(root: Path, config: CouncilConfig) -> None:
    log = Log(trim_after=config.loop.log_trim_after)
    log.pin("CATALOG", config.read_catalog(root))
    log.pin("PROBLEM", "x")
    prompt = build_moderator_prompt(config, root, log, "bootstrap")
    assert prompt.count("# ROLE CATALOG") == 1


def test_agent_prompt_does_not_carry_the_role_catalog(root: Path, config: CouncilConfig) -> None:
    log = Log()
    log.pin("CATALOG", config.read_catalog(root))
    log.pin("PROBLEM", "the problem")
    agent = ChatAgent(
        "ARCHITECT", config.agents["ARCHITECT"], "ARCHITECT PROMPT", FakeClient("ARCHITECT")
    )
    prompt = agent.build_prompt(log, "do it")
    assert "ROLE CATALOG" not in prompt
    assert "[PROBLEM]: the problem" in prompt


def test_a_role_without_a_client_is_logged_unavailable(root: Path, config: CouncilConfig) -> None:
    script = {
        "moderator": ["<start>\n@SME — invariants?\n</start>", "<final>ok</final>"],
        "CRITIC": ["CRITIC: c"],
    }
    clients = {
        role: FakeClient(role, script.get(role, []))
        for role in ["moderator", "ARCHITECT", "CRITIC", "COMPLIANCE", "CODER"]
    }
    final, log = asyncio.run(run_council("build a thing", config, root, clients))
    assert final == "ok"
    assert any(e.who == "SME" and e.text == "UNAVAILABLE" for e in log.entries)


def test_coder_in_bootstrap_is_skipped_with_a_system_note(
    root: Path, config: CouncilConfig
) -> None:
    script = {
        "moderator": [
            "<start>\n@CODER — write it\n@ARCHITECT — design\n</start>",
            "<final>done</final>",
        ],
        "ARCHITECT": ["ARCHITECT: a"],
        "CRITIC": ["CRITIC: c"],
    }
    final, log = asyncio.run(
        run_council("build a thing", config, root, make_clients(config, script))
    )
    assert final == "done"
    assert any(e.who == "SYSTEM" and "CODER" in e.text for e in log.entries)
    assert not any(e.who == "CODER" for e in log.entries)
    assert any(e.who == "ARCHITECT" for e in log.entries)


def test_a_coder_only_round_still_enforces_invariants(root: Path, config: CouncilConfig) -> None:
    script = {
        "moderator": [
            "<start>\n@ARCHITECT — design\n</start>",
            "@CODER — write it",
            "<final>done</final>",
        ],
        "ARCHITECT": ["ARCHITECT: a"],
        "CRITIC": ["CRITIC: c1", "CRITIC: c2"],
    }
    final, log = asyncio.run(
        run_council("build a thing", config, root, make_clients(config, script))
    )
    assert final == "done"
    # round 2 named only CODER; CODER is skipped and the invariants still put CRITIC in
    assert sum(1 for e in log.entries if e.who == "CRITIC") == 2


def test_a_round_with_no_targets_still_enforces_invariants(
    root: Path, config: CouncilConfig
) -> None:
    script = {
        "moderator": [
            "<start>\n@ARCHITECT — design\n</start>",
            "Let me think about this for a moment.",
            "<final>done</final>",
        ],
        "ARCHITECT": ["ARCHITECT: a"],
        "CRITIC": ["CRITIC: c1", "CRITIC: c2"],
    }
    final, log = asyncio.run(
        run_council("build a thing", config, root, make_clients(config, script))
    )
    assert final == "done"
    assert sum(1 for e in log.entries if e.who == "CRITIC") == 2


# ── the session transcript and the human in the loop ────────────────────────


def test_the_session_writer_records_every_entry_and_the_final(
    root: Path, config: CouncilConfig, tmp_path: Path
) -> None:
    from mantrana.session import SessionWriter

    script = {
        "moderator": ["<start>\n@ARCHITECT — design\n</start>", "<final>the synthesis</final>"],
        "ARCHITECT": ["ARCHITECT: a"],
        "CRITIC": ["CRITIC: c"],
    }
    writer = SessionWriter(tmp_path, "build a thing")
    final, log = asyncio.run(
        run_council("build a thing", config, root, make_clients(config, script), writer=writer)
    )
    assert final == "the synthesis"
    assert writer.final_path.read_text().strip().endswith("the synthesis")
    lines = writer.jsonl_path.read_text().strip().splitlines()
    assert len(lines) == len([e for e in log.entries if not e.pinned])
    assert [json.loads(x)["who"] for x in lines][:2] == ["MODERATOR", "ARCHITECT"]
    assert "the synthesis" in writer.md_path.read_text()


def test_human_guidance_is_appended_and_the_moderator_sees_it(
    root: Path, config: CouncilConfig
) -> None:
    script = {
        "moderator": [
            "<start>\n@ARCHITECT — design\n</start>",
            "<final>done</final>",
        ],
        "ARCHITECT": ["ARCHITECT: a"],
        "CRITIC": ["CRITIC: c"],
    }
    clients = make_clients(config, script)
    seen: list[int] = []

    def human(round_number: int) -> str | None:
        seen.append(round_number)
        return "focus on the cost model"

    final, log = asyncio.run(run_council("build a thing", config, root, clients, human_input=human))
    assert final == "done"
    assert seen == [1]
    assert any(e.who == "HUMAN" and e.text == "focus on the cost model" for e in log.entries)
    moderator_calls = clients["moderator"].calls
    assert any("[HUMAN]: focus on the cost model" in call for call in moderator_calls)


def test_clients_are_closed_at_the_end(root: Path, config: CouncilConfig) -> None:
    closed: list[str] = []

    class ClosingClient(FakeClient):
        async def close(self) -> None:
            closed.append(self.name)

    script = {
        "moderator": ["<start>\n@ARCHITECT — design\n</start>", "<final>done</final>"],
        "ARCHITECT": ["ARCHITECT: a"],
        "CRITIC": ["CRITIC: c"],
    }
    clients = {
        role: ClosingClient(role, script.get(role, []))
        for role in ["moderator", *config.agents.keys()]
    }
    asyncio.run(run_council("build a thing", config, root, clients))
    assert "moderator" in closed
    assert "ARCHITECT" in closed


def test_a_threaded_moderator_gets_the_delta_after_its_first_call(
    root: Path, config: CouncilConfig
) -> None:
    class ThreadedModerator:
        threaded = True

        def __init__(self) -> None:
            self.calls: list[str] = []
            self.replies = [
                "<start>\n@ARCHITECT — design\n</start>",
                "<final>done</final>",
            ]

        async def query(self, prompt: str) -> str:
            self.calls.append(prompt)
            return self.replies.pop(0) if self.replies else "<final>end</final>"

        async def close(self) -> None:
            return None

    moderator = ThreadedModerator()
    clients = make_clients(config, {"ARCHITECT": ["ARCHITECT: a"], "CRITIC": ["CRITIC: c"]})
    clients["moderator"] = moderator  # type: ignore[assignment]

    final, _ = asyncio.run(run_council("build a thing", config, root, clients))
    assert final == "done"
    assert len(moderator.calls) == 2
    first, second = moderator.calls
    assert "# MODERATOR PROTOCOL" in first
    assert "[PROBLEM]: build a thing" in first
    assert "Since your last turn" in second
    assert "[PROBLEM]:" not in second  # the thread already has it
    assert "ARCHITECT: a" in second  # the new entries are there


def test_one_failing_close_does_not_leave_the_other_clients_open(
    root: Path, config: CouncilConfig
) -> None:
    closed: list[str] = []

    class AngryClient(FakeClient):
        async def close(self) -> None:
            raise RuntimeError("close failed")

    class QuietClient(FakeClient):
        async def close(self) -> None:
            closed.append(self.name)

    script = {
        "moderator": ["<start>\n@ARCHITECT — design\n</start>", "<final>done</final>"],
        "ARCHITECT": ["ARCHITECT: a"],
        "CRITIC": ["CRITIC: c"],
    }
    clients: dict[str, FakeClient] = {
        "moderator": AngryClient("moderator", script["moderator"]),
        "ARCHITECT": QuietClient("ARCHITECT", script["ARCHITECT"]),
        "CRITIC": QuietClient("CRITIC", script["CRITIC"]),
    }
    asyncio.run(run_council("build a thing", config, root, clients))
    assert closed == ["ARCHITECT", "CRITIC"]


def test_two_sessions_in_the_same_second_get_different_directories(tmp_path: Path) -> None:
    from mantrana.session import SessionWriter

    a = SessionWriter(tmp_path, "build a thing")
    b = SessionWriter(tmp_path, "build a thing")
    assert a.dir != b.dir
    a.write("MODERATOR", "one")
    b.write("MODERATOR", "two")
    assert "one" in a.md_path.read_text() and "two" not in a.md_path.read_text()
    assert "two" in b.md_path.read_text() and "one" not in b.md_path.read_text()


def test_the_threaded_moderator_delta_excludes_its_own_previous_reply(
    root: Path, config: CouncilConfig
) -> None:
    class ThreadedModerator:
        threaded = True

        def __init__(self) -> None:
            self.calls: list[str] = []
            self.replies = [
                "<start>\n@ARCHITECT — design\n</start>",
                "<final>done</final>",
            ]

        async def query(self, prompt: str) -> str:
            self.calls.append(prompt)
            return self.replies.pop(0) if self.replies else "<final>end</final>"

        async def close(self) -> None:
            return None

    moderator = ThreadedModerator()
    clients = make_clients(config, {"ARCHITECT": ["ARCHITECT: a"], "CRITIC": ["CRITIC: c"]})
    clients["moderator"] = moderator  # type: ignore[assignment]
    asyncio.run(run_council("build a thing", config, root, clients))
    assert "<start>" not in moderator.calls[1]
    assert "ARCHITECT: a" in moderator.calls[1]


def test_the_session_writer_creates_its_files_before_the_first_entry(tmp_path: Path) -> None:
    from mantrana.session import SessionWriter

    writer = SessionWriter(tmp_path, "a problem", settings={"interactive": True})
    assert writer.jsonl_path.exists()
    assert writer.jsonl_path.read_text() == ""
    assert writer.md_path.exists()
    assert '"interactive": true' in (writer.dir / "session.json").read_text()


def test_the_slug_does_not_cut_a_word_in_half(tmp_path: Path) -> None:
    from mantrana.session import SessionWriter, _slug

    writer = SessionWriter(tmp_path, "Design a loan management system with audit trail")
    assert writer.dir.name.endswith("-design-a-loan-management-system-with")
    # a single long token has no boundary to cut on: it is cut at the limit
    assert _slug("Supercalifragilisticexpialidociousandthequickbrownfox") == (
        "supercalifragilisticexpialidociousandthe"
    )


def test_a_missing_moderator_client_raises_a_clear_key_error(
    root: Path, config: CouncilConfig
) -> None:
    clients = make_clients(config, {})
    del clients["moderator"]
    with pytest.raises(KeyError, match="moderator"):
        asyncio.run(run_council("build a thing", config, root, clients))


def test_a_bootstrap_reply_without_a_start_block_uses_the_default_panel(
    root: Path, config: CouncilConfig
) -> None:
    script = {
        "moderator": ["I think ARCHITECT and CRITIC should look at this.", "<final>done</final>"],
        "ARCHITECT": ["ARCHITECT: a"],
        "CRITIC": ["CRITIC: c"],
    }
    final, log = asyncio.run(
        run_council("build a thing", config, root, make_clients(config, script))
    )
    assert final == "done"
    assert any(e.who == "ARCHITECT" for e in log.entries)
    assert any(e.who == "CRITIC" for e in log.entries)


def test_max_turns_stops_a_later_round_mid_targets(root: Path, config: CouncilConfig) -> None:
    config.loop.max_turns = 5
    script = {
        "moderator": [
            "<start>\n@ARCHITECT — design\n</start>",
            "@ARCHITECT — follow up",
            "<final>forced</final>",
        ],
        "ARCHITECT": ["ARCHITECT: one", "ARCHITECT: two"],
        "CRITIC": ["CRITIC: one"],
    }
    final, log = asyncio.run(
        run_council("build a thing", config, root, make_clients(config, script))
    )
    assert final == "forced"
    # turns: moderator(1) ARCHITECT(2) CRITIC(3) moderator(4) ARCHITECT(5) -> CRITIC skipped
    assert sum(1 for e in log.entries if e.who == "ARCHITECT") == 2
    assert sum(1 for e in log.entries if e.who == "CRITIC") == 1


def test_the_moderator_prompt_lists_the_configured_roles(root: Path, config: CouncilConfig) -> None:
    script = {
        "moderator": ["<start>\n@ARCHITECT — design\n</start>", "<final>done</final>"],
        "ARCHITECT": ["ARCHITECT: a"],
        "CRITIC": ["CRITIC: c"],
    }
    clients = make_clients(config, script)
    asyncio.run(run_council("build a thing", config, root, clients))
    first_prompt = clients["moderator"].calls[0]
    assert "## Configured roles" in first_prompt
    assert "ARCHITECT" in first_prompt and "CRITIC" in first_prompt


def test_ask_for_falls_back_to_a_generic_question() -> None:
    from mantrana.orchestrator import ask_for

    assert ask_for("@CRITIC — tear this apart", "ARCHITECT") == (
        "Address the current problem from your role as ARCHITECT."
    )
    assert ask_for("@ARCHITECT — design it", "ARCHITECT") == "@ARCHITECT — design it"


def test_session_json_records_the_problem_and_the_settings(tmp_path: Path) -> None:
    from mantrana.session import SessionWriter

    writer = SessionWriter(
        tmp_path, "build a thing", settings={"models": {"moderator": "deepseek"}}
    )
    data = json.loads((writer.dir / "session.json").read_text())
    assert data["problem"] == "build a thing"
    assert data["settings"]["models"]["moderator"] == "deepseek"
    assert data["started_at"]


def test_the_final_is_written_before_the_clients_are_closed(
    root: Path, config: CouncilConfig, tmp_path: Path
) -> None:
    from mantrana.session import SessionWriter

    writer = SessionWriter(tmp_path, "build a thing")
    seen: list[bool] = []

    class CheckingClient(FakeClient):
        async def close(self) -> None:
            seen.append(writer.final_path.exists())

    script = {
        "moderator": ["<start>\n@ARCHITECT — design\n</start>", "<final>the synthesis</final>"],
        "ARCHITECT": ["ARCHITECT: a"],
        "CRITIC": ["CRITIC: c"],
    }
    clients = make_clients(config, script)
    for role in clients:
        clients[role] = CheckingClient(role, script.get(role, []))

    asyncio.run(run_council("build a thing", config, root, clients, writer=writer))
    assert seen and all(seen)  # final.md existed when the clients were closed


def test_a_cancelled_close_does_not_stop_the_other_clients(
    root: Path, config: CouncilConfig
) -> None:
    closed: list[str] = []

    class CancellingClient(FakeClient):
        async def close(self) -> None:
            raise asyncio.CancelledError

    class QuietClient(FakeClient):
        async def close(self) -> None:
            closed.append(self.name)

    script = {
        "moderator": ["<start>\n@ARCHITECT — design\n</start>", "<final>done</final>"],
        "ARCHITECT": ["ARCHITECT: a"],
        "CRITIC": ["CRITIC: c"],
    }
    clients: dict[str, FakeClient] = {
        "moderator": CancellingClient("moderator", script["moderator"]),
        "ARCHITECT": QuietClient("ARCHITECT", script["ARCHITECT"]),
        "CRITIC": QuietClient("CRITIC", script["CRITIC"]),
    }
    asyncio.run(run_council("build a thing", config, root, clients))
    assert closed == ["ARCHITECT", "CRITIC"]


def _fixed(config: CouncilConfig, panel: list[str], rounds: int = 2) -> CouncilConfig:
    fixed = config.model_copy(deep=True)
    fixed.loop.routing = "fixed"
    fixed.loop.fixed_panel = list(panel)
    fixed.loop.max_rounds = rounds
    return fixed


def test_fixed_routing_runs_the_panel_each_round_and_the_moderator_only_synthesises(
    root: Path, config: CouncilConfig
) -> None:
    fixed = _fixed(config, ["ARCHITECT", "CRITIC"])
    script = {
        "moderator": ["<final>fixed synthesis</final>"],
        "ARCHITECT": ["ARCHITECT: a1", "ARCHITECT: a2"],
        "CRITIC": ["CRITIC: c1", "CRITIC: c2"],
    }
    clients = make_clients(fixed, script)

    final, log = asyncio.run(run_council("a problem", fixed, root, clients))

    assert final == "fixed synthesis"
    spoke = [e.who for e in log.entries if e.who in ("ARCHITECT", "CRITIC")]
    assert spoke == ["ARCHITECT", "CRITIC", "ARCHITECT", "CRITIC"]
    # the moderator was asked once, for the synthesis — never to route
    assert len(clients["moderator"].calls) == 1
    assert "Phase: force_final" in clients["moderator"].calls[0]
    assert any(e.who == "SYSTEM" and "routing: fixed" in e.text for e in log.entries)


def test_fixed_routing_respects_the_turn_budget(root: Path, config: CouncilConfig) -> None:
    fixed = _fixed(config, ["ARCHITECT", "CRITIC"], rounds=5)
    fixed.loop.max_turns = 3
    script = {
        "moderator": ["<final>done</final>"],
        "ARCHITECT": ["ARCHITECT: a1", "ARCHITECT: a2"],
        "CRITIC": ["CRITIC: c1", "CRITIC: c2"],
    }
    clients = make_clients(fixed, script)

    _final, log = asyncio.run(run_council("a problem", fixed, root, clients))

    # every unpinned entry counts: the SYSTEM "routing: fixed" note, then two
    # role turns — the budget of 3 stops the panel mid-round
    spoke = [e.who for e in log.entries if e.who in ("ARCHITECT", "CRITIC")]
    assert spoke == ["ARCHITECT", "CRITIC"]  # the budget stopped the panel mid-round


def test_dynamic_is_still_the_default(config: CouncilConfig) -> None:
    assert config.loop.routing == "dynamic"


def test_fixed_routing_needs_a_panel(root: Path) -> None:
    import yaml
    from pydantic import ValidationError

    data = yaml.safe_load((root / "config" / "council.yaml").read_text())
    data["loop"] = {**data.get("loop", {}), "routing": "fixed"}
    with pytest.raises(ValidationError, match="fixed_panel"):
        CouncilConfig(**data)


def test_fixed_panel_must_name_configured_roles(root: Path) -> None:
    import yaml
    from pydantic import ValidationError

    data = yaml.safe_load((root / "config" / "council.yaml").read_text())
    data["loop"] = {
        **data.get("loop", {}),
        "routing": "fixed",
        "fixed_panel": ["ARCHITECT", "NOPE"],
    }
    with pytest.raises(ValidationError, match="NOPE"):
        CouncilConfig(**data)

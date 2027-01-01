"""Workspace profiles: the response contract, outcomes, artifacts, the loader."""

import asyncio
import json
from pathlib import Path

import pytest

from mantrana.artifacts import ArtifactRenderer
from mantrana.clients import FakeClient
from mantrana.contract import Ledger, contract_instruction, parse_sections
from mantrana.orchestrator import run_council
from mantrana.outcomes import OutcomeRegistry
from mantrana.session import SessionWriter
from mantrana.workspace import available, load_workspace

ROOT = Path(__file__).parent.parent

SECTIONED = """ARCHITECT: POSITION: three aggregates
RISKS: replay cost
RECOMMENDATION: prototype the log
CONFIDENCE: medium"""


def test_parse_sections_reads_inline_headers_and_a_role_prefix() -> None:
    assert parse_sections(SECTIONED) == {
        "POSITION": ["three aggregates"],
        "RISKS": ["replay cost"],
        "RECOMMENDATION": ["prototype the log"],
        "CONFIDENCE": ["medium"],
    }


def test_parse_sections_reads_bold_headers_and_bullets() -> None:
    text = "**POSITION**\n- use three aggregates\n- keep it small\n\n**RISKS**\n- replay cost"
    assert parse_sections(text) == {
        "POSITION": ["use three aggregates", "keep it small"],
        "RISKS": ["replay cost"],
    }


def test_parse_sections_returns_empty_for_a_free_form_reply() -> None:
    assert parse_sections("I think the design is fine, mostly.") == {}


def test_parse_sections_accepts_aliases() -> None:
    assert parse_sections("RISK: one\nFINAL RECOMMENDATION: ship it\nBOUNDARY CHECK: none") == {
        "RISKS": ["one"],
        "RECOMMENDATION": ["ship it"],
        "BOUNDARY_CHECK": ["none"],
    }


def test_contract_instruction_names_every_section() -> None:
    text = contract_instruction(["POSITION", "RISKS"])
    assert "POSITION" in text and "RISKS" in text


def test_the_ledger_collects_what_the_roles_said() -> None:
    ledger = Ledger.from_log(
        [
            ("CATALOG", "whatever"),
            ("ARCHITECT", SECTIONED),
            ("CRITIC", "CRITIC: CRITIQUE: replay cost\nRISKS: a rewrite nobody needs"),
            ("MODERATOR", "<final>done</final>"),
        ]
    )
    assert ledger.participants == ["ARCHITECT", "CRITIC"]
    assert ledger.recommendations == ["ARCHITECT: prototype the log"]
    assert ledger.risks == ["ARCHITECT: replay cost", "CRITIC: a rewrite nobody needs"]
    assert ledger.critiques == ["CRITIC: replay cost"]


def test_the_ledger_ignores_a_free_form_reply() -> None:
    ledger = Ledger.from_log([("SME", "no sections here at all")])
    assert ledger.participants == []
    assert ledger.positions == []


def test_an_outcome_profile_loads_and_its_names_are_listed(tmp_path: Path) -> None:
    (tmp_path / "proposal.json").write_text(
        json.dumps(
            {
                "id": "proposal",
                "name": "Proposal",
                "artifacts": [{"type": "report", "template": "p.md", "output": "p.md"}],
            }
        )
    )
    registry = OutcomeRegistry(tmp_path)
    assert registry.names() == ["proposal"]
    profile = registry.load("proposal")
    assert profile.name == "Proposal"
    assert profile.artifacts[0].template == "p.md"


def test_a_missing_outcome_profile_names_the_ones_that_exist(tmp_path: Path) -> None:
    (tmp_path / "proposal.json").write_text('{"id": "proposal", "name": "P"}')
    with pytest.raises(FileNotFoundError, match="proposal"):
        OutcomeRegistry(tmp_path).load("nope")


def test_the_renderer_fills_the_template_and_leaves_unknown_placeholders(tmp_path: Path) -> None:
    (tmp_path / "p.md").write_text(
        "# $problem\n\n$final\n\n$recommendations\n\n$risks\n\n$confidence\n$unknown"
    )
    profile = OutcomeRegistry(tmp_path / "outcomes").load("x") if False else None  # noqa: SIM108
    from mantrana.outcomes import ArtifactSpec, OutcomeProfile

    profile = OutcomeProfile(
        id="p", name="P", artifacts=[ArtifactSpec(template="p.md", output="p.md")]
    )
    ledger = Ledger.from_log([("ARCHITECT", SECTIONED)])
    artifacts = ArtifactRenderer(tmp_path).render(profile, "the problem", "the final", ledger)
    assert len(artifacts) == 1
    assert artifacts[0].filename == "p.md"
    text = artifacts[0].content
    assert "# the problem" in text and "the final" in text
    assert "- ARCHITECT: prototype the log" in text
    assert "$unknown" in text  # safe_substitute: a typo in a template never crashes a run


def test_a_missing_template_is_an_error(tmp_path: Path) -> None:
    from mantrana.outcomes import ArtifactSpec, OutcomeProfile

    profile = OutcomeProfile(
        id="p", name="P", artifacts=[ArtifactSpec(template="gone.md", output="g.md")]
    )
    with pytest.raises(FileNotFoundError, match="gone.md"):
        ArtifactRenderer(tmp_path).render(profile, "p", "f", Ledger())


def test_write_artifact_keeps_everything_inside_artifacts(tmp_path: Path) -> None:
    writer = SessionWriter(tmp_path, "a problem")
    path = writer.write_artifact("proposal.md", "content")
    assert path == writer.dir / "artifacts" / "proposal.md"
    assert path.read_text() == "content"
    for bad in ("../escape.md", "/etc/passwd"):
        with pytest.raises(ValueError, match="artifacts"):
            writer.write_artifact(bad, "x")


def test_write_ledger_writes_the_ledger_json(tmp_path: Path) -> None:
    writer = SessionWriter(tmp_path, "a problem")
    ledger = Ledger.from_log([("ARCHITECT", SECTIONED)])
    path = writer.write_ledger(ledger)
    assert json.loads(path.read_text())["recommendations"] == ["ARCHITECT: prototype the log"]


def test_the_default_workspace_is_the_repo_config() -> None:
    ws = load_workspace(ROOT, None)
    assert ws.name == "default"
    assert ws.root == ROOT
    assert ws.config.agents  # the repo's own council.yaml
    assert load_workspace(ROOT, "default").name == "default"


def test_a_named_workspace_loads_its_own_config_roles_and_outcome() -> None:
    ws = load_workspace(ROOT, "loan_management")
    assert ws.root == ROOT / "workspaces" / "loan_management"
    assert ws.outcome is not None and ws.outcome.id == "proposal"
    assert ws.renderer is not None
    assert set(ws.config.agents) == {"SME", "ARCHITECT", "CRITIC", "COMPLIANCE"}
    # the role mandates are the workspace's own files
    assert (ws.root / ws.config.agents["SME"].prompt).is_file()
    assert (ws.root / ws.config.moderator.prompt).is_file()
    assert ws.config.agents["SME"].contract == ["POSITION", "RISKS", "RECOMMENDATION", "CONFIDENCE"]


def test_an_unknown_workspace_lists_the_ones_that_exist() -> None:
    with pytest.raises(FileNotFoundError, match="loan_management"):
        load_workspace(ROOT, "no_such_workspace")
    assert "loan_management" in available(ROOT)


def test_a_workspace_run_writes_the_ledger_and_renders_its_artifact(tmp_path: Path) -> None:
    ws = load_workspace(ROOT, "loan_management")
    script = {
        "moderator": [
            "<start>\n@ARCHITECT — design\n@CRITIC — challenge\n</start>",
            "<final>prototype the event log first</final>",
        ],
        "ARCHITECT": [SECTIONED],
        "CRITIC": ["CRITIC: CRITIQUE: replay cost is unmeasured\nRISKS: a rewrite nobody needs"],
        "COMPLIANCE": ["COMPLIANCE: POSITION: monthly snapshots\nCONFIDENCE: high"],
        "SME": ["SME: POSITION: atomic transactions"],
    }
    clients = {
        role: FakeClient(role, script.get(role, [])) for role in ["moderator", *ws.config.agents]
    }
    writer = SessionWriter(tmp_path, "design a loan platform")
    final, _log = asyncio.run(
        run_council(
            "design a loan platform",
            ws.config,
            ws.root,
            clients,
            writer=writer,
            outcome=ws.outcome,
            renderer=ws.renderer,
        )
    )
    assert final == "prototype the event log first"

    ledger = json.loads((writer.dir / "ledger.json").read_text())
    assert "ARCHITECT: prototype the log" in ledger["recommendations"]
    assert "CRITIC: replay cost is unmeasured" in ledger["critiques"]

    artifact = (writer.dir / "artifacts" / "proposal.md").read_text()
    assert "prototype the event log first" in artifact
    assert "- ARCHITECT: prototype the log" in artifact
    assert "- ARCHITECT: replay cost" in artifact
    assert "participants: ARCHITECT, CRITIC, COMPLIANCE" in artifact  # SME never spoke


# --- the parser: markdown wrappers, plurals, unknown headers ---------------


@pytest.mark.parametrize(
    "text",
    ["**POSITION**: a", "**POSITION:** a", "__POSITION__: a", "*POSITION*: a"],
)
def test_parse_sections_reads_a_markdown_wrapped_header(text: str) -> None:
    assert parse_sections(text) == {"POSITION": ["a"]}


def test_a_wrapped_header_ends_the_section_above_it() -> None:
    assert parse_sections("POSITION: a\n**RISKS**: b") == {"POSITION": ["a"], "RISKS": ["b"]}


def test_parse_sections_knows_the_plural_section_names() -> None:
    text = "IMPROVEMENTS: a\nCRITIQUES: b\nPOSITIONS: c\nRECOMMENDATIONS: d"
    assert parse_sections(text) == {
        "IMPROVEMENT": ["a"],
        "CRITIQUE": ["b"],
        "POSITION": ["c"],
        "RECOMMENDATION": ["d"],
    }


def test_an_unknown_header_opens_its_own_section_not_the_one_above() -> None:
    assert parse_sections("POSITION: a\nSUMMARY: blurb\nRISKS: b") == {
        "POSITION": ["a"],
        "SUMMARY": ["blurb"],
        "RISKS": ["b"],
    }


def test_the_ledger_ignores_an_unknown_section() -> None:
    ledger = Ledger.from_log([("ARCHITECT", "POSITION: a\nSUMMARY: blurb")])
    assert ledger.positions == ["ARCHITECT: a"]
    assert ledger.risks == []
    assert "SUMMARY" not in ledger.to_dict()


def test_a_role_that_answers_only_free_form_is_not_a_participant() -> None:
    ledger = Ledger.from_log([("ARCHITECT", "ARCHITECT: a free-form answer")])
    assert ledger.participants == []


# --- config: a contract must name a section the parser can read -----------


def test_a_contract_name_the_parser_cannot_read_is_a_config_error() -> None:
    from pydantic import ValidationError

    from mantrana.config import AgentConfig

    with pytest.raises(ValidationError, match="unknown contract section"):
        AgentConfig(prompt="x.md", model="m", contract=["SUMMARY"])


def test_a_contract_name_is_stored_canonically() -> None:
    from mantrana.config import AgentConfig

    assert AgentConfig(prompt="x.md", model="m", contract=["position", "risks"]).contract == [
        "POSITION",
        "RISKS",
    ]


# --- the contract block reaches the prompt --------------------------------


def test_the_contract_block_is_in_the_prompt_when_a_role_has_a_contract() -> None:
    from mantrana.agents import ChatAgent
    from mantrana.config import AgentConfig
    from mantrana.log import Log

    config = AgentConfig(prompt="p.md", model="m", contract=["POSITION", "RISKS"])
    agent = ChatAgent("ARCHITECT", config, "the mandate", FakeClient("ARCHITECT", []))
    log = Log()
    log.pin("PROBLEM", "the problem")

    prompt = agent.build_prompt(log, "what do you think?")
    assert "Response format" in prompt
    assert "POSITION" in prompt and "RISKS" in prompt
    assert "Respond in under 150 words" in prompt


def test_no_contract_block_without_a_contract() -> None:
    from mantrana.agents import ChatAgent
    from mantrana.config import AgentConfig
    from mantrana.log import Log

    config = AgentConfig(prompt="p.md", model="m")
    agent = ChatAgent("ARCHITECT", config, "the mandate", FakeClient("ARCHITECT", []))
    log = Log()
    log.pin("PROBLEM", "the problem")
    assert "Response format" not in agent.build_prompt(log, "q")


def test_the_contract_block_is_in_the_threaded_prompt() -> None:
    from mantrana.agents import ChatAgent
    from mantrana.config import AgentConfig
    from mantrana.log import Log

    class Threaded(FakeClient):
        threaded = True

    config = AgentConfig(prompt="p.md", model="m", contract=["RISKS"])
    agent = ChatAgent("ARCHITECT", config, "the mandate", Threaded("ARCHITECT", []))
    log = Log()
    log.pin("PROBLEM", "the problem")
    prompt, _cursor = agent.thread_prompt(log, "q")
    assert "Response format" in prompt and "RISKS" in prompt


# --- an artifact error never costs the synthesis ---------------------------


def test_an_artifact_error_keeps_final_md_and_is_a_system_line(tmp_path: Path) -> None:
    from mantrana.outcomes import ArtifactSpec, OutcomeProfile

    ws = load_workspace(ROOT, "loan_management")
    broken = OutcomeProfile(
        id="broken",
        name="Broken",
        artifacts=[ArtifactSpec(template="no_such_template.md", output="out.md")],
    )
    script = {
        "moderator": ["<start>\n@ARCHITECT — design\n</start>", "<final>the synthesis</final>"],
        "ARCHITECT": [SECTIONED],
    }
    clients = {
        role: FakeClient(role, script.get(role, [])) for role in ["moderator", *ws.config.agents]
    }
    writer = SessionWriter(tmp_path, "a problem")

    final, log = asyncio.run(
        run_council(
            "a problem",
            ws.config,
            ws.root,
            clients,
            writer=writer,
            outcome=broken,
            renderer=ws.renderer,
        )
    )

    assert final == "the synthesis"
    assert writer.final_path.exists()  # the synthesis survived the bad template
    assert writer.final_path.read_text().strip().endswith("the synthesis")
    assert any(e.who == "SYSTEM" and "artifact rendering failed" in e.text for e in log.entries)


def test_an_empty_artifact_name_is_rejected(tmp_path: Path) -> None:
    writer = SessionWriter(tmp_path, "a problem")
    with pytest.raises(ValueError, match="artifacts"):
        writer.write_artifact("", "x")


# --- workspace and outcome names are names, not paths ---------------------


@pytest.mark.parametrize("bad", ["../x", "/tmp/x", "a/b"])
def test_a_workspace_name_cannot_be_a_path(bad: str) -> None:
    with pytest.raises(ValueError, match="plain name"):
        load_workspace(ROOT, bad)


def test_an_outcome_id_cannot_be_a_path(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="plain name"):
        OutcomeRegistry(tmp_path).load("../../x")


def test_a_workspace_with_bad_yaml_is_a_clean_error(tmp_path: Path) -> None:
    ws = tmp_path / "workspaces" / "broken"
    ws.mkdir(parents=True)
    (ws / "council.yaml").write_text("agents: [unclosed", encoding="utf-8")
    with pytest.raises(ValueError, match="bad council.yaml"):
        load_workspace(tmp_path, "broken")


def test_a_workspace_with_a_list_council_yaml_is_a_clean_error(tmp_path: Path) -> None:
    ws = tmp_path / "workspaces" / "listy"
    ws.mkdir(parents=True)
    (ws / "council.yaml").write_text("- a\n- b\n", encoding="utf-8")
    with pytest.raises(ValueError, match="bad council.yaml"):
        load_workspace(tmp_path, "listy")


def test_a_malformed_placeholder_is_left_as_written(tmp_path: Path) -> None:
    """safe_substitute never raises: a stray $ or an open ${ stays in the text."""
    from mantrana.outcomes import ArtifactSpec, OutcomeProfile

    (tmp_path / "t.md").write_text("a $ b ${ c $unknown $risks", encoding="utf-8")
    profile = OutcomeProfile(
        id="p", name="P", artifacts=[ArtifactSpec(template="t.md", output="t.md")]
    )
    ledger = Ledger.from_log([("ARCHITECT", "RISKS: replay cost")])
    content = ArtifactRenderer(tmp_path).render(profile, "p", "f", ledger)[0].content
    assert content == "a $ b ${ c $unknown - ARCHITECT: replay cost"


def test_final_md_is_on_disk_before_the_artifacts_are_rendered(tmp_path: Path) -> None:
    ws = load_workspace(ROOT, "loan_management")
    writer = SessionWriter(tmp_path, "a problem")
    seen: list[bool] = []

    class CheckingRenderer:
        def render(self, outcome, problem, final, ledger):  # noqa: ANN001, ANN202
            seen.append(writer.final_path.exists())
            return []

    script = {
        "moderator": ["<start>\n@ARCHITECT — design\n</start>", "<final>done</final>"],
        "ARCHITECT": [SECTIONED],
    }
    clients = {
        role: FakeClient(role, script.get(role, [])) for role in ["moderator", *ws.config.agents]
    }
    from mantrana.outcomes import OutcomeProfile

    asyncio.run(
        run_council(
            "a problem",
            ws.config,
            ws.root,
            clients,
            writer=writer,
            outcome=OutcomeProfile(id="p", name="P"),
            renderer=CheckingRenderer(),  # type: ignore[arg-type]
        )
    )
    assert seen == [True]


def test_a_malformed_default_council_yaml_is_a_clean_error(tmp_path: Path) -> None:
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "council.yaml").write_text("agents: [unclosed", encoding="utf-8")
    with pytest.raises(ValueError, match="bad council.yaml"):
        load_workspace(tmp_path, None)

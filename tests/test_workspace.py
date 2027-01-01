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

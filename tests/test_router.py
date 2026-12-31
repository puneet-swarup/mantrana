import re
from pathlib import Path

import pytest

from mantrana.config import CouncilConfig
from mantrana.router import MissingFinalError, Router


@pytest.fixture
def config() -> CouncilConfig:
    return CouncilConfig.load(Path(__file__).parent.parent)


def test_parse_targets(config: CouncilConfig) -> None:
    r = Router(config)
    assert r.parse_targets("@ARCHITECT — design it\n@CRITIC — break it") == [
        "ARCHITECT",
        "CRITIC",
    ]


def test_parse_targets_dedup(config: CouncilConfig) -> None:
    r = Router(config)
    assert r.parse_targets("@SME do this. @SME also that.") == ["SME"]


def test_parse_start(config: CouncilConfig) -> None:
    r = Router(config)
    reply = "<start>\n@ARCHITECT — why\n@CRITIC — why\n</start>"
    assert r.parse_start(reply) == ["ARCHITECT", "CRITIC"]


def test_is_final(config: CouncilConfig) -> None:
    r = Router(config)
    assert r.is_final("<final>done</final>")
    assert not r.is_final("@SME — more please")


def test_extract_final(config: CouncilConfig) -> None:
    r = Router(config)
    assert r.extract_final("<final>result here</final>") == "result here"


def test_enforce_invariants_loan(config: CouncilConfig) -> None:
    r = Router(config)
    result = r.enforce_invariants(["ARCHITECT"], "design a loan system")
    assert "CRITIC" in result
    assert "COMPLIANCE" in result
    assert "ARCHITECT" in result


def test_enforce_invariants_unrelated(config: CouncilConfig) -> None:
    r = Router(config)
    result = r.enforce_invariants(["ARCHITECT"], "design a UI widget")
    assert "CRITIC" in result
    assert "COMPLIANCE" not in result


# ── parametric targets, ordering, word boundaries, strict final ─────────────

CATALOG_TOKEN = re.compile(r"@[A-Za-z][A-Za-z0-9_\-]*")


def test_parametric_targets_are_parsed_whole(config: CouncilConfig) -> None:
    r = Router(config)
    assert r.parse_targets("@SME-payments — pricing?") == ["SME-PAYMENTS"]
    assert r.parse_targets("@REGION-india @INDUSTRY-banking") == [
        "REGION-INDIA",
        "INDUSTRY-BANKING",
    ]
    assert r.parse_targets("@sme @critic") == ["SME", "CRITIC"]


def test_parametric_target_resolves_to_its_base_role(config: CouncilConfig) -> None:
    r = Router(config)
    assert r.resolve("SME-PAYMENTS", config.agents) == ("SME", "payments")
    assert r.resolve("ARCHITECT", config.agents) == ("ARCHITECT", None)
    assert r.resolve("REGION-INDIA", config.agents) == ("REGION-INDIA", None)


def test_every_catalog_target_survives_the_parser(root: Path, config: CouncilConfig) -> None:
    """Contract test: the router must parse every @NAME the catalog advertises."""
    router = Router(config)
    tokens = CATALOG_TOKEN.findall(config.read_catalog(root))
    assert len(tokens) > 20
    for token in tokens:
        expected = token[1:].rstrip("-").upper()
        assert router.parse_targets(token) == [expected], token


def test_enforce_invariants_keeps_the_moderator_order(config: CouncilConfig) -> None:
    r = Router(config)
    result = r.enforce_invariants(["CRITIC", "ARCHITECT"], "design a loan system")
    assert result[:2] == ["CRITIC", "ARCHITECT"]
    assert result == ["CRITIC", "ARCHITECT", "COMPLIANCE"]


def test_enforce_invariants_matches_whole_words_only(config: CouncilConfig) -> None:
    r = Router(config)
    # "philosophy" contains "phi" but is not the health domain keyword
    assert r.enforce_invariants(["ARCHITECT"], "design a philosophy seminar tracker") == [
        "ARCHITECT",
        "CRITIC",
    ]


def test_extract_final_strict_raises_when_missing(config: CouncilConfig) -> None:
    r = Router(config)
    with pytest.raises(MissingFinalError):
        r.extract_final("@CRITIC — more please", strict=True)
    assert r.extract_final("@CRITIC — more please") == "@CRITIC — more please"


def test_an_email_address_is_not_a_target(config: CouncilConfig) -> None:
    r = Router(config)
    assert r.parse_targets("@ARCHITECT — ping bob@example.com") == ["ARCHITECT"]

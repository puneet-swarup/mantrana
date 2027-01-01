"""The stage 4 routing evaluation: the metric, the eval set, the dry run."""

import asyncio
import importlib.util
from pathlib import Path

import yaml

from mantrana.contract import Ledger
from mantrana.workspace import load_workspace

ROOT = Path(__file__).parent.parent


def harness():  # noqa: ANN201 - the module object
    spec = importlib.util.spec_from_file_location(
        "routing_eval", ROOT / "scripts" / "routing_eval.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def problems() -> list[dict[str, str]]:
    data = yaml.safe_load((ROOT / "evals" / "routing_problems.yaml").read_text(encoding="utf-8"))
    return data["problems"]


def test_the_eval_set_has_twenty_distinct_problems() -> None:
    items = problems()
    assert len(items) == 20
    assert len({p["id"] for p in items}) == 20
    assert all(p["problem"].strip() for p in items)


def test_a_routed_role_with_a_new_claim_scores_one() -> None:
    ledger = Ledger.from_log(
        [
            ("ARCHITECT", "RECOMMENDATION: use an append-only audit table"),
            (
                "COMPLIANCE",
                "RECOMMENDATION: keep the regulator export immutable for eight years",
            ),
        ]
    )
    out = harness().score_run(ledger, ["ARCHITECT"])
    assert out["score"] == 1
    assert out["routed_roles"] == ["COMPLIANCE"]
    assert out["distinct_claims"]


def test_a_routed_claim_that_repeats_the_panel_scores_zero() -> None:
    ledger = Ledger.from_log(
        [
            ("ARCHITECT", "RISKS: replay cost grows with the audit trail"),
            ("CRITIC", "RISKS: replay cost grows with the audit trail"),
        ]
    )
    out = harness().score_run(ledger, ["ARCHITECT"])
    assert out["score"] == 0
    assert out["routed_roles"] == ["CRITIC"]  # routed, but said nothing new


def test_a_panel_claim_is_never_scored() -> None:
    ledger = Ledger.from_log([("ARCHITECT", "RECOMMENDATION: prototype the event log")])
    out = harness().score_run(ledger, ["ARCHITECT"])
    assert out["score"] == 0
    assert out["routed_roles"] == []


def test_jaccard_and_the_word_filter() -> None:
    h = harness()
    assert h.jaccard({"alpha"}, {"alpha"}) == 1.0
    assert h.jaccard({"alpha"}, {"beta"}) == 0.0
    assert "the" not in h.words("the architecture")
    assert "architecture" in h.words("the architecture")


def test_a_dry_run_returns_one_result_per_problem() -> None:
    h = harness()
    ws = load_workspace(ROOT, None)
    results = asyncio.run(
        h.evaluate(problems()[:2], ws.config, ws.root, h.DEFAULT_PANEL, live=False)
    )
    assert len(results) == 2
    for result in results:
        assert {"id", "score", "routed_roles", "distinct_claims"} <= set(result)

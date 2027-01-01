#!/usr/bin/env python3
"""Stage 4 — the routing evidence run.

For each problem in ``evals/routing_problems.yaml`` the council runs twice:

* **dynamic** — the moderator routes (the default);
* **fixed**   — the same panel speaks every round and the moderator only
  synthesises.

The metric: *did a role the moderator routed to — a role the fixed panel would
never have invited — add a claim the panel would have missed?*

A claim is a ledger line (recommendation, risk, critique, improvement) from a
role's structured reply. It is **distinct** when its content words overlap every
fixed-panel claim's by less than ``DISTINCT_THRESHOLD`` (Jaccard). A problem
scores 1 when at least one distinct claim came from a role outside the panel.

    python scripts/routing_eval.py             # dry run, fake clients: no evidence
    python scripts/routing_eval.py --live      # real models through forge-agent
"""

from __future__ import annotations

import argparse
import asyncio
import json
import re
import sys
from pathlib import Path
from typing import Any, TypedDict

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT))

import yaml  # noqa: E402

from mantrana.clients import FakeClient, build_clients, load_model_registry  # noqa: E402
from mantrana.clients.base import ModelClient  # noqa: E402
from mantrana.config import CouncilConfig  # noqa: E402
from mantrana.contract import Ledger  # noqa: E402
from mantrana.orchestrator import run_council  # noqa: E402
from mantrana.workspace import load_workspace  # noqa: E402

DEFAULT_PANEL = ["ARCHITECT", "CRITIC", "SME"]
DISTINCT_THRESHOLD = 0.4
CLAIM_BUCKETS = ("recommendations", "risks", "critiques", "improvements")
_WORD = re.compile(r"[a-z]{4,}")
_STOP = {
    "that",
    "this",
    "with",
    "from",
    "have",
    "will",
    "must",
    "they",
    "them",
    "then",
    "than",
    "when",
    "what",
    "which",
    "would",
    "could",
    "should",
    "into",
    "over",
    "only",
    "also",
    "more",
    "most",
    "some",
    "such",
    "your",
    "each",
    "about",
    "after",
    "before",
    "there",
    "their",
    "these",
    "those",
    "because",
}


def words(text: str) -> set[str]:
    return {w for w in _WORD.findall(text.lower()) if w not in _STOP}


def jaccard(a: set[str], b: set[str]) -> float:
    if not a and not b:
        return 1.0
    return len(a & b) / len(a | b)


class Score(TypedDict):
    routed_roles: list[str]
    distinct_claims: list[str]
    score: int


def claims_of(ledger: Ledger) -> list[tuple[str, str]]:
    """(role, claim text) for every ledger line, the 'ROLE: ' prefix stripped."""
    out: list[tuple[str, str]] = []
    for bucket in CLAIM_BUCKETS:
        for line in getattr(ledger, bucket):
            role, _, text = line.partition(": ")
            out.append((role, text))
    return out


def score_run(ledger: Ledger, panel: list[str]) -> Score:
    """The metric for one problem: did a routed role add a distinct claim?"""
    claims = claims_of(ledger)
    panel_words = [words(text) for role, text in claims if role in panel]
    routed: list[str] = []
    distinct: list[str] = []
    for role, text in claims:
        if role in panel:
            continue
        if role not in routed:
            routed.append(role)
        w = words(text)
        if all(jaccard(w, other) < DISTINCT_THRESHOLD for other in panel_words):
            distinct.append(f"{role}: {text}")
    return {
        "routed_roles": routed,
        "distinct_claims": distinct,
        "score": 1 if distinct else 0,
    }


def make_config(config: CouncilConfig, routing: str, panel: list[str]) -> CouncilConfig:
    cfg = config.model_copy(deep=True)
    cfg.loop.routing = routing  # type: ignore[assignment]
    cfg.loop.fixed_panel = list(panel) if routing == "fixed" else []
    return cfg


def clients_for(
    config: CouncilConfig, root: Path, live: bool, routing: str
) -> dict[str, ModelClient]:
    if live:
        return build_clients(config, load_model_registry(ROOT), root)
    from main import FAKE_SCRIPT  # the demo script, so a dry run needs no model

    clients: dict[str, ModelClient] = {}
    for role in ["moderator", *config.agents]:
        script = list(FAKE_SCRIPT.get(role, []))
        if role == "moderator" and routing == "fixed":
            # the moderator is called once, to synthesise — not to route
            script = script[-1:]
        clients[role] = FakeClient(role, script)
    return clients


async def evaluate(
    problems: list[dict[str, str]], config: CouncilConfig, root: Path, panel: list[str], live: bool
) -> list[dict[str, Any]]:
    results: list[dict[str, Any]] = []
    for item in problems:
        dynamic_cfg = make_config(config, "dynamic", panel)
        fixed_cfg = make_config(config, "fixed", panel)

        final_d, log_d = await run_council(
            item["problem"], dynamic_cfg, root, clients_for(dynamic_cfg, root, live, "dynamic")
        )
        ledger_d = Ledger.from_log([(e.who, e.text) for e in log_d.entries])

        final_f, log_f = await run_council(
            item["problem"], fixed_cfg, root, clients_for(fixed_cfg, root, live, "fixed")
        )
        ledger_f = Ledger.from_log([(e.who, e.text) for e in log_f.entries])

        scored = score_run(ledger_d, panel)
        results.append(
            {
                "id": item["id"],
                "title": item.get("title", ""),
                "dynamic_speakers": sorted(ledger_d.participants),
                "fixed_speakers": sorted(ledger_f.participants),
                "dynamic_final_len": len(final_d),
                "fixed_final_len": len(final_f),
                **scored,
            }
        )
    return results


def main() -> int:
    parser = argparse.ArgumentParser(description="Stage 4 routing evidence run.")
    parser.add_argument("--live", action="store_true", help="real models through forge-agent")
    parser.add_argument("--problems", default=str(ROOT / "evals" / "routing_problems.yaml"))
    parser.add_argument("--panel", default="", help="comma-separated fixed panel")
    parser.add_argument("--limit", type=int, default=0, help="first N problems only")
    parser.add_argument("--out", default="", help="write the JSON result here")
    args = parser.parse_args()

    workspace = load_workspace(ROOT, None)
    config = workspace.config
    panel = (
        [p.strip() for p in args.panel.split(",") if p.strip()]
        or config.loop.fixed_panel
        or DEFAULT_PANEL
    )
    problems = yaml.safe_load(Path(args.problems).read_text(encoding="utf-8"))["problems"]
    if args.limit:
        problems = problems[: args.limit]

    results = asyncio.run(evaluate(problems, config, workspace.root, panel, args.live))

    scored = sum(int(r["score"]) for r in results)
    routed = sum(1 for r in results if r["routed_roles"])
    mode = "live" if args.live else "dry-run (fake clients — not evidence)"

    print(f"routing eval — {len(results)} problems, panel {', '.join(panel)} — {mode}")
    for r in results:
        print(
            f"  {r['id']:<22} score={r['score']}  routed={','.join(r['routed_roles']) or '-'}"
            f"  distinct={len(r['distinct_claims'])}"
        )
    print(f"total: {scored}/{len(results)} problems had a distinct claim from a routed role")
    print(f"       the moderator routed outside the panel in {routed}/{len(results)}")

    if args.out:
        Path(args.out).write_text(
            json.dumps(
                {
                    "mode": "live" if args.live else "dry-run",
                    "panel": panel,
                    "problems": results,
                    "totals": {
                        "problems": len(results),
                        "scored": scored,
                        "routed": routed,
                    },
                },
                indent=2,
            ),
            encoding="utf-8",
        )
        print(f"wrote {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

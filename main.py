"""Entry point. Runs the council with fake clients, or live with --live."""

import argparse
import asyncio
from collections.abc import Callable
from pathlib import Path

from mantrana.clients import FakeClient, build_clients, load_model_registry
from mantrana.orchestrator import run_council
from mantrana.session import SessionWriter
from mantrana.workspace import load_workspace

FAKE_SCRIPT: dict[str, list[str]] = {
    "moderator": [
        "<start>\n@ARCHITECT — design the system\n@CRITIC — challenge the design\n</start>",
        "@SME — what are the domain invariants I should not get wrong?",
        "<final>Council converged on a modular, event-sourced design. "
        "SME flagged atomicity invariants. CRITIC flagged replay cost as a "
        "potential over-engineering. Recommend: prototype the event log, "
        "measure replay latency, then decide whether to keep it.</final>",
    ],
    "ARCHITECT": [
        "ARCHITECT: POSITION: Separate domain into three aggregates: Loan, Schedule, "
        "Transaction. Event sourcing for the audit trail.\n"
        "RISKS: replay cost grows with the audit trail.\n"
        "RECOMMENDATION: prototype the event log and measure replay latency.\n"
        "CONFIDENCE: medium"
    ],
    "CRITIC": [
        "CRITIC: CRITIQUE: Event sourcing adds replay cost. For a small system this "
        "is over-engineering. What is the actual audit requirement? If it is just "
        "'who changed what', an append-only audit table is simpler.\n"
        "RISKS: a rewrite nobody needs.\n"
        "RECOMMENDATION: an append-only audit table unless replay is proven necessary.\n"
        "CONFIDENCE: high",
        "CRITIC: CRITIQUE: Replay cost is the only open question; everything else is "
        "settled.\nRECOMMENDATION: keep the prototype decision.\nCONFIDENCE: medium",
    ],
    "SME": [
        "SME: POSITION: invariants — each transaction is atomic; balance never goes "
        "negative mid-transaction; interest accrues per-day, not per-month. Do not "
        "conflate principal with outstanding.\n"
        "RISKS: day-count basis and rounding have no written rule yet.\n"
        "RECOMMENDATION: write the day-count and rounding rule before any code.\n"
        "CONFIDENCE: high",
        "SME: POSITION: day-count basis and rounding still need a written rule.\n"
        "CONFIDENCE: high",
    ],
    "COMPLIANCE": [
        "COMPLIANCE: POSITION: RBI requires monthly snapshots for restructured loans. "
        "A reporting table separate from the operational model. Retention: 8 years "
        "minimum.\n"
        "RISKS: an audit trail that cannot be exported to the regulator.\n"
        "RECOMMENDATION: keep the reporting tables separate and immutable.\n"
        "CONFIDENCE: high",
        "COMPLIANCE: POSITION: nothing further — retention and reporting tables "
        "stand.\nCONFIDENCE: high",
    ],
}


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run a Mantrana council.")
    parser.add_argument(
        "--live",
        action="store_true",
        help="use the config/models.yaml bindings (forge-agent) instead of the fake script",
    )
    parser.add_argument(
        "--problem",
        default="Design a loan management system with audit trail.",
        help="the problem statement to put to the council",
    )
    parser.add_argument(
        "--sessions-dir",
        default="sessions",
        help="where the transcript of this run is written (default: ./sessions)",
    )
    parser.add_argument(
        "--workspace",
        default=None,
        help="a workspace profile under workspaces/ (default: the repo config)",
    )
    parser.add_argument(
        "--interactive",
        action="store_true",
        help="pause between rounds: type guidance, or Enter to continue, or 'quit' to stop",
    )
    return parser.parse_args()


def make_human_input(transcript: Path) -> Callable[[int], str | None]:
    """Ask the human between rounds; the line is appended to the log as [HUMAN]."""

    def human_input(round_number: int) -> str | None:
        print(
            f"\n--- round {round_number} --- press Enter to continue, "
            f"type guidance, or 'quit' to stop. Live view: {transcript}"
        )
        try:
            line = input("> ").strip()
        except EOFError:
            return None
        if line.lower() == "quit":
            print(f"stopped by the human. Transcript: {transcript}", flush=True)
            raise SystemExit(0)
        return line or None

    return human_input


async def main() -> None:
    args = parse_args()
    repo_root = Path(__file__).parent
    try:
        workspace = load_workspace(repo_root, args.workspace)
    except (FileNotFoundError, ValueError) as exc:
        raise SystemExit(f"council run failed: {exc}") from exc
    config = workspace.config
    root = workspace.root

    models = {"moderator": config.moderator.model}
    models.update({role: acfg.model for role, acfg in config.agents.items()})
    settings = {
        "models": models,
        "live": args.live,
        "interactive": args.interactive,
        "workspace": workspace.name,
        "outcome": workspace.outcome.id if workspace.outcome else None,
    }

    try:
        writer = SessionWriter(Path(args.sessions_dir), args.problem, settings=settings)
    except OSError as exc:
        raise SystemExit(f"council run failed: cannot write the session: {exc}") from exc

    # Printed before the run starts, so `tail -f` can be pointed at it — and
    # flushed, so it is there even when stdout is a pipe or a file.
    print(f"Transcript: {writer.md_path}", flush=True)
    human = make_human_input(writer.md_path) if args.interactive else None

    try:
        if args.live:
            clients = build_clients(config, load_model_registry(repo_root), root)
        else:
            clients = {
                role: FakeClient(role, FAKE_SCRIPT.get(role, []))
                for role in ["moderator", *config.agents.keys()]
            }
        final, log = await run_council(
            args.problem,
            config,
            root,
            clients,
            writer=writer,
            human_input=human,
            outcome=workspace.outcome,
            renderer=workspace.renderer,
        )
    except (FileNotFoundError, KeyError, RuntimeError, TimeoutError, ValueError) as exc:
        raise SystemExit(f"council run failed: {exc} (transcript: {writer.md_path})") from exc

    print(f"Final:      {writer.final_path}")
    if workspace.outcome is not None:
        print(f"Artifacts:  {writer.dir / 'artifacts'}")

    print("=" * 70)
    print("COUNCIL LOG")
    print("=" * 70)
    print(log.render())
    print()
    print("=" * 70)
    print("FINAL SYNTHESIS")
    print("=" * 70)
    print(final)


def run() -> None:
    """Run the CLI, turning Ctrl-C into one line instead of a traceback."""
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        raise SystemExit("interrupted. The transcript is in the session directory.") from None


if __name__ == "__main__":
    run()

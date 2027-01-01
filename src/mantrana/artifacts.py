"""Render the workspace's artifacts from a finished council run.

Templates are `string.Template` text. `$problem`, `$final`, `$date`,
`$participants` and one placeholder per ledger section (`$recommendations`,
`$risks`, `$critiques`, `$positions`, `$improvements`, `$confidence`,
`$boundary_checks`) are filled in. `safe_substitute` never raises: an unknown
or malformed placeholder (a lone `$`, an unterminated `${`) is left exactly as
written. Rendering fails only on a missing or unreadable template file — and
the orchestrator records that as a SYSTEM line and keeps `final.md`.
"""

from dataclasses import dataclass
from datetime import date
from pathlib import Path
from string import Template

from .contract import Ledger
from .outcomes import OutcomeProfile


@dataclass
class Artifact:
    filename: str
    content: str


def _bullets(items: list[str]) -> str:
    if not items:
        return "- (none)"
    return "\n".join(f"- {item}" for item in items)


def build_context(problem: str, final: str, ledger: Ledger) -> dict[str, str]:
    return {
        "problem": problem,
        "final": final,
        "date": date.today().isoformat(),
        "participants": ", ".join(ledger.participants) or "(none)",
        "positions": _bullets(ledger.positions),
        "critiques": _bullets(ledger.critiques),
        "improvements": _bullets(ledger.improvements),
        "risks": _bullets(ledger.risks),
        "boundary_checks": _bullets(ledger.boundary_checks),
        "recommendations": _bullets(ledger.recommendations),
        "confidence": _bullets(ledger.confidence),
    }


class ArtifactRenderer:
    """Render an outcome profile's artifacts from its templates."""

    def __init__(self, templates_dir: Path):
        self.templates_dir = Path(templates_dir)

    def render(
        self, outcome: OutcomeProfile, problem: str, final: str, ledger: Ledger
    ) -> list[Artifact]:
        context = build_context(problem, final, ledger)
        artifacts: list[Artifact] = []
        for spec in outcome.artifacts:
            path = self.templates_dir / spec.template
            if not path.exists():
                raise FileNotFoundError(f"artifact template not found: {path}")
            content = Template(path.read_text(encoding="utf-8")).safe_substitute(context)
            artifacts.append(Artifact(filename=spec.output, content=content))
        return artifacts

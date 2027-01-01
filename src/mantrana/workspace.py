"""Workspace profiles.

A workspace is a named council: its own `council.yaml` (roles, loop budget,
invariants, outcome), its role mandates, the outcome profiles it can render and
the artifact templates.

    workspaces/<name>/
      council.yaml            roles, loop, invariants, outcome: <id>
      roles/*.md              the role mandates this workspace uses
      outcomes/<id>.json      which artifacts the run produces
      templates/artifacts/*.md
      sessions/               (where runs of this workspace can be written)

The repo's own `config/` + `prompts/` are the `default` workspace: `--workspace`
omitted (or `default`) loads them, and `config/outcomes/` +
`config/templates/artifacts/` hold the default outcome and templates.
"""

from dataclasses import dataclass
from pathlib import Path

from .artifacts import ArtifactRenderer
from .config import CouncilConfig
from .outcomes import OutcomeProfile, OutcomeRegistry


@dataclass(frozen=True)
class Workspace:
    name: str
    root: Path
    config: CouncilConfig
    outcome: OutcomeProfile | None = None
    renderer: ArtifactRenderer | None = None


def available(repo_root: Path) -> list[str]:
    """The workspace names that exist under `workspaces/` (not including default)."""
    workspaces = repo_root / "workspaces"
    if not workspaces.is_dir():
        return []
    return sorted(p.name for p in workspaces.iterdir() if (p / "council.yaml").is_file())


def load_workspace(repo_root: Path, name: str | None = None) -> Workspace:
    """Load the default workspace (the repo config) or `workspaces/<name>`."""
    if name in (None, "", "default"):
        label = "default"
        root = repo_root
        config = CouncilConfig.load(repo_root)
        outcomes_dir = repo_root / "config" / "outcomes"
        templates_dir = repo_root / "config" / "templates" / "artifacts"
    else:
        label = name
        root = repo_root / "workspaces" / name
        if not (root / "council.yaml").is_file():
            known = ", ".join(available(repo_root)) or "none"
            raise FileNotFoundError(
                f"workspace {name!r} not found under {repo_root / 'workspaces'} (known: {known})"
            )
        config = CouncilConfig.load_from(root)
        outcomes_dir = root / "outcomes"
        templates_dir = root / "templates" / "artifacts"

    outcome: OutcomeProfile | None = None
    renderer: ArtifactRenderer | None = None
    if config.outcome:
        outcome = OutcomeRegistry(outcomes_dir).load(config.outcome)
        renderer = ArtifactRenderer(templates_dir)

    return Workspace(label, root, config, outcome, renderer)

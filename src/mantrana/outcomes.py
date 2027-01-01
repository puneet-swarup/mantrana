"""Outcome profiles: which artifacts a workspace produces from a council run.

A workspace names one outcome (`outcome: proposal` in council.yaml). The
profile is a JSON file in the workspace's `outcomes/` directory:

    {
      "id": "proposal",
      "name": "Council Proposal",
      "artifacts": [
        {"type": "report", "template": "proposal.md", "output": "proposal.md"}
      ]
    }
"""

import json
import re
from pathlib import Path

from pydantic import BaseModel


class ArtifactSpec(BaseModel):
    type: str = "report"
    template: str
    output: str


class OutcomeProfile(BaseModel):
    id: str
    name: str
    description: str = ""
    artifacts: list[ArtifactSpec] = []


_ID = re.compile(r"^[a-z0-9][a-z0-9_-]*$")


class OutcomeRegistry:
    """The outcome profiles of one workspace (its `outcomes/` directory)."""

    def __init__(self, outcomes_dir: Path):
        self.outcomes_dir = Path(outcomes_dir)

    def names(self) -> list[str]:
        if not self.outcomes_dir.is_dir():
            return []
        return sorted(p.stem for p in self.outcomes_dir.glob("*.json"))

    def load(self, profile_id: str) -> OutcomeProfile:
        if not _ID.match(profile_id):
            raise ValueError(
                f"outcome id {profile_id!r} must be a plain name (letters, digits, _ and -)"
            )
        path = self.outcomes_dir / f"{profile_id}.json"
        if not path.exists():
            known = ", ".join(self.names()) or "none"
            raise FileNotFoundError(
                f"outcome profile {profile_id!r} not found in {self.outcomes_dir} (known: {known})"
            )
        data = json.loads(path.read_text(encoding="utf-8"))
        profile = OutcomeProfile(**data)
        if not profile.id:
            profile.id = profile_id
        return profile

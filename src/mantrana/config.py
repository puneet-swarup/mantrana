"""Configuration loading and validation."""

from pathlib import Path

import yaml
from pydantic import BaseModel


class InvariantRule(BaseModel):
    match: list[str]
    must_include: list[str]


class Invariants(BaseModel):
    always_include: list[str] = []
    per_domain: list[InvariantRule] = []


class ModeratorConfig(BaseModel):
    role: str
    prompt: str
    catalog: str
    model: str
    invariants: Invariants = Invariants()


class AgentConfig(BaseModel):
    prompt: str
    model: str
    max_words: int = 150
    type: str = "chat_agent"
    tools: list[str] = []
    # optional structured reply: the section names the role must use
    contract: list[str] = []


class LoopConfig(BaseModel):
    max_rounds: int = 3
    max_turns: int = 30
    log_trim_after: int = 15


class CouncilConfig(BaseModel):
    moderator: ModeratorConfig
    agents: dict[str, AgentConfig]
    loop: LoopConfig
    # the outcome profile the workspace renders when the run ends
    outcome: str | None = None

    @classmethod
    def load(cls, root: Path) -> "CouncilConfig":
        """The repo's default config: <root>/config/council.yaml."""
        return cls.load_from(root / "config")

    @classmethod
    def load_from(cls, directory: Path) -> "CouncilConfig":
        """A council.yaml that sits directly in `directory` (a workspace root)."""
        data = yaml.safe_load((directory / "council.yaml").read_text(encoding="utf-8"))
        return cls(**data)

    def read_prompt(self, root: Path, path: str) -> str:
        return (root / path).read_text(encoding="utf-8")

    def read_catalog(self, root: Path) -> str:
        return (root / self.moderator.catalog).read_text(encoding="utf-8")

"""Configuration loading and validation."""

from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, field_validator, model_validator

from .contract import CANONICAL, canonical_section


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

    @field_validator("contract")
    @classmethod
    def _known_sections(cls, value: list[str]) -> list[str]:
        """A contract naming a section the parser cannot read is a config error."""
        canonical: list[str] = []
        for name in value:
            resolved = canonical_section(name)
            if resolved is None:
                raise ValueError(
                    f"unknown contract section {name!r} (known: {', '.join(CANONICAL)})"
                )
            canonical.append(resolved)
        return canonical


class LoopConfig(BaseModel):
    max_rounds: int = 3
    max_turns: int = 30
    log_trim_after: int = 15
    # "dynamic": the moderator picks who speaks each round (the default).
    # "fixed": the same panel speaks every round, in order, and the moderator
    # only synthesises — the control arm for the routing evidence (stage 4).
    routing: Literal["dynamic", "fixed"] = "dynamic"
    fixed_panel: list[str] = []


class CouncilConfig(BaseModel):
    moderator: ModeratorConfig
    agents: dict[str, AgentConfig]
    loop: LoopConfig
    # the outcome profile the workspace renders when the run ends
    outcome: str | None = None

    @model_validator(mode="after")
    def _fixed_panel_is_a_panel(self) -> "CouncilConfig":
        """routing: fixed needs a panel of configured roles."""
        if self.loop.routing != "fixed":
            return self
        if not self.loop.fixed_panel:
            raise ValueError("loop.routing: fixed needs loop.fixed_panel (the roles that speak)")
        unknown = [role for role in self.loop.fixed_panel if role not in self.agents]
        if unknown:
            raise ValueError(
                f"loop.fixed_panel names unknown role(s): {', '.join(unknown)} "
                f"(configured: {', '.join(self.agents)})"
            )
        return self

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

"""Client factory. Maps a model name to a ModelClient instance.

Reads config/models.yaml and constructs the right client kind. The factory
is the single place where a model name becomes a live client, so the
orchestrator stays ignorant of how any model is reached.
"""

from pathlib import Path
from typing import Any

import yaml

from ..config import CouncilConfig
from .base import ModelClient
from .fake import FakeClient
from .forge_client import ForgeAgentClient


class UnknownClientKind(ValueError):
    """Raised when models.yaml names a client kind with no implementation."""


def load_model_registry(root: Path) -> dict[str, dict[str, Any]]:
    """Read config/models.yaml into a plain dict."""
    path = root / "config" / "models.yaml"
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    if not isinstance(data, dict):
        raise ValueError(f"{path} must contain a mapping of model name to config")
    return data


def build_client(
    model: str,
    role: str,
    registry: dict[str, dict[str, Any]],
    working_dir: Path | None = None,
) -> ModelClient:
    """Construct a client for one role from its model binding."""
    spec = registry.get(model)
    if spec is None:
        raise KeyError(f"Model {model!r} is not defined in config/models.yaml")

    kind = spec.get("client", "fake")

    if kind == "fake":
        return FakeClient(role)

    if kind == "forge":
        return ForgeAgentClient(
            command=str(spec.get("command") or "forge-agent"),
            model=str(spec.get("adapter") or model),
            session=role,
            working_dir=working_dir,
            timeout=float(spec.get("timeout", 900)),
        )

    raise UnknownClientKind(f"Unknown client kind {kind!r} for model {model!r}")


def build_clients(
    config: CouncilConfig,
    registry: dict[str, dict[str, Any]],
    working_dir: Path | None = None,
) -> dict[str, ModelClient]:
    """One client per council role, from the `model:` names in council.yaml."""
    clients: dict[str, ModelClient] = {
        "moderator": build_client(config.moderator.model, "moderator", registry, working_dir)
    }
    for role, acfg in config.agents.items():
        clients[role] = build_client(acfg.model, role, registry, working_dir)
    return clients

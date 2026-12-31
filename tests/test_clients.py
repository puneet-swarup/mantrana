"""Tests for the client factory and the forge-agent client."""

import asyncio
from pathlib import Path

import pytest

from mantrana.clients import (
    FakeClient,
    ForgeAgentClient,
    ForgeChatClient,
    UnknownClientKind,
    build_client,
    build_clients,
    load_model_registry,
)
from mantrana.config import CouncilConfig


@pytest.fixture
def registry() -> dict[str, dict]:
    return {
        "fake-model": {"client": "fake"},
        "cli-model": {"client": "forge", "adapter": "deepseek", "timeout": 30},
        "ask-model": {"client": "forge", "adapter": "deepseek", "timeout": 30, "chat": False},
        "no-adapter": {"client": "forge"},
        "broken-cli": {"client": "forge", "command": ""},
        "weird": {"client": "carrier-pigeon"},
    }


def write_script(tmp_path: Path, body: str, name: str = "forge-agent") -> Path:
    path = tmp_path / name
    path.write_text("#!/usr/bin/env python3\n" + body, encoding="utf-8")
    path.chmod(0o755)
    return path


def test_build_fake_client(registry: dict[str, dict]) -> None:
    client = build_client("fake-model", "ARCHITECT", registry)
    assert isinstance(client, FakeClient)


def test_build_forge_client_is_a_chat_thread_by_default(registry: dict[str, dict]) -> None:
    client = build_client("cli-model", "CRITIC", registry)
    assert isinstance(client, ForgeChatClient)
    assert client.session == "CRITIC"
    assert client.model == "deepseek"
    assert client.timeout == 30.0
    assert client.headless is False  # the window is the debate


def test_chat_false_builds_the_one_shot_ask_client(registry: dict[str, dict]) -> None:
    client = build_client("ask-model", "CRITIC", registry)
    assert isinstance(client, ForgeAgentClient)
    assert not isinstance(client, ForgeChatClient)


def test_forge_client_defaults_model_to_registry_key(registry: dict[str, dict]) -> None:
    client = build_client("no-adapter", "SME", registry)
    assert isinstance(client, ForgeChatClient)
    assert client.model == "no-adapter"


def test_unknown_model_raises(registry: dict[str, dict]) -> None:
    with pytest.raises(KeyError):
        build_client("nope", "SME", registry)


def test_unknown_client_kind_raises(registry: dict[str, dict]) -> None:
    with pytest.raises(UnknownClientKind):
        build_client("weird", "SME", registry)


def test_load_model_registry() -> None:
    root = Path(__file__).resolve().parent.parent
    registry = load_model_registry(root)
    assert "deepseek" in registry
    assert registry["deepseek"]["client"] == "forge"


def test_build_clients_uses_the_model_names_from_council_yaml() -> None:
    root = Path(__file__).resolve().parent.parent
    config = CouncilConfig.load(root)
    registry = {
        "fake-model": {"client": "fake"},
    }
    config.moderator.model = "fake-model"
    for acfg in config.agents.values():
        acfg.model = "fake-model"

    clients = build_clients(config, registry)
    assert set(clients) == {"moderator", *config.agents.keys()}
    assert all(isinstance(c, FakeClient) for c in clients.values())


def test_build_clients_rejects_a_model_missing_from_the_registry() -> None:
    root = Path(__file__).resolve().parent.parent
    config = CouncilConfig.load(root)
    with pytest.raises(KeyError):
        build_clients(config, {"fake-model": {"client": "fake"}})


# ── ForgeAgentClient: the forge-agent --ask contract ────────────────────────


def test_build_argv_uses_the_ask_mode(tmp_path: Path) -> None:
    script = write_script(tmp_path, "print('hi')\n")
    client = ForgeAgentClient(
        model="gemini", command=str(script), session="ARCHITECT", headless=True
    )
    argv = client.build_argv()
    assert argv[0] == str(script)
    assert "--ask" in argv
    assert argv[argv.index("--model") + 1] == "gemini"
    assert argv[argv.index("--session") + 1] == "ARCHITECT"
    assert "--headless" in argv


def test_build_argv_passes_a_reply_budget_inside_the_timeout(tmp_path: Path) -> None:
    script = write_script(tmp_path, "print('hi')\n")
    client = ForgeAgentClient(model="deepseek", command=str(script), timeout=900)
    argv = client.build_argv()
    assert argv[argv.index("--timeout") + 1] == "840"
    # never below the 30 s floor
    quick = ForgeAgentClient(model="deepseek", command=str(script), timeout=10)
    assert quick.build_argv()[quick.build_argv().index("--timeout") + 1] == "30"


def test_headless_can_be_turned_off(tmp_path: Path) -> None:
    script = write_script(tmp_path, "print('hi')\n")
    client = ForgeAgentClient(model="deepseek", command=str(script), headless=False)
    assert "--headless" not in client.build_argv()


def test_query_sends_the_prompt_on_stdin_and_reads_the_reply(tmp_path: Path) -> None:
    script = write_script(
        tmp_path,
        "import sys\nprint('REPLY:' + sys.stdin.read().strip())\n",
    )
    client = ForgeAgentClient(model="deepseek", command=str(script))
    assert asyncio.run(client.query("hello council")) == "REPLY:hello council"


def test_stderr_does_not_leak_into_the_reply(tmp_path: Path) -> None:
    script = write_script(
        tmp_path,
        "import sys\nsys.stderr.write('noisy progress\\n')\nprint('the answer')\n",
    )
    client = ForgeAgentClient(model="deepseek", command=str(script))
    assert asyncio.run(client.query("q")) == "the answer"


def test_non_zero_exit_raises_with_stderr(tmp_path: Path) -> None:
    script = write_script(
        tmp_path,
        "import sys\nsys.stderr.write('browser launch failed\\n')\nsys.exit(1)\n",
    )
    client = ForgeAgentClient(model="deepseek", command=str(script))
    with pytest.raises(RuntimeError, match="browser launch failed"):
        asyncio.run(client.query("q"))


def test_empty_reply_raises(tmp_path: Path) -> None:
    script = write_script(tmp_path, "import sys\nsys.stderr.write('nothing\\n')\n")
    client = ForgeAgentClient(model="deepseek", command=str(script))
    with pytest.raises(RuntimeError, match="empty reply"):
        asyncio.run(client.query("q"))


def test_timeout_raises(tmp_path: Path) -> None:
    script = write_script(tmp_path, "import time\ntime.sleep(30)\n")
    client = ForgeAgentClient(model="deepseek", command=str(script), timeout=0.5)
    with pytest.raises(TimeoutError):
        asyncio.run(client.query("q"))


def test_missing_command_is_reported() -> None:
    client = ForgeAgentClient(model="deepseek", command="definitely-not-a-real-cli-xyz")
    assert asyncio.run(client.is_available()) is False
    with pytest.raises(FileNotFoundError):
        client.build_argv()


def test_forge_client_with_empty_command_falls_back_to_the_default(
    registry: dict[str, dict],
) -> None:
    client = build_client("broken-cli", "SME", registry)
    assert isinstance(client, ForgeChatClient)
    assert client.command == "forge-agent"


def test_an_empty_adapter_falls_back_to_the_model_name(registry: dict[str, dict]) -> None:
    registry = {**registry, "empty-adapter": {"client": "forge", "adapter": ""}}
    client = build_client("empty-adapter", "SME", registry)
    assert isinstance(client, ForgeChatClient)
    assert client.model == "empty-adapter"


def test_build_clients_builds_forge_clients_for_a_forge_model() -> None:
    root = Path(__file__).resolve().parent.parent
    config = CouncilConfig.load(root)
    registry = {"deepseek": {"client": "forge", "adapter": "deepseek", "timeout": 30}}
    clients = build_clients(config, registry)
    assert all(isinstance(c, ForgeChatClient) for c in clients.values())
    assert clients["moderator"].model == "deepseek"

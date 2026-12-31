"""Tests for the long-lived forge-agent chat client and the threaded prompt."""

import asyncio
from pathlib import Path

import pytest

from mantrana.clients.forge_chat import ForgeChatClient

CHAT_SCRIPT = """
import json, os, sys
pid = os.getpid()
for line in sys.stdin:
    line = line.strip()
    if not line:
        continue
    msg = json.loads(line)
    reply = "PID:%d|%s" % (pid, msg.get("prompt", ""))
    print(json.dumps({"id": msg.get("id"), "reply": reply}), flush=True)
"""


def write_script(tmp_path: Path, body: str) -> Path:
    path = tmp_path / "forge-agent"
    path.write_text("#!/usr/bin/env python3\n" + body, encoding="utf-8")
    path.chmod(0o755)
    return path


def test_build_argv_is_chat_mode_and_visible(tmp_path: Path) -> None:
    script = write_script(tmp_path, CHAT_SCRIPT)
    client = ForgeChatClient(model="deepseek", command=str(script), session="ARCHITECT")
    argv = client.build_argv()
    assert argv[1] == "--chat"
    assert argv[argv.index("--model") + 1] == "deepseek"
    assert argv[argv.index("--session") + 1] == "ARCHITECT"
    assert "--headless" not in argv
    assert client.headless is False
    headless = ForgeChatClient(model="m", command=str(script), headless=True)
    assert "--headless" in headless.build_argv()


def test_one_process_serves_many_turns(tmp_path: Path) -> None:
    script = write_script(tmp_path, CHAT_SCRIPT)
    client = ForgeChatClient(model="deepseek", command=str(script))

    async def go() -> tuple[str, str]:
        first = await client.query("one")
        second = await client.query("two")
        await client.close()
        return first, second

    first, second = asyncio.run(go())
    assert first.startswith("PID:") and first.endswith("|one")
    assert second.endswith("|two")
    # the same process answered both: the thread was kept, not rebuilt
    assert first.split("|")[0] == second.split("|")[0]


def test_an_error_object_raises(tmp_path: Path) -> None:
    script = write_script(
        tmp_path,
        """
import json, sys
for line in sys.stdin:
    msg = json.loads(line)
    print(json.dumps({"id": msg.get("id"), "error": "browser launch failed"}), flush=True)
""",
    )
    client = ForgeChatClient(model="deepseek", command=str(script))

    async def go() -> None:
        try:
            await client.query("q")
        finally:
            await client.close()

    with pytest.raises(RuntimeError, match="browser launch failed"):
        asyncio.run(go())


def test_a_dead_process_raises_with_stderr(tmp_path: Path) -> None:
    script = write_script(
        tmp_path,
        """
import sys
sys.stderr.write("boom: no browser\\n")
sys.exit(1)
""",
    )
    client = ForgeChatClient(model="deepseek", command=str(script))

    async def go() -> None:
        try:
            await client.query("q")
        finally:
            await client.close()

    with pytest.raises(RuntimeError):
        asyncio.run(go())


def test_missing_command_is_reported(tmp_path: Path) -> None:
    client = ForgeChatClient(model="deepseek", command="definitely-not-a-real-cli-xyz")
    assert asyncio.run(client.is_available()) is False
    with pytest.raises(FileNotFoundError):
        client.build_argv()


# ── the threaded prompt: first turn full, later turns delta only ────────────


class ThreadedFake:
    threaded = True

    def __init__(self) -> None:
        self.prompts: list[str] = []

    async def query(self, prompt: str) -> str:
        self.prompts.append(prompt)
        return "reply"

    async def is_available(self) -> bool:
        return True

    async def close(self) -> None:
        return None


def test_thread_prompt_sends_the_delta_only() -> None:
    from mantrana.agents import ChatAgent
    from mantrana.config import AgentConfig
    from mantrana.log import Log

    client = ThreadedFake()
    agent = ChatAgent("ARCHITECT", AgentConfig(prompt="p.md", model="m"), "MANDATE", client)
    log = Log()
    log.pin("CATALOG", "THE CATALOG")
    log.pin("PROBLEM", "the problem")
    log.append("MODERATOR", "first ask")

    first = agent.build_prompt(log, "first ask")
    assert "MANDATE" in first
    assert "the problem" in first
    assert "first ask" in first
    assert "THE CATALOG" not in first

    log.append("ARCHITECT", "my first answer")
    log.append("CRITIC", "a critique")
    log.append("MODERATOR", "second ask")

    second = agent.build_prompt(log, "second ask")
    assert "MANDATE" not in second  # already in the thread
    assert "first ask" not in second  # already seen
    assert "a critique" in second
    assert "second ask" in second

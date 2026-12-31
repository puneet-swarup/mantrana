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

    async def go() -> None:
        await agent.respond(log, "first ask")
        log.append("ARCHITECT", "my first answer")
        log.append("CRITIC", "a critique")
        log.append("MODERATOR", "second ask")
        await agent.respond(log, "second ask")

    asyncio.run(go())
    first, second = client.prompts
    assert "MANDATE" in first
    assert "the problem" in first
    assert "first ask" in first
    assert "THE CATALOG" not in first

    assert "MANDATE" not in second  # already in the thread
    assert "first ask" not in second  # already seen
    assert "a critique" in second
    assert "second ask" in second
    assert "my first answer" not in second  # the role's own reply is not re-sent


def test_a_failed_turn_does_not_advance_the_cursor() -> None:
    from mantrana.agents import ChatAgent
    from mantrana.config import AgentConfig
    from mantrana.log import Log

    class FailingThenOk:
        threaded = True

        def __init__(self) -> None:
            self.prompts: list[str] = []
            self.fail = True

        async def query(self, prompt: str) -> str:
            self.prompts.append(prompt)
            if self.fail:
                self.fail = False
                raise TimeoutError("timed out")
            return "reply"

        async def close(self) -> None:
            return None

    client = FailingThenOk()
    agent = ChatAgent("ARCHITECT", AgentConfig(prompt="p.md", model="m"), "MANDATE", client)
    log = Log()
    log.pin("CATALOG", "THE CATALOG")
    log.pin("PROBLEM", "the problem")

    async def go() -> None:
        with pytest.raises(TimeoutError):
            await agent.respond(log, "first ask")
        # the failed turn delivered nothing: the retry still gets the mandate
        await agent.respond(log, "first ask again")

    asyncio.run(go())
    retry = client.prompts[-1]
    assert "MANDATE" in retry
    assert "the problem" in retry


def test_a_reply_for_another_prompt_is_rejected(tmp_path: Path) -> None:
    script = write_script(
        tmp_path,
        """
import json, sys
for line in sys.stdin:
    msg = json.loads(line)
    print(json.dumps({"id": "STALE", "reply": "someone else's answer"}), flush=True)
""",
    )
    client = ForgeChatClient(model="deepseek", command=str(script))

    async def go() -> None:
        try:
            with pytest.raises(RuntimeError, match="different prompt"):
                await client.query("q1")
            assert client._proc is None  # the child was discarded, not reused
        finally:
            await client.close()

    asyncio.run(go())


def test_a_dead_process_is_replaced_on_the_next_query(tmp_path: Path) -> None:
    script = write_script(
        tmp_path,
        """
import json, os, sys
line = sys.stdin.readline()
msg = json.loads(line)
print(json.dumps({"id": msg.get("id"), "reply": "PID:%d" % os.getpid()}), flush=True)
sys.exit(0)
""",
    )
    client = ForgeChatClient(model="deepseek", command=str(script))

    async def go() -> tuple[str, str]:
        first = await client.query("a")
        with pytest.raises(RuntimeError):
            await client.query("b")  # the child is gone
        third = await client.query("c")  # a fresh process answers
        await client.close()
        return first, third

    first, third = asyncio.run(go())
    assert first.startswith("PID:") and third.startswith("PID:")
    assert first != third


def test_two_queries_at_once_are_serialised(tmp_path: Path) -> None:
    script = write_script(tmp_path, CHAT_SCRIPT)
    client = ForgeChatClient(model="deepseek", command=str(script))

    async def go() -> list[str]:
        results = await asyncio.gather(client.query("one"), client.query("two"))
        await client.close()
        return list(results)

    one, two = asyncio.run(go())
    assert one.endswith("|one")
    assert two.endswith("|two")


def test_a_timeout_kills_the_child_and_the_next_query_starts_fresh(tmp_path: Path) -> None:
    marker = tmp_path / "started"
    script = write_script(
        tmp_path,
        f"""
import json, os, sys, time
marker = {str(marker)!r}
if not os.path.exists(marker):
    open(marker, "w").write("1")
    time.sleep(30)
for line in sys.stdin:
    msg = json.loads(line)
    print(json.dumps({{"id": msg.get("id"), "reply": "fresh:" + msg["prompt"]}}), flush=True)
""",
    )
    client = ForgeChatClient(model="deepseek", command=str(script), timeout=0.5)

    async def go() -> str:
        with pytest.raises(TimeoutError):
            await client.query("q1")
        reply = await client.query("q2")
        await client.close()
        return reply

    assert asyncio.run(go()) == "fresh:q2"


def test_a_non_object_line_raises_a_runtime_error(tmp_path: Path) -> None:
    script = write_script(
        tmp_path,
        """
import sys
for line in sys.stdin:
    print("12345", flush=True)
""",
    )
    client = ForgeChatClient(model="deepseek", command=str(script))

    async def go() -> None:
        try:
            with pytest.raises(RuntimeError, match="non-object"):
                await client.query("q")
            assert client._proc is None  # the child was discarded, not reused
        finally:
            await client.close()

    asyncio.run(go())


def test_a_closed_client_refuses_further_queries(tmp_path: Path) -> None:
    script = write_script(tmp_path, CHAT_SCRIPT)
    client = ForgeChatClient(model="deepseek", command=str(script))

    async def go() -> None:
        await client.close()
        with pytest.raises(RuntimeError, match="closed"):
            await client.query("q")

    asyncio.run(go())


def test_chat_argv_passes_the_reply_budget(tmp_path: Path) -> None:
    script = write_script(tmp_path, CHAT_SCRIPT)
    client = ForgeChatClient(model="deepseek", command=str(script), timeout=900)
    argv = client.build_argv()
    assert argv[argv.index("--timeout") + 1] == "840"
    assert "--chat" in argv


def test_a_non_json_line_raises(tmp_path: Path) -> None:
    script = write_script(
        tmp_path,
        """
import sys
for line in sys.stdin:
    print("not json at all", flush=True)
""",
    )
    client = ForgeChatClient(model="deepseek", command=str(script))

    async def go() -> None:
        try:
            await client.query("q")
        finally:
            await client.close()

    with pytest.raises(RuntimeError, match="non-JSON"):
        asyncio.run(go())


def test_concurrent_queries_do_not_overlap(tmp_path: Path) -> None:
    """The lock must keep one prompt in flight at a time, not just order replies."""
    script = write_script(tmp_path, CHAT_SCRIPT)
    client = ForgeChatClient(model="deepseek", command=str(script))

    active = 0
    overlap = False
    original = client._query

    async def slow_query(prompt: str) -> str:
        nonlocal active, overlap
        active += 1
        if active > 1:
            overlap = True
        try:
            await asyncio.sleep(0.05)
            return await original(prompt)
        finally:
            active -= 1

    client._query = slow_query  # type: ignore[method-assign]

    async def go() -> list[str]:
        results = await asyncio.gather(client.query("one"), client.query("two"))
        await client.close()
        return list(results)

    one, two = asyncio.run(go())
    assert overlap is False
    assert one.endswith("|one")
    assert two.endswith("|two")


def test_an_empty_reply_raises(tmp_path: Path) -> None:
    script = write_script(
        tmp_path,
        """
import json, sys
for line in sys.stdin:
    msg = json.loads(line)
    print(json.dumps({"id": msg.get("id"), "reply": "   "}), flush=True)
""",
    )
    client = ForgeChatClient(model="deepseek", command=str(script))

    async def go() -> None:
        try:
            await client.query("q")
        finally:
            await client.close()

    with pytest.raises(RuntimeError, match="empty reply"):
        asyncio.run(go())


def test_a_dead_child_error_quotes_its_stderr(tmp_path: Path) -> None:
    script = write_script(
        tmp_path,
        """
import sys
sys.stderr.write("boom: no browser here\\n")
sys.exit(1)
""",
    )
    client = ForgeChatClient(model="deepseek", command=str(script))

    async def go() -> None:
        try:
            await client.query("q")
        finally:
            await client.close()

    with pytest.raises(RuntimeError, match="boom: no browser here"):
        asyncio.run(go())


def test_a_threaded_agent_with_no_new_entries_sends_only_the_ask() -> None:
    from mantrana.agents import ChatAgent
    from mantrana.config import AgentConfig
    from mantrana.log import Log

    client = ThreadedFake()
    agent = ChatAgent("ARCHITECT", AgentConfig(prompt="p.md", model="m"), "MANDATE", client)
    log = Log()
    log.pin("PROBLEM", "the problem")

    async def go() -> None:
        await agent.respond(log, "first ask")
        await agent.respond(log, "second ask")  # nothing new in the log

    asyncio.run(go())
    second = client.prompts[1]
    assert "MANDATE" not in second
    assert "the problem" not in second
    assert "Since your last turn" not in second
    assert "second ask" in second


def test_a_reply_larger_than_the_default_stream_limit_is_returned(tmp_path: Path) -> None:
    script = write_script(
        tmp_path,
        """
import json, sys
big = "x" * 200000
for line in sys.stdin:
    msg = json.loads(line)
    print(json.dumps({"id": msg.get("id"), "reply": big}), flush=True)
""",
    )
    client = ForgeChatClient(model="deepseek", command=str(script))

    async def go() -> str:
        try:
            return await client.query("q")
        finally:
            await client.close()

    reply = asyncio.run(go())
    assert len(reply) == 200000


def test_a_bad_reply_discards_the_child_so_the_next_query_starts_clean(tmp_path: Path) -> None:
    marker = tmp_path / "started"
    script = write_script(
        tmp_path,
        f"""
import json, os, sys
marker = {str(marker)!r}
first = not os.path.exists(marker)
if first:
    open(marker, "w").write("1")
for line in sys.stdin:
    msg = json.loads(line)
    if first:
        print("12345", flush=True)   # a JSON number, not an object: poisons the stream once
    else:
        print(json.dumps({{"id": msg.get("id"), "reply": "clean:" + msg["prompt"]}}), flush=True)
""",
    )
    client = ForgeChatClient(model="deepseek", command=str(script))

    async def go() -> str:
        with pytest.raises(RuntimeError):
            await client.query("q1")
        reply = await client.query("q2")  # a fresh child answers
        await client.close()
        return reply

    assert asyncio.run(go()) == "clean:q2"


def test_a_broken_pipe_discards_the_child_so_the_next_query_recovers(tmp_path: Path) -> None:
    """A child that closes stdin but stays alive: the write fails, and the
    client must reap it rather than reuse the dead pipe for every later query."""
    marker = tmp_path / "started"
    ready = tmp_path / "ready"
    script = write_script(
        tmp_path,
        f"""
import json, os, sys, time
marker = {str(marker)!r}
ready = {str(ready)!r}
if not os.path.exists(marker):
    open(marker, "w").write("1")
    os.close(0)                      # the reader end goes away: writes get EPIPE
    open(ready, "w").write("1")      # tell the test the pipe is closed
    time.sleep(30)                   # stay alive so the EOF path is not the one taken
for line in sys.stdin:
    msg = json.loads(line)
    print(json.dumps({{"id": msg.get("id"), "reply": "fresh:" + msg["prompt"]}}), flush=True)
""",
    )
    client = ForgeChatClient(model="deepseek", command=str(script))

    async def go() -> str:
        await client.start()
        for _ in range(100):  # wait until the child has closed its stdin
            if ready.exists():
                break
            await asyncio.sleep(0.05)
        with pytest.raises(RuntimeError, match="is gone"):
            await client.query("q1")
        reply = await client.query("q2")  # a fresh child answers
        await client.close()
        return reply

    assert asyncio.run(go()) == "fresh:q2"


def test_the_error_quotes_stderr_that_arrives_after_the_child_exits(tmp_path: Path) -> None:
    """The child exits at once; a grandchild holds the stderr pipe open and
    writes a beat later. The message must wait for it (up to 0.5 s), not cancel
    the drain the moment the process is reaped."""
    script = tmp_path / "forge-agent"
    script.write_text(
        "#!/bin/bash\n"
        # the grandchild drops stdout (so the parent sees EOF at once) but keeps
        # stderr open and writes to it a beat later
        "( exec 1>&-; sleep 0.2; echo 'late boom: no browser' >&2 ) &\n"
        "exit 1\n",
        encoding="utf-8",
    )
    script.chmod(0o755)
    client = ForgeChatClient(model="deepseek", command=str(script))

    async def go() -> None:
        try:
            await client.query("q")
        finally:
            await client.close()

    with pytest.raises(RuntimeError, match="late boom: no browser"):
        asyncio.run(go())


def test_a_line_over_the_stream_limit_is_an_error_and_discards_the_child(tmp_path: Path) -> None:
    script = write_script(
        tmp_path,
        """
import json, sys
big = "x" * (9 * 1024 * 1024)
for line in sys.stdin:
    msg = json.loads(line)
    print(json.dumps({"id": msg.get("id"), "reply": big}), flush=True)
""",
    )
    client = ForgeChatClient(model="deepseek", command=str(script))

    async def go() -> None:
        try:
            with pytest.raises(RuntimeError, match="limit"):
                await client.query("q")
            assert client._proc is None  # discarded, so the next query starts clean
        finally:
            await client.close()

    asyncio.run(go())


def test_a_timeout_kills_the_child_and_its_grandchildren(tmp_path: Path) -> None:
    """forge-agent launches a browser as a descendant: the kill must take the tree."""
    pidfile = tmp_path / "grandchild.pid"
    script = write_script(
        tmp_path,
        f"""
import subprocess, time
# stdout/stderr to DEVNULL: the pipes close when the child dies, so a wait on
# the child does not hang on the grandchild
grand = subprocess.Popen(["sleep", "60"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
open({str(pidfile)!r}, "w").write(str(grand.pid))
time.sleep(60)
""",
    )
    client = ForgeChatClient(model="deepseek", command=str(script), timeout=0.5)

    async def go() -> None:
        try:
            with pytest.raises(TimeoutError):
                await client.query("q")
            pid = int(pidfile.read_text())
            alive = True
            for _ in range(50):  # checked while the child is still fresh
                try:
                    state = Path(f"/proc/{pid}/stat").read_text().split()[2]
                except FileNotFoundError:
                    alive = False
                    break
                if state == "Z":  # killed; its new parent (PID 1) reaps it
                    alive = False
                    break
                await asyncio.sleep(0.05)
            assert not alive, "the grandchild survived the timeout kill"
        finally:
            await client.close()

    asyncio.run(go())


def test_stderr_secrets_are_redacted_in_the_error(tmp_path: Path) -> None:
    script = write_script(
        tmp_path,
        'import sys\nsys.stderr.write("Authorization: Bearer sk-live-SECRET\n")\nsys.exit(1)\n',
    )
    client = ForgeChatClient(model="deepseek", command=str(script))

    async def go() -> str:
        try:
            await client.query("q")
        except RuntimeError as exc:
            return str(exc)
        finally:
            await client.close()
        return ""

    message = asyncio.run(go())
    assert "sk-live-SECRET" not in message
    assert "[redacted]" in message

"""Long-lived forge-agent chat client.

One `forge-agent --chat` process per role for the whole council session: one
browser, one conversation, many turns. The orchestrator sends only what is new
since that role's last turn, because the thread itself remembers the rest.

Wire contract (forge-agent docs/CHAT_MODE.md): the prompt is one JSON object
per line on stdin (`{"id", "prompt"}`); the reply is one JSON object per line
on stdout (`{"id", "reply"}` or `{"id", "error"}`).
"""

import asyncio
import json
import shutil
import uuid
from collections import deque
from pathlib import Path

from .proc import kill_tree, redact

# One JSON reply is one line: allow up to 8 MiB before readline() gives up.
STREAM_LIMIT = 8 * 1024 * 1024


class ForgeChatClient:
    """A role's chat thread, kept open across turns."""

    threaded = True

    def __init__(
        self,
        model: str,
        command: str = "forge-agent",
        session: str = "role",
        working_dir: Path | None = None,
        timeout: float = 900.0,
        headless: bool = False,
    ) -> None:
        self.model = model
        self.command = command
        self.session = session
        self.working_dir = working_dir
        self.timeout = timeout
        self.headless = headless
        self._proc: asyncio.subprocess.Process | None = None
        self._stderr: deque[str] = deque(maxlen=20)
        self._stderr_task: asyncio.Task[None] | None = None
        # One query in flight at a time: the wire is one reply per prompt.
        self._lock = asyncio.Lock()
        self._closed = False

    def _resolve_command(self) -> str:
        resolved = shutil.which(self.command)
        if resolved is None:
            raise FileNotFoundError(
                f"CLI command not found on PATH: {self.command!r}. "
                "Install forge-agent or change the command in config/models.yaml."
            )
        return resolved

    def build_argv(self) -> list[str]:
        argv = [
            self._resolve_command(),
            "--chat",
            "--model",
            self.model,
            "--session",
            self.session,
            "--timeout",
            str(max(30, int(self.timeout) - 60)),
        ]
        if self.headless:
            argv.append("--headless")
        return argv

    def _stderr_tail(self) -> str:
        tail = " | ".join(list(self._stderr)[-3:])
        return redact(tail) if tail else "no stderr output"

    async def _drain_stderr(self, stream: asyncio.StreamReader) -> None:
        while True:
            line = await stream.readline()
            if not line:
                return
            self._stderr.append(line.decode("utf-8", errors="replace").strip())

    async def start(self) -> None:
        if self._proc is not None:
            return
        self._stderr.clear()
        self._proc = await asyncio.create_subprocess_exec(
            *self.build_argv(),
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            cwd=str(self.working_dir) if self.working_dir else None,
            # A long reply is one line: the default 64 KiB stream limit would
            # make readline() raise instead of returning it.
            limit=STREAM_LIMIT,
            # Own process group: kill_tree() can then take the browser with it.
            start_new_session=True,
        )
        if self._proc.stderr is not None:
            self._stderr_task = asyncio.create_task(self._drain_stderr(self._proc.stderr))

    async def query(self, prompt: str) -> str:
        async with self._lock:
            return await self._query(prompt)

    async def _discard_child(self) -> None:
        """Kill and reap the child, so the next query starts a fresh process."""
        proc = self._proc
        self._proc = None
        if proc is None:
            return
        try:
            kill_tree(proc)
            await proc.wait()
        except ProcessLookupError:
            pass
        if self._stderr_task is not None:
            # Let the drain task finish reading the child's last words, so the
            # error message can quote them.
            try:
                await asyncio.wait_for(asyncio.shield(self._stderr_task), timeout=0.5)
            except (asyncio.TimeoutError, asyncio.CancelledError):
                self._stderr_task.cancel()
            self._stderr_task = None

    async def _query(self, prompt: str) -> str:
        if self._closed:
            raise RuntimeError("forge-agent --chat client is closed")
        if self._proc is None:
            await self.start()
        proc = self._proc
        if proc is None or proc.stdin is None or proc.stdout is None:
            raise RuntimeError("forge-agent --chat is not running")

        msg_id = uuid.uuid4().hex[:12]
        msg = json.dumps({"id": msg_id, "prompt": prompt}) + "\n"
        try:
            proc.stdin.write(msg.encode("utf-8"))
            await proc.stdin.drain()
        except (BrokenPipeError, ConnectionResetError) as err:
            # the child died between queries: reap it so the next query restarts
            await self._discard_child()
            raise RuntimeError(
                f"forge-agent --chat is gone (session={self.session!r}): {self._stderr_tail()}"
            ) from err

        try:
            line = await asyncio.wait_for(proc.stdout.readline(), timeout=self.timeout)
        except ValueError as err:
            # the line is longer than the stream limit (or unreadable)
            await self._discard_child()
            raise RuntimeError(
                f"forge-agent --chat sent a line over the {STREAM_LIMIT} byte limit "
                f"(session={self.session!r})"
            ) from err
        except asyncio.TimeoutError as err:
            # The late reply would sit in the pipe and be read as the answer to
            # the next prompt: kill the child so the next query starts clean.
            await self._discard_child()
            raise TimeoutError(
                f"forge-agent --chat did not answer in {self.timeout}s (session={self.session!r})"
            ) from err

        if not line:
            # the child died: reap it so the next query starts a fresh process
            await self._discard_child()
            raise RuntimeError(
                f"forge-agent --chat exited (session={self.session!r}): {self._stderr_tail()}"
            )

        try:
            data = json.loads(line.decode("utf-8", errors="replace"))
        except json.JSONDecodeError as err:
            # garbage on stdout: the stream can no longer be trusted
            await self._discard_child()
            raise RuntimeError(f"forge-agent --chat sent a non-JSON line: {line!r}") from err

        if not isinstance(data, dict):
            # the stream is out of step now: start clean next time
            await self._discard_child()
            raise RuntimeError(f"forge-agent --chat sent a non-object line: {line!r}")

        if data.get("id") != msg_id:
            await self._discard_child()
            raise RuntimeError(
                "forge-agent --chat answered a different prompt "
                f"(sent {msg_id}, got {data.get('id')})"
            )

        if data.get("error"):
            raise RuntimeError(f"forge-agent --chat error: {data['error']}")

        reply = str(data.get("reply") or "").strip()
        if not reply:
            raise RuntimeError(
                f"forge-agent --chat returned an empty reply (session={self.session!r})"
            )
        return reply

    async def is_available(self) -> bool:
        try:
            self._resolve_command()
            return True
        except FileNotFoundError:
            return False

    async def close(self) -> None:
        self._closed = True
        proc = self._proc
        self._proc = None
        if proc is None:
            return
        try:
            if proc.stdin is not None:
                proc.stdin.close()
        except Exception:  # noqa: BLE001 - closing must never fail
            pass
        try:
            await asyncio.wait_for(proc.wait(), timeout=15)
        except asyncio.TimeoutError:
            kill_tree(proc)
            await proc.wait()
        if self._stderr_task is not None:
            self._stderr_task.cancel()
            self._stderr_task = None

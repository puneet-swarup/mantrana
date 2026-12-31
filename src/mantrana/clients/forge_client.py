"""Forge-agent model client.

Drives forge-agent's one-shot chat mode (`forge-agent --ask`) as the model
behind a council role: the prompt goes in on stdin, the reply comes back on
stdout. The contract is forge-agent's docs/ASK_MODE.md — stdout is the reply
and nothing else, diagnostics go to stderr, the exit code says whether it
worked.

This is the browser path: no API key, a web chat UI in a browser tab driven by
forge-agent. The browser itself is forge-agent's job; this client only runs
the command.
"""

import asyncio
import shutil
from pathlib import Path

from .proc import kill_tree, redact


class ForgeAgentClient:
    """One prompt in, one reply out, through forge-agent's `--ask` mode."""

    def __init__(
        self,
        model: str,
        command: str = "forge-agent",
        session: str = "role",
        working_dir: Path | None = None,
        timeout: float = 900.0,
        headless: bool = False,
    ) -> None:
        self.command = command
        self.model = model
        self.session = session
        self.working_dir = working_dir
        self.timeout = timeout
        self.headless = headless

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
            "--ask",
            "--model",
            self.model,
            "--session",
            self.session,
        ]
        # forge-agent's own per-reply budget, a minute inside our subprocess
        # timeout: a slow reply ends with forge-agent's error message instead of
        # us killing the process. Without this flag forge-agent uses its own
        # 600 s default and aborts first.
        reply_budget = max(30, int(self.timeout) - 60)
        argv += ["--timeout", str(reply_budget)]
        if self.headless:
            argv.append("--headless")
        return argv

    async def query(self, prompt: str) -> str:
        argv = self.build_argv()
        proc = await asyncio.create_subprocess_exec(
            *argv,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            cwd=str(self.working_dir) if self.working_dir else None,
            start_new_session=True,  # kill_tree() can then take the browser too
        )

        try:
            stdout_b, stderr_b = await asyncio.wait_for(
                proc.communicate(prompt.encode("utf-8")), timeout=self.timeout
            )
        except asyncio.TimeoutError as err:
            kill_tree(proc)
            await proc.wait()
            raise TimeoutError(
                f"forge-agent timed out after {self.timeout}s (session={self.session!r})"
            ) from err

        stdout = stdout_b.decode("utf-8", errors="replace").strip()
        stderr = stderr_b.decode("utf-8", errors="replace").strip()

        if proc.returncode != 0:
            raise RuntimeError(
                f"forge-agent exited {proc.returncode} (session={self.session!r}): "
                f"{redact(stderr or stdout)}"
            )

        if not stdout:
            raise RuntimeError(
                f"forge-agent returned an empty reply (session={self.session!r}): {redact(stderr)}"
            )

        return stdout

    async def is_available(self) -> bool:
        try:
            self._resolve_command()
            return True
        except FileNotFoundError:
            return False

    async def close(self) -> None:
        return None

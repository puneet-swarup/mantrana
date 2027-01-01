"""ChatAgent and ToolAgent. Config-driven, model-agnostic."""

from dataclasses import dataclass

from .clients.base import ModelClient
from .config import AgentConfig
from .contract import contract_instruction
from .log import Log


@dataclass
class AgentResponse:
    role: str
    text: str


class ChatAgent:
    def __init__(
        self,
        role: str,
        config: AgentConfig,
        prompt: str,
        client: ModelClient,
    ):
        self.role = role
        self.config = config
        self.prompt = prompt
        self.client = client
        # A threaded client (a long-lived chat) keeps its own history: these
        # track how much of the log this thread has already been shown.
        self.seen = 0
        self.turns = 0

    def build_prompt(self, log: Log, ask: str) -> str:
        if getattr(self.client, "threaded", False):
            return self.thread_prompt(log, ask)[0]
        # The role catalog is moderator-only material: an agent gets the problem
        # and the debate, not the list of every role the council could invite.
        return (
            f"{self.prompt}\n\n"
            f"## Conversation log\n{log.render_trimmed(exclude=('CATALOG',))}\n\n"
            f"## Your turn\n{ask}\n\n"
            f"{self._contract()}"
            f"Respond in under {self.config.max_words} words. "
            f"Start with your role name, then a colon."
        )

    def _contract(self) -> str:
        """The section format block, when the role answers in named sections."""
        if not self.config.contract:
            return ""
        return contract_instruction(self.config.contract) + "\n\n"

    def thread_prompt(self, log: Log, ask: str) -> tuple[str, int]:
        """A chat thread remembers its own turns: send only what is new.

        First turn: the mandate, the problem and the debate so far.
        Later turns: the entries added since this role last spoke, plus the ask.
        Returns the prompt and the cursor to commit once the reply has arrived —
        a failed turn must not swallow what it never delivered.
        """
        entries = [e for e in log.entries[self.seen :] if e.who not in ("CATALOG", self.role)]
        first = self.turns == 0

        parts: list[str] = []
        if first:
            parts.append(self.prompt)
        if entries:
            heading = "## Conversation so far" if first else "## Since your last turn"
            body = "\n".join(f"[{e.who}]: {e.text}" for e in entries)
            parts.append(f"{heading}\n{body}")
        parts.append(f"## Your turn\n{ask}")
        if self.config.contract:
            parts.append(contract_instruction(self.config.contract))
        parts.append(
            f"Respond in under {self.config.max_words} words. "
            "Start with your role name, then a colon."
        )
        return "\n\n".join(parts), len(log.entries)

    async def respond(self, log: Log, ask: str) -> AgentResponse:
        if getattr(self.client, "threaded", False):
            prompt, next_seen = self.thread_prompt(log, ask)
            text = await self.client.query(prompt)
            # committed only after the query succeeded
            self.seen = next_seen
            self.turns += 1
            return AgentResponse(role=self.role, text=text)
        prompt = self.build_prompt(log, ask)
        text = await self.client.query(prompt)
        return AgentResponse(role=self.role, text=text)


class ToolAgent(ChatAgent):
    """Coder agent. Phase 0: text only. Phase 2: dispatches tool calls."""

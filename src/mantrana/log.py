"""Shared conversation log with pinning and trimming."""

from collections.abc import Callable, Iterable
from dataclasses import dataclass, field


@dataclass
class LogEntry:
    who: str
    text: str
    pinned: bool = False


@dataclass
class Log:
    trim_after: int = 15
    entries: list[LogEntry] = field(default_factory=list)
    # Called for every appended entry — the session writer hangs off this, so
    # nothing can enter the debate without also reaching the transcript on disk.
    on_append: Callable[[str, str], None] | None = None

    def append(self, who: str, text: str) -> None:
        self.entries.append(LogEntry(who=who, text=text, pinned=False))
        if self.on_append is not None:
            self.on_append(who, text)

    def pin(self, who: str, text: str) -> None:
        self.entries.append(LogEntry(who=who, text=text, pinned=True))

    def turn_count(self) -> int:
        return sum(1 for e in self.entries if not e.pinned)

    def render(self) -> str:
        return "\n".join(f"[{e.who}]: {e.text}" for e in self.entries)

    def render_trimmed(self, exclude: Iterable[str] = ()) -> str:
        """Render the pinned entries plus the most recent unpinned ones.

        `exclude` drops pinned entries by who (e.g. the role catalog, which is
        moderator-only material).
        """
        skip = set(exclude)
        pinned_idx = [i for i, e in enumerate(self.entries) if e.pinned and e.who not in skip]
        unpinned_idx = [i for i, e in enumerate(self.entries) if not e.pinned]
        if len(unpinned_idx) > self.trim_after:
            unpinned_idx = unpinned_idx[-self.trim_after :]
        keep = sorted(pinned_idx + unpinned_idx)
        return "\n".join(f"[{self.entries[i].who}]: {self.entries[i].text}" for i in keep)

    def last(self, n: int = 1) -> list[LogEntry]:
        return self.entries[-n:]

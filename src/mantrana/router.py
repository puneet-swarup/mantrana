"""Moderator protocol parsing and invariant enforcement."""

import re
from collections.abc import Iterable

from .config import CouncilConfig

TARGET_RE = re.compile(r"(?<![\w.])@([A-Za-z][A-Za-z0-9_\-]*)")
START_RE = re.compile(r"<start>(.*?)</start>", re.S)
FINAL_RE = re.compile(r"<final>(.*?)</final>", re.S)


class MissingFinalError(ValueError):
    """The moderator did not produce a <final> block when one was required."""


def _keyword_re(keyword: str) -> re.Pattern[str]:
    """A whole-word, case-insensitive match: `phi` must not match `philosophy`."""
    return re.compile(rf"\b{re.escape(keyword)}\b", re.I)


class Router:
    def __init__(self, config: CouncilConfig):
        self.config = config

    def parse_targets(self, reply: str) -> list[str]:
        """Extract @NAME tags in order, dedup, preserve first occurrence.

        A parametric target keeps its qualifier: `@SME-payments` -> `SME-PAYMENTS`.
        """
        seen: list[str] = []
        for m in TARGET_RE.finditer(reply):
            name = m.group(1).rstrip("-").upper()
            if name and name not in seen:
                seen.append(name)
        return seen

    def parse_start(self, reply: str) -> list[str]:
        block = START_RE.search(reply)
        if not block:
            return []
        return self.parse_targets(block.group(1))

    def is_final(self, reply: str) -> bool:
        return FINAL_RE.search(reply) is not None

    def extract_final(self, reply: str, *, strict: bool = False) -> str:
        m = FINAL_RE.search(reply)
        if m:
            return m.group(1).strip()
        if strict:
            raise MissingFinalError(
                "The moderator returned no <final> block: " + " ".join(reply.split())[:200]
            )
        return reply.strip()

    def resolve(self, name: str, roles: Iterable[str]) -> tuple[str, str | None]:
        """Map a parsed target to a configured role plus an optional qualifier.

        `SME-PAYMENTS` resolves to role `SME` with qualifier `payments` when SME
        is configured. A name that matches nothing is returned unchanged.
        """
        available = set(roles)
        if name in available:
            return name, None
        base, _, qualifier = name.partition("-")
        if base in available and qualifier:
            return base, qualifier.lower()
        return name, None

    def enforce_invariants(self, picks: list[str], problem: str) -> list[str]:
        """Add the roles the invariants require, keeping the moderator's order."""
        forced = list(self.config.moderator.invariants.always_include)
        for rule in self.config.moderator.invariants.per_domain:
            if any(_keyword_re(keyword).search(problem) for keyword in rule.match):
                forced.extend(rule.must_include)
        return list(dict.fromkeys([*picks, *forced]))

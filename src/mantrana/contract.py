"""The optional structured response contract, and the ledger built from it.

A role can be asked to answer in named sections — POSITION, CRITIQUE,
IMPROVEMENT, RISKS, BOUNDARY_CHECK, RECOMMENDATION, CONFIDENCE. The sections
are what the workspace's artifact templates are rendered from: a proposal that
lists the council's recommendations, risks and open critiques.

The contract is opt-in per role (`contract: [...]` in council.yaml). A role
without it answers free-form, as before.
"""

import re
from dataclasses import dataclass, field

SECTION_ALIASES: dict[str, str] = {
    "POSITION": "POSITION",
    "POSITIONS": "POSITION",
    "CRITIQUE": "CRITIQUE",
    "CRITIQUES": "CRITIQUE",
    "IMPROVEMENT": "IMPROVEMENT",
    "IMPROVEMENTS": "IMPROVEMENT",
    "PROPOSED IMPROVEMENT": "IMPROVEMENT",
    "PROPOSED IMPROVEMENTS": "IMPROVEMENT",
    "RISK": "RISKS",
    "RISKS": "RISKS",
    "BOUNDARY CHECK": "BOUNDARY_CHECK",
    "BOUNDARY CHECKS": "BOUNDARY_CHECK",
    "BOUNDARY-CHECK": "BOUNDARY_CHECK",
    "RECOMMENDATION": "RECOMMENDATION",
    "RECOMMENDATIONS": "RECOMMENDATION",
    "FINAL RECOMMENDATION": "RECOMMENDATION",
    "CONFIDENCE": "CONFIDENCE",
}

CANONICAL: tuple[str, ...] = (
    "POSITION",
    "CRITIQUE",
    "IMPROVEMENT",
    "RISKS",
    "BOUNDARY_CHECK",
    "RECOMMENDATION",
    "CONFIDENCE",
)

_NOISE = re.compile(r"^[\s*#>-]+|[\s*:]+$")
_ROLE_PREFIX = re.compile(r"^[A-Za-z][A-Za-z0-9_-]*\s*:\s*")
_INLINE = re.compile(r"^([A-Za-z][A-Za-z _-]*?)\s*:\s*(.*)$")
# "SUMMARY: ..." — an ALL-CAPS name and a colon, i.e. a section header this
# table does not know. It still opens a section, so its text never lands in
# the section before it.
_UNKNOWN = re.compile(r"^([A-Z][A-Z0-9 _-]{1,40})\s*:\s*(.*)$")


def _norm(text: str) -> str:
    return " ".join(_NOISE.sub("", text).replace("_", " ").upper().split())


def canonical_section(name: str) -> str | None:
    """The canonical section name for a contract entry, or None if unknown."""
    return SECTION_ALIASES.get(_norm(name))


def _split_header(line: str) -> tuple[str, str] | None:
    """(SECTION, rest) when the line opens a section, else None.

    Accepts ``POSITION``, ``**POSITION**``, ``**POSITION**: a``, ``__RISKS__: b``,
    ``ARCHITECT: POSITION`` and the inline form ``RISKS: replay cost``. A name
    the table does not know still opens a section (under its own name) so its
    lines are not appended to the section above it.
    """
    stripped = line.strip().replace("*", "").strip("_ ")
    bodies = (stripped, _ROLE_PREFIX.sub("", stripped, count=1).strip())
    # a known section name first: "RISKS: ..." must not be read as a role prefix
    for body in bodies:
        name = SECTION_ALIASES.get(_norm(body))
        if name is not None:
            return name, ""
        inline = _INLINE.match(body)
        if inline is not None:
            name = SECTION_ALIASES.get(_norm(inline.group(1)))
            if name is not None:
                return name, inline.group(2).strip()
    # then a header the table does not know (a known name after the role prefix
    # was already matched above)
    unknown = _UNKNOWN.match(bodies[0])
    if unknown is not None:
        return " ".join(unknown.group(1).replace("_", " ").split()), unknown.group(2).strip()
    return None


def parse_sections(text: str) -> dict[str, list[str]]:
    """Split a role's reply into {SECTION: [line, ...]}.

    Known sections come back under their canonical name; a header the table
    does not know comes back under its own name (and the ledger ignores it), so
    it can never be mistaken for part of the section above. A reply with no
    section headers yields an empty dict; the raw text is still in the log.
    """
    sections: dict[str, list[str]] = {}
    current: str | None = None
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        split = _split_header(line)
        if split is not None:
            current, rest = split
            sections.setdefault(current, [])
            if rest:
                sections[current].append(rest)
            continue
        if current is not None:
            cleaned = line.strip(" -\t")
            if cleaned:
                sections[current].append(cleaned)
    return sections


def contract_instruction(sections: list[str]) -> str:
    """The prompt block that asks a role for the named sections."""
    names = ", ".join(sections)
    return (
        f"## Response format\nAnswer in exactly these sections, each on its own line "
        f"starting with the section name in capitals: {names}. One or two short lines "
        f"per section; leave a section out only if you have nothing to say."
    )


@dataclass
class Ledger:
    """What the council said, section by section, across every role turn."""

    positions: list[str] = field(default_factory=list)
    critiques: list[str] = field(default_factory=list)
    improvements: list[str] = field(default_factory=list)
    risks: list[str] = field(default_factory=list)
    boundary_checks: list[str] = field(default_factory=list)
    recommendations: list[str] = field(default_factory=list)
    confidence: list[str] = field(default_factory=list)
    participants: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, object]:
        return {
            "participants": self.participants,
            "positions": self.positions,
            "critiques": self.critiques,
            "improvements": self.improvements,
            "risks": self.risks,
            "boundary_checks": self.boundary_checks,
            "recommendations": self.recommendations,
            "confidence": self.confidence,
        }

    @classmethod
    def from_log(cls, entries: list[tuple[str, str]]) -> "Ledger":
        """Build the ledger from (who, text) pairs — the log's entries."""
        ledger = cls()
        buckets = {
            "POSITION": ledger.positions,
            "CRITIQUE": ledger.critiques,
            "IMPROVEMENT": ledger.improvements,
            "RISKS": ledger.risks,
            "BOUNDARY_CHECK": ledger.boundary_checks,
            "RECOMMENDATION": ledger.recommendations,
            "CONFIDENCE": ledger.confidence,
        }
        for who, text in entries:
            if who in ("MODERATOR", "SYSTEM", "HUMAN", "CATALOG", "PROBLEM"):
                continue
            sections = parse_sections(text)
            known = {name: lines for name, lines in sections.items() if name in buckets}
            if not known:
                continue
            if who not in ledger.participants:
                ledger.participants.append(who)
            for name, lines in known.items():
                for line in lines:
                    buckets[name].append(f"{who}: {line}")
        return ledger

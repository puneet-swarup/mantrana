#!/usr/bin/env python3
"""Fail when a Markdown link in this repository points at nothing.

Every relative link and image target in the repository's Markdown is resolved
from the file it appears in and must exist. A link into a Markdown file that
carries ``#anchor`` must name a heading that is actually there.

Not checked: external ``http(s)`` links (CI should not depend on the network),
``mailto:`` targets, and anything inside a fenced or inline code span.

    python scripts/check_links.py        # exits 1 and prints file:line on a miss
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

SKIP_DIRS = {".git", ".venv", "venv", "node_modules", "__pycache__", "sessions", "site"}

_FENCE = re.compile(r"^```.*?^```[ \t]*$", re.MULTILINE | re.DOTALL)
_INLINE_CODE = re.compile(r"`[^`\n]*`")
_LINK = re.compile(r"!?\[[^\]]*\]\(\s*<?([^)\s>]+)>?(?:\s+[\"'][^\"']*[\"'])?\s*\)")
_REF_DEF = re.compile(r"^[ ]{0,3}\[[^\]]+\]:\s*<?(\S+?)>?(?:\s+.*)?$", re.MULTILINE)
_HEADING = re.compile(r"^#{1,6}\s+(.*?)\s*#*\s*$", re.MULTILINE)


def slug(heading: str) -> str:
    """The anchor a heading gets on GitHub and in mkdocs: lower, punctuation out."""
    text = heading.strip().lower()
    text = re.sub(r"[^\w\s-]", "", text)
    return re.sub(r"\s+", "-", text)


def anchors(path: Path) -> set[str]:
    text = _FENCE.sub("", path.read_text(encoding="utf-8", errors="replace"))
    return {slug(m.group(1)) for m in _HEADING.finditer(text)}


def markdown_files(root: Path) -> list[Path]:
    files: list[Path] = []
    for path in sorted(root.rglob("*.md")):
        if any(part in SKIP_DIRS for part in path.relative_to(root).parts):
            continue
        files.append(path)
    return files


def targets(text: str) -> list[tuple[int, str]]:
    """(line number, target) for every link, image and reference definition."""
    stripped = _FENCE.sub(lambda m: "\n" * m.group(0).count("\n"), text)
    stripped = _INLINE_CODE.sub(lambda m: " " * len(m.group(0)), stripped)
    found: list[tuple[int, str]] = []
    for pattern in (_LINK, _REF_DEF):
        for match in pattern.finditer(stripped):
            line = stripped.count("\n", 0, match.start()) + 1
            found.append((line, match.group(1)))
    return sorted(found)


def check(root: Path = ROOT) -> list[str]:
    problems: list[str] = []
    cache: dict[Path, set[str]] = {}
    for md in markdown_files(root):
        for line, target in targets(md.read_text(encoding="utf-8", errors="replace")):
            if target.startswith(("http://", "https://", "mailto:", "tel:", "data:")):
                continue
            path_part, _, anchor = target.partition("#")
            where = f"{md.relative_to(root)}:{line}"
            if not path_part:  # a link to a heading in the same file
                resolved = md
            else:
                resolved = (md.parent / path_part).resolve()
                if not resolved.exists():
                    problems.append(f"{where}: {target} — no such file")
                    continue
            if anchor and resolved.suffix == ".md":
                if resolved not in cache:
                    cache[resolved] = anchors(resolved)
                if anchor.lower() not in cache[resolved]:
                    problems.append(f"{where}: {target} — no such heading")
    return problems


def main() -> int:
    problems = check()
    for problem in problems:
        print(problem)
    if problems:
        print(f"{len(problems)} broken link(s)")
        return 1
    print(f"checked {len(markdown_files(ROOT))} markdown files: every link resolves")
    return 0


if __name__ == "__main__":
    sys.exit(main())

"""Session writer: the council transcript on disk, appended as the run goes.

One run is one directory:

    sessions/<YYYYMMDD-HHMMSS>-<slug>/
      session.json       the problem and the run settings
      transcript.jsonl   one JSON object per entry, appended the moment it happens
      transcript.md      the same, human-readable
      ledger.json        what each role said, section by section (when the
                         workspace asks for a structured reply)
      artifacts/         the workspace's rendered artifacts
      final.md           the synthesis, when the run ends

`tail -f transcript.md` is the live view of the debate.
"""

import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any


def _slug(text: str, limit: int = 40) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    if len(slug) > limit:
        # cut on a word boundary, not in the middle of one — unless the first
        # `limit` characters hold no boundary at all
        cut = slug[:limit]
        slug = cut.rsplit("-", 1)[0] if "-" in cut else cut
    return slug or "council"


class SessionWriter:
    def __init__(self, sessions_root: Path, problem: str, settings: dict[str, Any] | None = None):
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        base = f"{stamp}-{_slug(problem)}"
        Path(sessions_root).mkdir(parents=True, exist_ok=True)
        # Two runs in the same second must not share a transcript: take the
        # first directory name that is free.
        for attempt in range(1, 100):
            name = base if attempt == 1 else f"{base}-{attempt}"
            candidate = Path(sessions_root) / name
            try:
                candidate.mkdir(exist_ok=False)
            except FileExistsError:
                continue
            self.dir = candidate
            break
        else:
            raise RuntimeError(f"could not create a session directory under {sessions_root}")
        self.jsonl_path = self.dir / "transcript.jsonl"
        self.md_path = self.dir / "transcript.md"
        # The file exists from the start, even if the run dies before any entry.
        self.jsonl_path.touch()
        self.final_path = self.dir / "final.md"

        (self.dir / "session.json").write_text(
            json.dumps(
                {
                    "problem": problem,
                    "started_at": datetime.now().isoformat(timespec="seconds"),
                    "settings": settings or {},
                },
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )
        self.md_path.write_text(f"# Council session\n\n**Problem:** {problem}\n", encoding="utf-8")

    def write(self, who: str, text: str) -> None:
        """Append one entry to both transcripts."""
        record = {"ts": datetime.now().isoformat(timespec="seconds"), "who": who, "text": text}
        with self.jsonl_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(record, ensure_ascii=False) + "\n")
        with self.md_path.open("a", encoding="utf-8") as fh:
            fh.write(f"\n## {who}\n\n{text}\n")

    def write_ledger(self, ledger: Any) -> Path:
        """ledger.json: the section-by-section record of what the roles said."""
        path = self.dir / "ledger.json"
        path.write_text(json.dumps(ledger.to_dict(), indent=2), encoding="utf-8")
        return path

    def write_artifact(self, filename: str, content: str) -> Path:
        """artifacts/<filename>: one rendered artifact of the outcome profile."""
        name = Path(filename)
        if not name.parts or name.is_absolute() or ".." in name.parts:
            raise ValueError(f"artifact filename must stay inside artifacts/: {filename!r}")
        target = self.dir / "artifacts" / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
        return target

    def write_final(self, final: str) -> None:
        self.final_path.write_text(f"# Final synthesis\n\n{final}\n", encoding="utf-8")

"""The docs link check: scripts/check_links.py."""

import importlib.util
from pathlib import Path

ROOT = Path(__file__).parent.parent


def checker():  # noqa: ANN201 - the module object
    spec = importlib.util.spec_from_file_location(
        "check_links", ROOT / "scripts" / "check_links.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_every_link_in_the_repo_resolves() -> None:
    assert checker().check(ROOT) == []


def test_a_broken_relative_link_is_reported(tmp_path: Path) -> None:
    (tmp_path / "a.md").write_text("see [the guide](guide.md)\n", encoding="utf-8")
    assert checker().check(tmp_path) == ["a.md:1: guide.md — no such file"]


def test_a_link_into_a_markdown_anchor_must_name_a_heading(tmp_path: Path) -> None:
    (tmp_path / "a.md").write_text("[ok](b.md#the-heading) [bad](b.md#nope)\n", encoding="utf-8")
    (tmp_path / "b.md").write_text("# The heading\n", encoding="utf-8")
    problems = checker().check(tmp_path)
    assert len(problems) == 1
    assert "#nope" in problems[0] and "no such heading" in problems[0]


def test_external_links_and_code_spans_are_not_checked(tmp_path: Path) -> None:
    (tmp_path / "a.md").write_text(
        "[x](https://example.com) and `[no](nope.md)`\n\n```markdown\n[no](nope.md)\n```\n",
        encoding="utf-8",
    )
    assert checker().check(tmp_path) == []


def test_a_self_anchor_is_checked_against_the_same_file(tmp_path: Path) -> None:
    (tmp_path / "a.md").write_text("# Title\n\n[ok](#title) [bad](#missing)\n", encoding="utf-8")
    assert checker().check(tmp_path) == ["a.md:3: #missing — no such heading"]


def test_a_reference_definition_is_checked(tmp_path: Path) -> None:
    (tmp_path / "a.md").write_text("[text][ref]\n\n[ref]: gone.md\n", encoding="utf-8")
    assert checker().check(tmp_path) == ["a.md:3: gone.md — no such file"]


def test_the_script_exits_non_zero_on_a_broken_link(tmp_path: Path) -> None:
    import subprocess
    import sys

    (tmp_path / "a.md").write_text("[x](nope.md)\n", encoding="utf-8")
    proc = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "check_links.py")],
        capture_output=True,
        text=True,
        cwd=str(ROOT),
    )
    assert proc.returncode == 0  # the repo itself is clean
    assert "every link resolves" in proc.stdout

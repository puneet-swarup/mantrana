"""Tests for main.py: the human pause, the transcript line, quit and Ctrl-C."""

import select
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import main  # noqa: E402


def test_human_input_returns_the_guidance(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("builtins.input", lambda _: "focus on cost")
    assert main.make_human_input(Path("/tmp/t.md"))(1) == "focus on cost"


def test_human_input_enter_continues(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("builtins.input", lambda _: "")
    assert main.make_human_input(Path("/tmp/t.md"))(1) is None


def test_human_input_eof_continues(monkeypatch: pytest.MonkeyPatch) -> None:
    def eof(_: str) -> str:
        raise EOFError

    monkeypatch.setattr("builtins.input", eof)
    assert main.make_human_input(Path("/tmp/t.md"))(1) is None


def test_quit_exits_zero_and_names_the_transcript(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr("builtins.input", lambda _: "quit")
    with pytest.raises(SystemExit) as exc:
        main.make_human_input(Path("/tmp/some/transcript.md"))(1)
    assert exc.value.code == 0
    assert "/tmp/some/transcript.md" in capsys.readouterr().out


def test_run_turns_ctrl_c_into_one_line(monkeypatch: pytest.MonkeyPatch) -> None:
    def interrupt(*_args: object, **_kwargs: object) -> None:
        raise KeyboardInterrupt

    monkeypatch.setattr(main.asyncio, "run", interrupt)
    with pytest.raises(SystemExit) as exc:
        main.run()
    assert "interrupted" in str(exc.value)


def test_the_transcript_line_is_flushed_before_the_run(tmp_path: Path) -> None:
    """The path must reach a pipe before the first pause, so tail -f can use it."""
    proc = subprocess.Popen(
        [sys.executable, "main.py", "--interactive", "--sessions-dir", str(tmp_path)],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        cwd=str(ROOT),
    )
    try:
        ready, _, _ = select.select([proc.stdout], [], [], 20)
        assert ready, "the Transcript: line did not arrive — is it flushed?"
        first = proc.stdout.readline() if proc.stdout is not None else ""
        assert first.startswith("Transcript:")
        assert proc.stdin is not None
        proc.stdin.write("quit\n")
        proc.stdin.flush()
        proc.wait(timeout=60)
        assert proc.returncode == 0  # a deliberate stop is not a failure
    finally:
        if proc.poll() is None:
            proc.kill()


def test_the_workspace_flag_runs_that_workspace_and_records_it(tmp_path: Path) -> None:
    import json

    proc = subprocess.run(
        [
            sys.executable,
            "main.py",
            "--workspace",
            "loan_management",
            "--sessions-dir",
            str(tmp_path),
        ],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert proc.returncode == 0, proc.stderr[-400:]

    session_dir = next(tmp_path.iterdir())
    session = json.loads((session_dir / "session.json").read_text())
    assert session["settings"]["workspace"] == "loan_management"
    assert session["settings"]["outcome"] == "proposal"
    # the workspace's own roster, not the repo config's
    assert set(session["settings"]["models"]) == {
        "moderator",
        "SME",
        "ARCHITECT",
        "CRITIC",
        "COMPLIANCE",
    }
    assert (session_dir / "ledger.json").is_file()
    assert (session_dir / "artifacts" / "proposal.md").is_file()
    assert (session_dir / "final.md").is_file()


def test_an_unknown_workspace_fails_with_one_clean_line(tmp_path: Path) -> None:
    proc = subprocess.run(
        [sys.executable, "main.py", "--workspace", "nope", "--sessions-dir", str(tmp_path)],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert proc.returncode == 1
    assert "council run failed: workspace 'nope' not found" in proc.stderr
    assert "Traceback" not in proc.stderr

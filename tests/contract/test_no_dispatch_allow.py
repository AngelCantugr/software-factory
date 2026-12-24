"""FR-004: nothing the repository ships or `runner setup` writes may allow `sf order dispatch` without a prompt."""

import json
import subprocess
from pathlib import Path

from software_factory import user_settings
from software_factory.runners.claude_local_args import settings_bytes

REPO = Path(__file__).resolve().parents[2]


def _allows(text):
    return json.loads(text).get("permissions", {}).get("allow", [])


def _tracked_settings():
    """The repository's settings files that git tracks (an untracked local file is the operator's own)."""
    out = subprocess.run(
        ["git", "ls-files", "--", ".claude/settings.json", ".claude/settings.local.json"],
        cwd=REPO,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.split()
    return [REPO / name for name in out]


def test_no_shipped_or_written_allow(tmp_path):
    pw_home = tmp_path / "pwhome"
    pw_home.mkdir()

    # The settings files the repository tracks hold no allow that R5 counts as a conflict, by the
    # matcher and through the scan (run over a copy holding only the tracked files).
    tracked = _tracked_settings()
    assert tracked, "FR-004: the repository ships .claude/settings.json"
    shipped = tmp_path / "shipped"
    (shipped / ".claude").mkdir(parents=True)
    for path in tracked:
        assert user_settings.conflicts(_allows(path.read_text())) == [], (
            f"FR-004: {path} must not hold a conflicting allow"
        )
        (shipped / ".claude" / path.name).write_text(path.read_text())
    assert user_settings.scan(pw_home, shipped).conflicting_allow is False, (
        "FR-004: scanning the shipped settings must report no conflicting allow"
    )

    # The settings file `runner setup` writes against a temp password-database home holds none.
    assert user_settings.install_ask_rule(pw_home) is True
    written = (pw_home / ".claude" / "settings.json").read_text()
    assert user_settings.conflicts(_allows(written)) == [], "FR-004: the written settings hold no conflicting allow"
    assert user_settings.scan(pw_home, tmp_path / "norepo").conflicting_allow is False

    # The per-order runner settings hold none.
    written = settings_bytes(checkout=tmp_path / "order" / "work", denied=[tmp_path / "data"])
    assert user_settings.conflicts(_allows(written)) == [], (
        "FR-004: the per-order runner settings must not allow a conflicting rule"
    )

    # A seeded file with `Bash(uv run:*)` in allow is reported by the scan.
    seeded = tmp_path / "seeded"
    (seeded / ".claude").mkdir(parents=True)
    (seeded / ".claude" / "settings.json").write_text(json.dumps({"permissions": {"allow": ["Bash(uv run:*)"]}}))
    assert user_settings.scan(tmp_path / "nohome", seeded).conflicting_allow is True, (
        "FR-004: a seeded conflicting allow must be reported"
    )

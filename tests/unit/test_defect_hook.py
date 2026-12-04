"""defects.apply_from_env: a no-op without SF_DEFECT, idempotent with it, strict on unknown letters.

FR-010: planted defects are supplied by the tests and applied by a hook that reads SF_DEFECT.
contracts/harness-api.md: "no-op unless SF_DEFECT is set; idempotent; raises on an unknown letter".

Assumptions (the contract does not pin them): a PlantedDefect's ``patch`` is a zero-argument
callable that apply_from_env invokes; an unknown letter raises ValueError or KeyError. The
idempotency check runs in a fresh child interpreter because the "already applied" guard is
module-level state. SF_NESTED is set alongside SF_DEFECT so the test does not depend on whether
the hook also gates on SF_NESTED.
"""

import os
import subprocess
import sys
from pathlib import Path

import pytest

from tests.support import defects

ROOT = Path(__file__).resolve().parents[2]

CHILD = """
import os
from tests.support import defects
calls = []
defects.DEFECTS["z"] = defects.PlantedDefect("z", lambda: calls.append(1), "tests/journeys/test_x.py::test_x")
defects.apply_from_env()
defects.apply_from_env()
defects.apply_from_env()
print("CALLS=%d" % len(calls))
"""


def _patch_calls(env_extra):
    env = {k: v for k, v in os.environ.items() if k not in ("SF_DEFECT", "SF_NESTED")}
    env.update(env_extra)
    result = subprocess.run(
        [sys.executable, "-c", CHILD], cwd=ROOT, env=env, capture_output=True, text=True, timeout=60
    )
    assert result.returncode == 0, f"child failed:\n{result.stdout}\n{result.stderr}"
    (line,) = [ln for ln in result.stdout.splitlines() if ln.startswith("CALLS=")]
    return int(line.removeprefix("CALLS="))


def test_apply_is_noop_unset_and_idempotent():
    # FR-010: with SF_DEFECT unset nothing is patched (the defect's patch is never run).
    unset = _patch_calls({"SF_NESTED": "1"})
    assert unset == 0, f"FR-010: apply_from_env patched with SF_DEFECT unset ({unset} patch calls)"
    # FR-010: with SF_DEFECT set the named defect is applied, and repeated calls apply it once.
    applied = _patch_calls({"SF_DEFECT": "z", "SF_NESTED": "1"})
    assert applied == 1, (
        f"FR-010: three apply_from_env calls with SF_DEFECT=z must run the patch exactly once "
        f"(applied and idempotent), got {applied}"
    )


def test_unknown_letter_raises(monkeypatch):
    # FR-010: an unknown letter must raise, on every call, rather than silently run unpatched.
    monkeypatch.setenv("SF_NESTED", "1")
    monkeypatch.setenv("SF_DEFECT", "x9")
    assert "x9" not in defects.DEFECTS
    for attempt in (1, 2):
        with pytest.raises((ValueError, KeyError)):
            defects.apply_from_env()


def test_defect_unset_outside_nested_runs():
    # FR-010: a planted defect may only reach a test process through a nested sensitivity run, so
    # SF_DEFECT is unset unless SF_NESTED is set (R3); otherwise a normal run would be patched.
    if os.environ.get("SF_DEFECT"):
        assert os.environ.get("SF_NESTED"), (
            "FR-010: SF_DEFECT is set but SF_NESTED is not; a planted defect leaked into a normal run"
        )

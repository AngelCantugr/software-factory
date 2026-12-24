"""Shared fixtures. The session hook fails the run if any test was skipped."""

import itertools
import os
import sys
from datetime import datetime, timedelta, timezone

import pytest

# Meta tests that start nested pytest runs; a nested run (SF_NESTED set) must not run them again.
NESTED_DESELECTED = ("test_defect_sensitivity.py", "test_tree_unchanged.py")

if os.environ.get("SF_DEFECT"):
    # Lazy and guarded: only a planted-defect run needs the hook, so a conftest copied into a
    # bare tmp tree still imports without tests.support.
    from tests.support import defects

    defects.apply_from_env()


class FixedClock:
    """Callable returning a fixed timezone-aware UTC datetime; tests may advance it."""

    def __init__(self, start: datetime) -> None:
        self.now = start

    def __call__(self) -> datetime:
        return self.now

    def advance(self, **kwargs: float) -> datetime:
        self.now += timedelta(**kwargs)
        return self.now


class FixedIds:
    """Callable returning 16 lowercase hex characters, in a predictable sequence."""

    def __init__(self) -> None:
        self._counter = itertools.count(1)

    def __call__(self) -> str:
        return f"{next(self._counter):016x}"


@pytest.fixture
def store_root(tmp_path):
    """A fresh store root path that does not yet exist, so the store creates it 0700."""
    return tmp_path / "store"


@pytest.fixture
def fixed_clock():
    return FixedClock(datetime(2026, 1, 1, 12, 0, 0, tzinfo=timezone.utc))


@pytest.fixture
def fixed_ids():
    return FixedIds()


class StubRunner:
    """Trivial Runner: launch returns a fixed handle, lookup finds nothing."""

    HANDLE = "stub-handle"

    def launch(self, order_id: str, launch_description: dict) -> str:
        return self.HANDLE

    def lookup(self, order_id: str) -> str | None:
        return None


@pytest.fixture
def stub_runner():
    return StubRunner()


def pytest_collection_modifyitems(config, items):
    nested = os.environ.get("SF_NESTED")
    kept, dropped = [], []
    for item in items:
        # Deselected, not skipped: the session hook below fails a run on any skip.
        unwanted = (nested and item.path.name in NESTED_DESELECTED) or (
            sys.platform != "darwin" and item.get_closest_marker("macos")
        )
        (dropped if unwanted else kept).append(item)
    if dropped:
        config.hook.pytest_deselected(items=dropped)
        items[:] = kept


# The one skip that is expected: process start identity is read from /proc, so a platform
# without it (macOS) cannot run that test. Any other skip, or this one where /proc exists, fails.
_NO_PROC_SKIP = "process start identity is read from /proc"


def _expected_skip(report) -> bool:
    reason = str(report.longrepr[2]) if isinstance(report.longrepr, tuple) else ""
    return _NO_PROC_SKIP in reason and not os.path.exists("/proc/self/stat")


def pytest_sessionfinish(session, exitstatus):
    reporter = session.config.pluginmanager.get_plugin("terminalreporter")
    if reporter is None:
        return
    skipped = [r for r in reporter.stats.get("skipped", []) if not _expected_skip(r)]
    if skipped and session.exitstatus == 0:
        session.exitstatus = 1

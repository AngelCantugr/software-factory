"""Runner text never reaches the store or the caller (FR-015).

FR-015: status and errors returned to callers are fixed fields and reason codes; text from a
runner is never returned or stored. A marker string is planted in the exception a runner raises
from `launch` / `lookup`, and the whole store tree plus every caller-visible surface is searched.
Expected values are literal; sealed orders come from the public create/seal path.
"""

import pytest

from software_factory.core import OrderCore
from software_factory.errors import FactoryError
from software_factory.sqlite_store import SqliteStore as Store
from tests.fakes.runner import FakeRunner

FIELDS = {
    "intent": "Add a health endpoint",
    "brief": "Implement GET /health returning 200.",
    "repo": "example/service",
    "base_sha": "b" * 40,
    "runner_id": "stub",
    "launch_description": {"model": "model-x", "args": ["--fast"]},
    "deliverable_predicate": {
        "branch": "factory/x",
        "min_commits_past_base": 1,
        "verify": [{"cmd": "pytest", "expect": "0"}],
        "tasks": ["T1"],
        "pr": "optional",
        "report_path": "report.md",
    },
    "memories": [],
    "conventions": "",
}


class RunnerBoom(Exception):
    """A runner-specific exception type whose text carries the marker in several places."""

    def __init__(self, marker):
        super().__init__(f"runner failed: {marker}", marker)
        self.marker = marker


def raising(marker):
    """An exception with the marker in its message, args, and its own cause chain."""
    inner = ValueError(f"inner {marker}")
    boom = RunnerBoom(marker)
    boom.__cause__ = inner
    return boom


@pytest.fixture
def runner(tmp_path):
    return FakeRunner(tmp_path / "runner-calls.jsonl")


@pytest.fixture
def core(store_root, runner, fixed_clock, fixed_ids):
    return OrderCore(store_root, {"stub": runner}, clock=fixed_clock, ids=fixed_ids)


@pytest.fixture
def store(store_root, core):
    return Store(store_root)


def make_sealed(core):
    order_id = core.create_order("model", dict(FIELDS))
    return order_id, core.seal_order("operator", order_id)


def tree_text(root):
    """Every file under the store root, concatenated (tolerant of non-UTF-8 bytes)."""
    return "".join(
        path.read_bytes().decode("utf-8", errors="replace")
        for path in sorted(root.rglob("*"))
        if path.is_file()
    )


def test_launch_exception_text_never_stored(core, runner, store_root):
    marker = "RUNNER-LAUNCH-MARKER-5c1e9"
    order_id, sealed_hash = make_sealed(core)
    runner.raise_on_launch(raising(marker))

    with pytest.raises(FactoryError) as caught:
        core.dispatch("operator", order_id, {"request_hash": sealed_hash, "source": "operator_signal"})

    err = caught.value
    assert runner.launch_count(order_id) == 1, "precondition: the runner's launch was reached"
    assert err.code == "LAUNCH_OUTCOME_UNKNOWN", "the error is a fixed reason code (FR-015)"
    assert marker not in str(err), "launch exception text is not in str(err) (FR-015)"
    assert marker not in repr(err), "launch exception text is not in repr(err) (FR-015)"
    assert marker not in repr(err.args), "launch exception text is not in err.args (FR-015)"
    assert err.__cause__ is None, "the runner's exception is not err.__cause__ (FR-015)"
    assert err.__context__ is None, "the runner's exception is not err.__context__ (FR-015)"
    assert marker not in tree_text(store_root), "launch exception text is never stored (FR-015)"


def test_lookup_exception_text_never_stored(core, store, runner, store_root):
    marker = "RUNNER-LOOKUP-MARKER-8d2b4"
    order_id, sealed_hash = make_sealed(core)
    runner.raise_on_launch(RuntimeError("launch failed"))
    with pytest.raises(FactoryError) as first:
        core.dispatch("operator", order_id, {"request_hash": sealed_hash, "source": "operator_signal"})
    assert first.value.code == "LAUNCH_OUTCOME_UNKNOWN", "precondition: order is launching"
    runner.raise_on_lookup(raising(marker))

    try:
        result = core.resolve("core", order_id)
    except FactoryError as err:
        assert marker not in str(err), "lookup exception text is not in str(err) (FR-015)"
        assert marker not in repr(err), "lookup exception text is not in repr(err) (FR-015)"
        assert marker not in repr(err.args), "lookup exception text is not in err.args (FR-015)"
        assert err.__cause__ is None, "the lookup exception is not err.__cause__ (FR-015)"
        assert err.__context__ is None, "the lookup exception is not err.__context__ (FR-015)"
    else:
        assert result == "launching", f"a lookup error is inconclusive, got {result!r}"
        assert marker not in repr(result), "the return value carries no runner text (FR-015)"

    assert runner.lookup_count(order_id) == 1, "precondition: the runner's lookup was reached"
    assert marker not in repr(store.read_events(order_id)), "no event stores lookup text (FR-015)"
    assert marker not in repr(store.read_order(order_id)), "order.json stores no lookup text (FR-015)"
    assert marker not in tree_text(store_root), "lookup exception text is never stored (FR-015)"

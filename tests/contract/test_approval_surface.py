"""Only dispatch accepts an approval (FR-009); public methods are found by inspection."""

import inspect

import pytest

from software_factory.core import OrderCore
from software_factory.errors import FactoryError, ReasonCode
from tests.support.journey import Journey


def test_only_dispatch_accepts_approval():
    public = [
        name
        for name, member in inspect.getmembers(OrderCore, predicate=inspect.isfunction)
        if not name.startswith("_")
    ]
    assert public, "OrderCore must expose public methods"
    assert "dispatch" in public

    with_approval = [
        name for name in public if "approval" in inspect.signature(getattr(OrderCore, name)).parameters
    ]
    assert with_approval == ["dispatch"], (
        f"only dispatch may take an approval parameter (FR-009), found on {with_approval!r}"
    )


FIELDS = {
    "intent": "Add a health endpoint",
    "brief": "Implement GET /health returning 200.",
    "repo": "repo-a",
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

_MISSING = object()


_ACCEPTED = ["operator_prompt", "operator_terminal", "operator_signal"]
_REFUSED = [_MISSING, None, "", "operator_agent", "OPERATOR_PROMPT", "runner", 7]
_IDS = ["prompt", "terminal", "signal", "missing", "none", "empty", "unknown", "upper-case", "runner", "int"]


@pytest.mark.parametrize("source", _ACCEPTED + _REFUSED, ids=_IDS)
def test_dispatch_source_is_explicit_and_closed(tmp_path, source):
    j = Journey(tmp_path)
    try:
        order_id, sealed_hash = j.seal(FIELDS)
        approval = {"request_hash": sealed_hash}
        if source is not _MISSING:
            approval["source"] = source
        core = j.core()
        if source in _ACCEPTED:
            core.dispatch("operator", order_id, approval)
            dispatched = [e for e in core.get_events("operator", order_id) if e["type"] == "dispatched"]
            assert [e["approval_source"] for e in dispatched] == [source], (
                f"FR-004: the dispatch event must record approval_source {source!r}"
            )
            assert j.launches(order_id) == 1
            return
        try:
            core.dispatch("operator", order_id, approval)
        except FactoryError as refused:
            assert refused.code == ReasonCode.APPROVAL_REQUIRED, (
                f"FR-004: source {source!r} must be refused APPROVAL_REQUIRED, got {refused.code!r}"
            )
        else:
            pytest.fail(f"FR-004: source {source!r} must be refused APPROVAL_REQUIRED, but dispatch succeeded")
        status = core.get_order("operator", order_id)["status"]
        assert status == "sealed", f"SC-002: a refused source must leave the order sealed, got {status!r}"
        types = [e["type"] for e in core.get_events("operator", order_id)]
        assert "dispatched" not in types, "SC-002: a refused source must record no dispatched event"
        assert j.launches(order_id) == 0, "SC-002: a refused source must not launch the runner"
    finally:
        j.close()

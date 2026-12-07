"""Crash safety of seal (FR-014, SC-005): the sealed request, the order change and the sealed event
commit in one transaction, so a crash before it leaves a complete draft and a retried seal completes.
"""

import multiprocessing

from software_factory.core import OrderCore
from software_factory.hashing import request_hash
from software_factory.sqlite_store import SqliteStore as Store
from tests.integration._crash_helpers import (
    CRASH_EXIT_CODE,
    seal_then_crash_at,
)
from tests.support import raw_db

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


def test_crash_before_seal_commit(
    store_root, stub_runner, fixed_clock, fixed_ids
):
    core = OrderCore(
        store_root, {"stub": stub_runner}, clock=fixed_clock, ids=fixed_ids
    )
    order_id = core.create_order(
        "model", {k: FIELDS[k] for k in ("intent", "brief", "repo")}
    )
    core.update_draft(
        "model",
        order_id,
        {k: v for k, v in FIELDS.items() if k not in ("intent", "brief", "repo")},
    )
    store = Store(store_root)
    events_before = store.read_events(order_id)

    ctx = multiprocessing.get_context("spawn")
    proc = ctx.Process(
        target=seal_then_crash_at, args=(str(store_root), order_id, "commit:before")
    )
    proc.start()
    proc.join(60)
    if proc.is_alive():
        proc.kill()
        proc.join()
        raise AssertionError("crash child did not finish within 60s")

    assert proc.exitcode == CRASH_EXIT_CODE, (
        f"child must reach the seal commit and exit {CRASH_EXIT_CODE}; got {proc.exitcode}"
    )

    # FR-014: all-or-nothing -- the order is still a complete draft, with no sealed event and no
    # sealed request
    order = store.read_order(order_id)
    assert order["status"] == "draft", "crash before the seal commit must leave status draft"
    assert order["draft"] == {**FIELDS}, "the draft must be intact after the crash"
    assert store.read_events(order_id) == events_before, "no event may be written by a crashed seal"
    assert raw_db.request_body(store_root, order_id) is None, "no sealed request may be left behind"

    # SC-005 / FR-014: a retried seal on a fresh core completes the seal
    retry = OrderCore(store_root, {"stub": stub_runner}, clock=fixed_clock, ids=fixed_ids)
    returned = retry.seal_order("operator", order_id)

    request = store.read_request(order_id)
    sealed_launch = {**FIELDS["launch_description"], "time_limit_seconds": 21600}
    for name, value in {**FIELDS, "launch_description": sealed_launch}.items():
        assert request.get(name) == value, f"the sealed request must hold field {name}"
    assert request.get("order_id") == order_id
    assert request.get("target_branch") == f"factory/{order_id}"
    assert request.get("request_hash") == request_hash(request), (
        "the stored hash must match its own sealed fields"
    )
    assert returned == request["request_hash"]

    assert store.read_order(order_id)["status"] == "sealed", "retried seal must set status sealed"
    new_events = store.read_events(order_id)[len(events_before) :]
    assert [e["type"] for e in new_events] == ["sealed"], (
        f"exactly one sealed event expected after crash and retry, got {new_events!r}"
    )

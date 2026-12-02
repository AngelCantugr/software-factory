"""Crash safety of seal (FR-014, SC-005): request.json is written before order.json commits, so
a crash between the two leaves a draft, and a retried seal completes and overwrites the leftover.
"""

import json
import multiprocessing

from software_factory.core import OrderCore
from software_factory.hashing import request_hash
from software_factory.store import Store
from tests.integration._crash_helpers import (
    CRASH_EXIT_CODE,
    seal_then_crash_at_order_commit,
)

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


def test_crash_between_request_and_order_files(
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
        target=seal_then_crash_at_order_commit, args=(str(store_root), order_id)
    )
    proc.start()
    proc.join(60)
    if proc.is_alive():
        proc.kill()
        proc.join()
        raise AssertionError("crash child did not finish within 60s")

    assert proc.exitcode == CRASH_EXIT_CODE, (
        f"child must reach the order.json os.replace in Store.commit and exit "
        f"{CRASH_EXIT_CODE}; got {proc.exitcode}"
    )

    # FR-014: all-or-nothing -- the order is still a complete draft, with no sealed event
    order = store.read_order(order_id)
    assert order["status"] == "draft", (
        "crash before order.json commit must leave status draft"
    )
    expected_draft = {**FIELDS}
    assert order["draft"] == expected_draft, "the draft must be intact after the crash"
    assert store.read_events(order_id) == events_before, (
        "no event may be written by a crashed seal"
    )

    # request.json is written before order.json commits, so the crash leaves it behind; if seal
    # committed order.json first, the child would die before ever writing it.
    request_path = store_root / order_id / "request.json"
    assert request_path.exists(), (
        "request.json must be written before the order.json commit"
    )

    # Replace the leftover with deliberately different content; the retry must overwrite it.
    request_path.write_text(json.dumps({"stale": "leftover from a crashed seal"}))

    # SC-005 / FR-014: a retried seal on a fresh core completes the seal
    retry = OrderCore(
        store_root, {"stub": stub_runner}, clock=fixed_clock, ids=fixed_ids
    )
    returned = retry.seal_order("operator", order_id)

    request = json.loads(request_path.read_text())
    assert "stale" not in request, (
        "retried seal must overwrite the leftover request.json"
    )
    for name, value in FIELDS.items():
        assert request.get(name) == value, f"request.json must hold sealed field {name}"
    assert request.get("order_id") == order_id
    assert request.get("target_branch") == f"factory/{order_id}"
    assert request.get("request_hash") == request_hash(request), (
        "request.json hash must match its own sealed fields"
    )
    assert returned == request["request_hash"]

    assert store.read_order(order_id)["status"] == "sealed", (
        "retried seal must set status sealed"
    )
    new_events = store.read_events(order_id)[len(events_before) :]
    assert [e["type"] for e in new_events] == ["sealed"], (
        f"exactly one sealed event expected after crash and retry, got {new_events!r}"
    )

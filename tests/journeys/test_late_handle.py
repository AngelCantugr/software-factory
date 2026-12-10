"""The late-handle journey (spec FR-008b).

While the runner call is in flight the test commits the order to ``running`` with handle H1 through
the store (the race is forged on purpose, accepted by the spec); the launch then returns H2. The
core must keep H1 in one ``late_handle`` event and store H2, with the clock moved between the two.
"""

from datetime import UTC, datetime, timedelta

from software_factory.sqlite_store import SqliteStore
from tests.journeys.test_file_inspection import FIELDS
from tests.support import raw_db
from tests.support.audit import assert_clean
from tests.support.journey import Journey

H1 = "handle-one"
H2 = "handle-two"
START = datetime(2026, 1, 1, 12, 0, 0, tzinfo=UTC)


def test_late_handle_keeps_earlier_handle(tmp_path):
    j = Journey(tmp_path)
    now = [START]
    core = j.core(lambda: now[0])
    order_id, request_hash = j.seal(FIELDS)
    runner = j._runner
    runner.block_launch()  # the launch waits at its gate; the hook below releases it, so no thread is needed
    runner.launch_returns(H2)
    seen = {}

    def forge_race():
        now[0] = START + timedelta(minutes=5)
        with SqliteStore(j.root) as store:
            order = store.read_order(order_id)
            at = now[0].isoformat()
            event = {
                "version": order["version"],
                "type": "launched",
                "actor": "core",
                "reason": None,
                "from_status": "launching",
                "to_status": "running",
                "at": at,
                "request_hash": None,
                "approval_source": None,
            }
            record = {
                **order,
                "status": "running",
                "response": {"handle": H1, "launched_at": at},
                "launch_attempt": None,
                "updated_at": at,
            }
            store.commit(order_id, record, event, order["version"])
        seen["first_at"] = at
        now[0] = START + timedelta(minutes=10)
        runner.open_launch_gate()

    runner.hook = forge_race

    assert j.dispatch(order_id, request_hash) == "running", (
        "FR-008b: the dispatch returns the status the order ended in"
    )

    order = core._store.read_order(order_id)
    assert order["status"] == "running", "FR-008b: the order is running"
    assert order["response"]["handle"] == H2, "FR-008b: the stored handle is H2"
    assert order["response"]["launched_at"] != seen["first_at"], (
        "FR-008b: the response's timestamp differs from the original"
    )
    events = core.get_events("operator", order_id)
    late = [e for e in events if e["type"] == "late_handle"]
    assert len(late) == 1, f"FR-008b: exactly one late_handle event, got {len(late)}"
    assert [e["type"] for e in events] == [
        "created",
        "sealed",
        "dispatched",
        "launched",
        "late_handle",
    ], "FR-008b: the late handle follows the forged launched event"
    assert j.launches(order_id) == 1, "FR-008b: the runner was called once"
    j.close()
    with raw_db.raw(j.root) as conn:
        (extra,) = conn.execute(
            "SELECT extra FROM events WHERE type='late_handle'"
        ).fetchone()
    assert extra is not None and H1 in extra, (
        "FR-008b: the late_handle event keeps H1 in its extra data"
    )
    assert_clean(j.root, j.log)

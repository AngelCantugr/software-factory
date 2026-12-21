"""`sf order new --report <path>` makes the order's deliverable a report file (007 FR-003, amendment A-001).

FR-003 (as revised): `order new` takes a required `--report <path>`; no or an empty report path is
`MISSING_FIELD` naming `report` and creates nothing; the stored predicate is the branch, at least one
commit past base, the verify commands, `tasks: []` and `report_path` = the `--report` value; `pr` is optional.
Reuses the journey fixture and helpers of test_cli_journey.py (data dir, fake runner, claude probe).
"""

import json

import pytest

from tests.integration import test_cli_journey
from tests.integration.test_cli_journey import _finish_run, _sf, _stored_status
from tests.support.raw_db import raw

journey = (
    test_cli_journey.journey
)  # the journey fixture: data dir, fake runner, claude probe

BASE = [
    "order",
    "new",
    "--intent",
    "Add health",
    "--brief",
    "Do it",
    "--verify",
    "true",
]


def _drafts(journey):
    with raw(journey.home) as conn:
        rows = conn.execute("SELECT order_id, status, draft FROM orders").fetchall()
    return {
        oid: (status, json.loads(draft) if draft else None)
        for oid, status, draft in rows
    }


def test_order_new_report_is_stored_in_the_draft_predicate(journey, capsys):
    # FR-003: `report_path` = the --report value, `tasks` = [], at least one commit past base, pr optional.
    status, fields, text = _sf(capsys, *BASE, "--report", "report.md")

    assert status == 0, (
        f"FR-003: `order new --report report.md` must create a draft; got {status}: {text!r}"
    )
    _, draft = _drafts(journey)[fields["order_id"]]
    predicate = draft["deliverable_predicate"]
    assert predicate.get("report_path") == "report.md", (
        f"FR-003: report_path must be the --report value; got {predicate}"
    )
    assert predicate.get("tasks") == [], (
        f"FR-003: the predicate's tasks must be an empty list; got {predicate}"
    )
    assert predicate.get("min_commits_past_base") == 1, (
        f"FR-003: at least one commit past base; got {predicate}"
    )
    assert [v["cmd"] for v in predicate["verify"]] == ["true"], (
        f"FR-003: the verify commands are kept; got {predicate}"
    )
    assert predicate.get("pr") == "optional", f"FR-003: pr is optional; got {predicate}"


@pytest.mark.parametrize("report_args", [[], ["--report", ""]], ids=["absent", "empty"])
def test_order_new_without_a_report_is_refused_and_creates_nothing(
    journey, capsys, report_args
):
    # FR-003: no or empty report path -> MISSING_FIELD naming `report`, nothing created.
    status, fields, text = _sf(capsys, *BASE, *report_args)

    assert status == 2, (
        f"FR-003: `order new` with report {report_args!r} must be refused with exit 2; got {status}: {text!r}"
    )
    assert fields.get("code") == "MISSING_FIELD", (
        f"FR-003: must print code=MISSING_FIELD; got {text!r}"
    )
    assert fields.get("field") == "report", (
        f"FR-003: the refusal must name field=report; got {text!r}"
    )
    assert _drafts(journey) == {}, "FR-003: a refused `order new` creates no order"
    with raw(journey.home) as conn:
        (events,) = conn.execute("SELECT COUNT(*) FROM events").fetchone()
    assert events == 0, "FR-003: a refused `order new` records no event"


def test_order_placed_with_report_ends_delivered(journey, capsys):
    # FR-003: the predicate `order new --report report.md` writes is satisfiable: one commit past base
    # adding report.md on factory/<id> verifies `delivered`, not `partial`.
    status, new, text = _sf(capsys, *BASE, "--report", "report.md")
    assert status == 0, (
        f"FR-003: `order new --report report.md` must create a draft; got {status}: {text!r}"
    )
    order_id = new["order_id"]
    status, _, text = _sf(capsys, "order", "seal", order_id)
    assert status == 0, f"setup: order seal failed: {text!r}"
    status, fields, text = _sf(capsys, "order", "dispatch", order_id)
    assert status == 0 and fields.get("status") == "running", (
        f"setup: dispatch must reach running: {text!r}"
    )
    _finish_run(journey, order_id)

    status, fields, text = _sf(capsys, "order", "status", order_id)

    assert status == 0, f"FR-003: `order status` must exit 0; got {status}: {text!r}"
    assert fields.get("status") == "delivered", (
        f"FR-003: an order placed with --report whose branch holds one commit adding report.md must end delivered; got {text!r}"
    )
    assert _stored_status(journey, order_id) == "delivered", (
        "FR-003: the stored status is delivered, not partial"
    )

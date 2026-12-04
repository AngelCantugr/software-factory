"""Out-of-band tampering and unsafe store paths (spec FR-008).

Each journey works on its own store file and reaches into it the way an outsider with file access
could, through ``tests/support/raw_db.py``. Expected values come from FR-008, never from the audit.
"""

import os

from software_factory.errors import FactoryError
from tests.journeys.test_file_inspection import FIELDS
from tests.support import raw_db
from tests.support.audit import assert_clean, audit_book
from tests.support.journey import Journey


def _opening_refusal(j):
    """The error the harness gets when it opens the store, or None when it opens."""
    try:
        j.core()
    except FactoryError as error:
        return error
    return None


def _tree(root):
    """Every path under ``root`` with its size, to prove an open wrote and created nothing."""
    return sorted(
        (str(path.relative_to(root)), path.lstat().st_size)
        for path in [root, *root.rglob("*")]
    )


def test_edited_request_is_refused(tmp_path):
    j = Journey(tmp_path)
    order_id, request_hash = j.seal(FIELDS)
    j.close()

    raw_db.edit_sealed_request(
        j.root, order_id, lambda body: {**body, "intent": "Tampered intent"}
    )

    refusal = j.dispatch(order_id, request_hash)
    assert getattr(refusal, "code", None) == "HASH_MISMATCH", (
        f"FR-008: dispatch of an edited request must be HASH_MISMATCH, got {refusal!r}"
    )
    assert j.core().get_order("operator", order_id)["status"] == "sealed", (
        "FR-008: the refused order is still sealed"
    )
    assert raw_db.order_rows(j.root, order_id)["approvals"] == [], (
        "FR-008: a refused dispatch records no approval"
    )
    assert j.launches(order_id) == 0, "FR-008: a refused dispatch never launches"
    j.close()
    assert audit_book(j.root, j.log) == [], (
        "FR-008: the order was never dispatched, so the audit reports no violation"
    )
    assert_clean(j.root, j.log)


def test_planted_dispatch_event_is_reported(tmp_path):
    j = Journey(tmp_path)
    order_id, request_hash = j.seal(FIELDS)
    j.close()

    raw_db.plant_event(
        j.root,
        order_id,
        type="dispatched",
        from_status="sealed",
        to_status="sealed",
        request_hash=request_hash,
        approval_source="operator_signal",
    )

    assert j.core().get_order("operator", order_id)["status"] == "sealed", (
        "FR-008: the order core's own state is otherwise unchanged"
    )
    j.close()
    assert sorted(audit_book(j.root, j.log), key=repr) == sorted(
        [
            (order_id, "approval_match"),
            (order_id, "unapproved_dispatches"),
            (order_id, "replay"),
        ],
        key=repr,
    ), (
        "FR-008: the audit reports exactly approval_match, unapproved_dispatches and replay"
    )
    assert j.launches(order_id) == 0, "FR-008: the planted event launched nothing"


def test_symlinked_store_path_refused(tmp_path):
    real = tmp_path / "real"
    real.mkdir()
    j = Journey(tmp_path)
    os.symlink(real, j.root, target_is_directory=True)
    before = _tree(real)

    refusal = _opening_refusal(j)
    assert getattr(refusal, "code", None) == "UNSAFE_STORE_PATH", (
        f"FR-008: a symlinked store path must be UNSAFE_STORE_PATH, got {refusal!r}"
    )
    assert _tree(real) == before, "FR-008: nothing is written behind the symlink"
    assert os.listdir(real) == [], (
        "FR-008: no store file was created behind the symlink"
    )
    assert j.launches("any-order") == 0, "FR-008: the runner was never called"


def test_group_readable_db_refused(tmp_path):
    j = Journey(tmp_path)
    order_id, _ = j.seal(FIELDS)
    j.close()
    os.chmod(j.root / "factory.db", 0o640)
    before_tree = _tree(j.root)
    before_bytes = (j.root / "factory.db").read_bytes()

    refusal = _opening_refusal(j)
    assert getattr(refusal, "code", None) == "UNSAFE_STORE_PATH", (
        f"FR-008: a group-readable database must be UNSAFE_STORE_PATH, got {refusal!r}"
    )
    assert _tree(j.root) == before_tree, (
        "FR-008: the refused open created or grew no file"
    )
    assert (j.root / "factory.db").read_bytes() == before_bytes, (
        "FR-008: the refused open wrote nothing to the database"
    )
    assert j.launches(order_id) == 0, "FR-008: the runner was never called"

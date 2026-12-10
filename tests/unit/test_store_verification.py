"""What the schema itself refuses about verification results (FR-010, FR-015, SC-009).

The rows are written with a raw connection: the refusals must hold whoever the writer is.
"""

import inspect
import multiprocessing
import os
import shutil
import sqlite3
from datetime import UTC, datetime

import pytest

from software_factory.errors import FactoryError, ReasonCode, StoreConflict
from software_factory.sqlite_store import SqliteStore
from tests.integration._crash_helpers import CRASH_EXIT_CODE
from tests.support.raw_db import TABLES, drop_trigger, raw
from tests.support.records import (
    HASH,
    NOW,
    ORDER_A,
    ORDER_B,
    dispatch,
    event,
    record,
    seal,
)

RESULT_TABLES = ("verifications", "verification_checks")


@pytest.fixture
def store(store_root):
    with SqliteStore(store_root) as opened:
        yield opened


def run_order(store, order_id=ORDER_A):
    """Take a new order to ``running`` through the store's public operations."""
    seal(store, order_id)
    dispatch(store, order_id)
    order = store.read_order(order_id)
    store.commit(
        order_id,
        {**order, "status": "running", "launch_attempt": None, "response": {"handle": "h", "launched_at": NOW}},
        event("launched", "launching", "running"),
        order["version"],
    )


def require_result_tables(conn):
    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    missing = [t for t in RESULT_TABLES if t not in tables]
    assert not missing, f"the store has no {missing} to hold and protect verification results"


def insert_verification(conn, order_id, outcome="delivered"):
    conn.execute(
        "INSERT INTO verifications (order_id, request_hash, head_sha, outcome, started_at, finished_at)"
        " VALUES (?, ?, ?, ?, ?, ?)",
        (order_id, HASH, "a" * 40, outcome, NOW, NOW),
    )


def insert_check(conn, order_id, seq, verb="INSERT"):
    conn.execute(
        f"{verb} INTO verification_checks (order_id, seq, kind, ref, outcome, reason,"
        " exit_code, duration_ms, found, needed)"
        " VALUES (?, ?, 'branch', NULL, 'pass', NULL, NULL, NULL, NULL, NULL)",
        (order_id, seq),
    )


def assert_refused(write, what, token=""):
    """``write()`` must be refused by the schema, naming ``token`` when one is given."""
    try:
        write()
    except sqlite3.IntegrityError as exc:
        assert token in str(exc), f"{what} was refused by {exc}, not with {token}"
        return
    pytest.fail(f"the store accepted {what}")


def result_rows(conn):
    return {t: conn.execute(f"SELECT * FROM {t} ORDER BY 1, 2").fetchall() for t in RESULT_TABLES}


@pytest.mark.parametrize("operation", ["update", "delete", "replace"])
def test_results_are_immutable(store, store_root, operation):
    run_order(store)
    seal(store, ORDER_B)
    with raw(store_root) as conn:
        require_result_tables(conn)
        conn.execute("PRAGMA foreign_keys = ON")  # as on the store's own connections
        assert_refused(lambda: insert_check(conn, ORDER_A, 1), "a check row with no verification row")
        insert_verification(conn, ORDER_A)
        insert_check(conn, ORDER_A, 1)
        before = result_rows(conn)

        writes = {
            "update": {
                "verifications": lambda: conn.execute("UPDATE verifications SET outcome = 'partial'"),
                "verification_checks": lambda: conn.execute("UPDATE verification_checks SET kind = 'pr'"),
            },
            "delete": {
                "verifications": lambda: conn.execute("DELETE FROM verifications"),
                "verification_checks": lambda: conn.execute("DELETE FROM verification_checks"),
            },
            "replace": {
                "verifications": lambda: conn.execute(
                    "INSERT OR REPLACE INTO verifications SELECT * FROM verifications"
                ),
                "verification_checks": lambda: insert_check(conn, ORDER_A, 1, verb="INSERT OR REPLACE"),
            },
        }
        for table, write in writes[operation].items():
            assert_refused(write, f"a {operation} of a stored {table} row", "STORE_IMMUTABLE")
        assert result_rows(conn) == before, "a refused write must leave the results unchanged"

        # ORDER_B is only sealed; its verification exists, so nothing but its status can refuse.
        insert_verification(conn, ORDER_B)
        assert_refused(
            lambda: insert_check(conn, ORDER_B, 1), "a check row for an order that is not running"
        )


@pytest.mark.parametrize("status, other", [("delivered", "partial"), ("partial", "delivered")])
def test_verdict_status_needs_a_matching_verification(store, store_root, status, other):
    run_order(store)
    seal(store, ORDER_B)
    with raw(store_root) as conn:

        def set_status(value):
            conn.execute(
                "UPDATE orders SET status = ?, version = version + 1 WHERE order_id = ?", (value, ORDER_A)
            )

        assert_refused(
            lambda: set_status(status),
            f"an update to {status} with no verification row",
            "STORE_IMMUTABLE",
        )
        require_result_tables(conn)
        insert_verification(conn, ORDER_B, status)
        assert_refused(
            lambda: set_status(status),
            f"an update to {status} backed only by another order's verification",
            "STORE_IMMUTABLE",
        )
        insert_verification(conn, ORDER_A, status)
        assert_refused(
            lambda: set_status(other),
            f"an update to {other} when the verification outcome is {status}",
            "STORE_IMMUTABLE",
        )
        set_status(status)
        stored = conn.execute("SELECT status FROM orders WHERE order_id = ?", (ORDER_A,)).fetchone()[0]
        assert stored == status, f"an update to {status} with a matching verification must be accepted"


# -- the verify claim (FR-009) -------------------------------------------------------------

CLAIM_AT = datetime(2026, 1, 1, 13, 5, tzinfo=UTC)  # unlike every time the orders carry


def holder(token, pid=4321, started_at=777):
    return {"token": token, "pid": pid, "started_at": started_at}


def require_operations(store, *names):
    missing = [name for name in names if not hasattr(store, name)]
    assert not missing, f"the store cannot hold a verify claim: it has no {missing}"


def move_order(store, order_id, type_, to_status):
    order = store.read_order(order_id)
    store.commit(
        order_id,
        {**order, "status": to_status},
        event(type_, order["status"], to_status, actor="core"),
        order["version"],
    )


def finished_order(store, order_id):
    """A ``running`` order whose run is recorded as finished: the one a verify may claim."""
    run_order(store, order_id)
    move_order(store, order_id, "run_finished", "running")


def refusal_code(claim, what):
    try:
        claim()
    except FactoryError as refusal:
        return refusal.code
    pytest.fail(f"the store gave a verify claim to {what}")


def test_claim_requires_running_finished_unverified(store, store_root):
    require_operations(store, "claim_verification", "read_claim")
    (
        draft,
        sealed,
        launching,
        unfinished,
        failed,
        cancelled,
        verified,
        ready,
        unknown,
    ) = (f"ord_{n:016x}" for n in range(1, 10))
    store.create_order(record(draft), event())
    seal(store, sealed)
    seal(store, launching)
    dispatch(store, launching)
    run_order(store, unfinished)
    for order_id, status in ((failed, "failed"), (cancelled, "cancelled")):
        finished_order(store, order_id)
        move_order(store, order_id, status, status)
    finished_order(store, verified)
    with raw(store_root) as conn:
        insert_verification(conn, verified)
    finished_order(store, ready)

    refused = {
        draft: "a draft order",
        sealed: "a sealed order",
        launching: "a launching order",
        unfinished: "a running order with no run_finished",
        failed: "a failed order, though its run finished",
        cancelled: "a cancelled order, though its run finished",
        verified: "a running order that already has a verification",
    }
    for order_id, what in refused.items():
        code = refusal_code(
            lambda: store.claim_verification(
                order_id, holder("t-refused"), CLAIM_AT, dead=False
            ),
            what,
        )
        assert code == ReasonCode.INVALID_TRANSITION, f"{what} was refused with {code}"
        assert store.read_claim(order_id) is None, (
            f"the refusal of {what} left a claim behind"
        )

    code = refusal_code(
        lambda: store.claim_verification(
            unknown, holder("t-unknown"), CLAIM_AT, dead=False
        ),
        "an order that does not exist",
    )
    assert code == ReasonCode.ORDER_NOT_FOUND, (
        f"an unknown order id was refused with {code}"
    )

    assert store.read_claim(ready) is None, "an order nobody claimed must have no claim"
    store.claim_verification(ready, holder("t-ready"), CLAIM_AT, dead=False)
    claim = store.read_claim(ready)
    assert claim is not None, "claiming a finished running order must store a claim"
    stored = (claim["token"], claim["holder_pid"], claim["holder_started_at"])
    assert stored == ("t-ready", 4321, 777), (
        "the claim must record the token and holder given"
    )
    claimed_at = datetime.fromisoformat(claim["claimed_at"])
    assert claimed_at == CLAIM_AT, (
        "the claim must record the time the caller passed as now"
    )
    group = (claim["command_pgid"], claim["command_started_at"])
    assert group == (None, None), (
        "a new claim has no command group before a command runs"
    )


def test_claim_in_progress_and_takeover(store):
    require_operations(store, "claim_verification", "read_claim")
    finished_order(store, ORDER_A)
    store.claim_verification(ORDER_A, holder("token-first"), CLAIM_AT, dead=False)
    read = store.read_claim(ORDER_A)  # the row both later claimants judge

    def claim(token, pid, dead, dead_token):
        store.claim_verification(
            ORDER_A,
            holder(token, pid=pid, started_at=pid + 1),
            CLAIM_AT.replace(minute=pid % 60),
            dead=dead,
            dead_token=dead_token,
        )

    for dead_token in (None, read["token"]):
        code = refusal_code(
            lambda: claim("token-early", 1111, False, dead_token),
            "a second claimant that did not find the holder dead",
        )
        assert code == ReasonCode.VERIFY_IN_PROGRESS, (
            f"a claim over a live one was refused with {code}"
        )
        assert store.read_claim(ORDER_A) == read, (
            "a refused claimant must leave the claim as it was"
        )

    claim("token-second", 2222, True, read["token"])
    taken = store.read_claim(ORDER_A)
    stored = (taken["token"], taken["holder_pid"], taken["holder_started_at"])
    assert stored == ("token-second", 2222, 2223), (
        "a dead claim whose token still matches must be replaced by the new holder"
    )
    assert datetime.fromisoformat(taken["claimed_at"]) == CLAIM_AT.replace(minute=2), (
        "a takeover must record its own claim time"
    )

    code = refusal_code(
        lambda: claim("token-late", 3333, True, read["token"]),
        "a claimant whose dead row was already replaced",
    )
    assert code == ReasonCode.VERIFY_IN_PROGRESS, (
        f"a takeover of a changed row was refused with {code}"
    )
    assert store.read_claim(ORDER_A) == taken, (
        "dead=True for a row that changed since the read must not replace the claim"
    )


def test_claim_group_and_release_by_token(store):
    require_operations(
        store,
        "claim_verification",
        "read_claim",
        "record_command_group",
        "release_claim",
    )
    finished_order(store, ORDER_A)
    finished_order(store, ORDER_B)
    store.claim_verification(ORDER_A, holder("token-a"), CLAIM_AT, dead=False)
    store.claim_verification(ORDER_B, holder("token-b", pid=8765), CLAIM_AT, dead=False)
    first, other = store.read_claim(ORDER_A), store.read_claim(ORDER_B)

    store.record_command_group(ORDER_A, "token-b", 5555, 888)
    assert store.read_claim(ORDER_A) == first, (
        "another token must not set the command group"
    )
    assert store.read_claim(ORDER_B) == other, (
        "a token must not reach another order's claim"
    )

    store.record_command_group(ORDER_A, "token-a", 5555, 888)
    claim = store.read_claim(ORDER_A)
    group = (claim["command_pgid"], claim["command_started_at"])
    assert group == (5555, 888), "the claim's own token must set its command group"
    for column in ("token", "holder_pid", "holder_started_at", "claimed_at"):
        assert claim[column] == first[column], (
            f"recording a command group changed {column}"
        )
    assert store.read_claim(ORDER_B) == other, (
        "a command group belongs to one claim only"
    )

    store.release_claim(ORDER_A, "token-b")
    assert store.read_claim(ORDER_A) == claim, (
        "another token must not release the claim"
    )
    assert store.read_claim(ORDER_B) == other, (
        "a release must not reach another order's claim"
    )

    store.release_claim(ORDER_A, "token-a")
    assert store.read_claim(ORDER_A) is None, "the claim's own token must release it"
    assert store.read_claim(ORDER_B) == other, (
        "a release must delete one order's claim only"
    )


# -- the verification commit (FR-008, FR-009, SC-003) --------------------------------------

STARTED = "2026-01-01T13:05:00+00:00"
FINISHED = "2026-01-01T13:09:00+00:00"
HEAD_SHA = "c" * 40
CHECK_COLUMNS = (
    "seq", "kind", "ref", "outcome", "reason", "exit_code", "duration_ms", "found", "needed",
)
CHECK_ROWS = (
    (1, "branch", None, "pass", None, None, None, None, None),
    (2, "commits", None, "pass", None, None, None, 3, 1),
    (3, "verify", "0", "fail", "wrong_exit_code", 2, 41, None, None),
    (4, "task", "T001", "fail", "task_unchecked", None, None, None, None),
    (5, "report", None, "fail", "report_missing", None, None, None, None),
    (6, "pr", None, "skipped", "pr_optional", None, None, None, None),
)
ALL_TABLES = (*TABLES, *RESULT_TABLES, "verify_claims")


def require_verification_commit():
    parameter = inspect.signature(SqliteStore.commit).parameters.get("verification")
    assert parameter is not None and parameter.kind is inspect.Parameter.KEYWORD_ONLY, (
        "the store cannot commit a verification: commit has no keyword-only `verification=`"
    )


def verification(token):
    """What a verify hands ``commit``: the results, and the token of the claim it holds."""
    return {
        "token": token,
        "request_hash": HASH,
        "head_sha": HEAD_SHA,
        "outcome": "partial",
        "started_at": STARTED,
        "finished_at": FINISHED,
        "checks": [dict(zip(CHECK_COLUMNS, row, strict=True)) for row in CHECK_ROWS],
    }


def commit_verdict(
    store, *, token="token-holder", type_="partial", to_status="partial", behind=0
):
    order = store.read_order(ORDER_A)
    return store.commit(
        ORDER_A,
        {**order, "status": to_status},
        event(type_, order["status"], to_status, actor="core"),
        order["version"] - behind,
        verification=verification(token),
    )


def claimed_order(store):
    finished_order(store, ORDER_A)
    store.claim_verification(ORDER_A, holder("token-holder"), CLAIM_AT, dead=False)


def everything(root):
    with raw(root) as conn:
        return {t: conn.execute(f"SELECT * FROM {t} ORDER BY 1, 2").fetchall() for t in ALL_TABLES}


def commit_and_die_at(root, kill_at, log):
    """Child target: commit the verdict, dying as a power cut would at ``kill_at``.

    ``kill_at`` is a store fault point, or the number of the SQL statement of the commit about
    to run (1 is the first), or None to run to the end. Every statement reached is logged.
    """
    armed = []
    reached = []

    def die_if(point):
        if armed and point == kill_at:
            os._exit(CRASH_EXIT_CODE)

    def trace(sql):
        if not armed:
            return
        reached.append(sql)
        with open(log, "a") as out:  # closed, so flushed, before any exit
            out.write(" ".join(sql.split()) + "\n")
        die_if(len(reached))

    connect = sqlite3.connect

    def traced_connect(*args, **kwargs):
        conn = connect(*args, **kwargs)
        conn.set_trace_callback(trace)
        return conn

    sqlite3.connect = traced_connect  # this child process only
    with SqliteStore(root, fault=die_if) as store:
        armed.append(True)
        commit_verdict(store)
        armed.clear()


def run_commit_child(root, kill_at, log):
    child = multiprocessing.get_context("spawn").Process(
        target=commit_and_die_at, args=(root, kill_at, log)
    )
    child.start()
    child.join(60)
    if child.is_alive():
        child.kill()
        child.join()
        pytest.fail(f"the commit child did not finish within 60s (kill at {kill_at})")
    return child.exitcode


def assert_whole_verdict(before, after):
    """``after`` is ``before`` plus the entire verification commit, and nothing else."""
    assert after["verifications"] == [
        (ORDER_A, HASH, HEAD_SHA, "partial", STARTED, FINISHED)
    ], "the commit must write the one verification row it was given"
    assert after["verification_checks"] == [(ORDER_A, *row) for row in CHECK_ROWS], (
        "the commit must write every check row, with every column"
    )
    assert after["verify_claims"] == [], "the commit must remove the claim"

    old_status, old_version = before["status"]
    assert old_status == "running", "the order must start running"
    assert after["status"] == ("partial", old_version + 1), (
        "the commit must move the order to partial, one version on"
    )
    assert after["events"][: len(before["events"])] == before["events"], (
        "the commit must not change the history"
    )
    added = after["events"][len(before["events"]) :]
    assert len(added) == 1, f"the commit must write exactly one event, wrote {len(added)}"
    for table in ("requests", "approvals", "attempts", "responses"):
        assert after[table] == before[table], f"the verification commit changed {table}"


def verdict_state(root):
    """Every row of the store, plus the order's status and version by name."""
    state = everything(root)
    with raw(root) as conn:
        state["status"] = conn.execute(
            "SELECT status, version FROM orders WHERE order_id = ?", (ORDER_A,)
        ).fetchone()
    return state


def test_verification_commit_is_atomic(tmp_path):
    require_verification_commit()
    template = tmp_path / "template"
    with SqliteStore(template) as store:
        claimed_order(store)
    before = verdict_state(template)

    # Uninterrupted: the whole commit, and the list of the statements a kill can land on.
    done = tmp_path / "done"
    shutil.copytree(template, done)
    log = tmp_path / "statements"
    code = run_commit_child(done, None, log)
    assert code == 0, f"the verification commit failed in the child, exit code {code}"
    after = verdict_state(done)
    assert_whole_verdict(before, after)
    with SqliteStore(done) as store:
        written = store.read_events(ORDER_A)[-1]
    fields = ("type", "actor", "reason", "from_status", "to_status")
    assert tuple(written[f] for f in fields) == ("partial", "core", None, "running", "partial"), (
        f"the one event must record the verdict, got {written}"
    )

    statements = log.read_text().splitlines()
    assert any(s.upper().startswith("COMMIT") for s in statements), (
        f"the kill points do not reach the end of the transaction: {statements}"
    )
    outcomes = set()
    for kill_at in [*range(1, len(statements) + 1), "commit:before", "commit:after"]:
        root = tmp_path / f"killed-{kill_at}".replace(":", "-")
        shutil.copytree(template, root)
        code = run_commit_child(root, kill_at, tmp_path / f"log-{kill_at}".replace(":", "-"))
        where = kill_at if isinstance(kill_at, str) else f"statement {statements[kill_at - 1]!r}"
        assert code == CRASH_EXIT_CODE, f"the child did not die at {where}, exit code {code}"
        with SqliteStore(root) as store:  # reopened: recovery runs here
            state = verdict_state(root)
            assert state in (before, after), (
                f"a kill at {where} left neither the old state nor the whole new one: {state}"
            )
            if state == before:
                # SC-003: the one dead claim left on a running order can be taken over.
                store.claim_verification(
                    ORDER_A, holder("token-next"), CLAIM_AT, dead=True, dead_token="token-holder"
                )
                assert store.read_claim(ORDER_A)["token"] == "token-next", (
                    f"after a kill at {where} the next verify could not take the claim over"
                )
        outcomes.add("old" if state == before else "new")
    assert outcomes == {"old", "new"}, f"the kills must fall on both sides of the commit: {outcomes}"


def take_over(store, root):
    store.claim_verification(
        ORDER_A, holder("token-other"), CLAIM_AT, dead=True, dead_token="token-holder"
    )


def release(store, root):
    store.release_claim(ORDER_A, "token-holder")


def cancel(store, root):
    move_order(store, ORDER_A, "cancelled", "cancelled")  # the claim stays behind


def verify_elsewhere(store, root):
    with raw(root) as conn:
        insert_verification(conn, ORDER_A, "partial")


def nothing(store, root):
    pass


IMMUTABLE = ReasonCode.STORE_IMMUTABLE


@pytest.mark.parametrize(
    "arrange, commit_args, refusal, what",
    [
        pytest.param(
            nothing, {"type_": "run_finished"}, IMMUTABLE,
            "an event that is neither delivered nor partial", id="event-not-a-verdict",
        ),
        pytest.param(
            nothing, {"to_status": "failed"}, IMMUTABLE,
            "a change from running to failed", id="running-to-failed",
        ),
        pytest.param(
            nothing, {"to_status": "running"}, IMMUTABLE,
            "an order left running", id="running-to-running",
        ),
        pytest.param(
            cancel, {}, IMMUTABLE,
            "a change from cancelled to partial", id="cancelled-to-partial",
        ),
        pytest.param(
            nothing, {"behind": 1}, StoreConflict, "a stale version", id="stale-version",
        ),
        pytest.param(
            take_over, {}, StoreConflict,
            "a token whose claim was taken over", id="claim-taken-over",
        ),
        pytest.param(
            release, {}, StoreConflict,
            "a token whose claim was released", id="claim-released",
        ),
        pytest.param(
            verify_elsewhere, {}, StoreConflict,
            "an order that already has a verification", id="verification-exists",
        ),
    ],
)
def test_verification_commit_refusals_and_fence(
    store, store_root, arrange, commit_args, refusal, what
):
    require_verification_commit()
    claimed_order(store)
    arrange(store, store_root)
    before = everything(store_root)

    try:
        commit_verdict(store, **commit_args)
    except (FactoryError, StoreConflict) as exc:
        raised = exc
    else:
        pytest.fail(f"the store committed a verification for {what}")

    if refusal is StoreConflict:
        assert isinstance(raised, StoreConflict), (
            f"{what} must raise StoreConflict, raised {raised!r}"
        )
    else:
        assert isinstance(raised, FactoryError) and raised.code == refusal, (
            f"{what} must be refused with {refusal}, raised {raised!r}"
        )
    assert everything(store_root) == before, f"the refusal of {what} must change no row"


# -- reading results, and the store's questions (FR-012, FR-013, SC-009) -------------------


def require_reads(*names):
    missing = [name for name in names if not hasattr(SqliteStore, name)]
    assert not missing, f"the store cannot answer from its verification tables: it has no {missing}"


def check_dicts(rows):
    return [dict(zip(CHECK_COLUMNS, row, strict=True)) for row in rows]


def commit_results(store, order_id, outcome, rows):
    """Verify a new order through the store's public operations, storing ``rows`` as its checks."""
    finished_order(store, order_id)
    token = f"token-{order_id}"
    store.claim_verification(order_id, holder(token), CLAIM_AT, dead=False)
    order = store.read_order(order_id)
    store.commit(
        order_id,
        {**order, "status": outcome},
        event(outcome, "running", outcome, actor="core"),
        order["version"],
        verification={**verification(token), "outcome": outcome, "checks": check_dicts(rows)},
    )


def test_read_verification(store):
    require_reads("read_verification")
    verified, other, unverified, unknown = (f"ord_{n:016x}" for n in range(1, 5))
    # handed over last seq first, so the order read back is the store's doing
    commit_results(store, verified, "partial", CHECK_ROWS[::-1])
    commit_results(
        store, other, "delivered", [(1, "branch", None, "pass", None, None, None, None, None)]
    )
    finished_order(store, unverified)

    read = store.read_verification(verified)
    assert read is not None, "a verified order must read back its verification"
    fixed = {name: read[name] for name in ("outcome", "head_sha", "started_at", "finished_at")}
    assert fixed == {
        "outcome": "partial",
        "head_sha": HEAD_SHA,
        "started_at": STARTED,
        "finished_at": FINISHED,
    }, "the verification must read back as it was stored"
    assert read["checks"] == check_dicts(CHECK_ROWS), (
        "the checks must be this order's own, in seq order, each with the fixed fields only"
    )

    assert store.read_verification(unverified) is None, (
        "an order with no verification must read as None, not as a refusal"
    )
    try:
        store.read_verification(unknown)
    except FactoryError as refusal:
        assert refusal.code == ReasonCode.ORDER_NOT_FOUND, (
            f"an unknown order id was refused with {refusal.code}"
        )
    else:
        pytest.fail("reading the verification of an unknown order id must be refused")


def test_outcome_and_failed_check_questions(store):
    require_reads("count_by_verification_outcome", "failed_checks_by_kind_reason")
    assert store.count_by_verification_outcome() == {"delivered": 0, "partial": 0}, (
        "both outcomes must be present, at zero, when nothing is verified"
    )
    assert store.failed_checks_by_kind_reason() == [], "an empty store has no failed check"

    first, second, third = (f"ord_{n:016x}" for n in range(1, 4))
    clean = [
        (1, "branch", None, "pass", None, None, None, None, None),
        (2, "pr", None, "skipped", "pr_optional", None, None, None, None),
    ]
    commit_results(store, first, "delivered", clean)
    commit_results(store, second, "delivered", clean)
    commit_results(
        store,
        third,
        "partial",
        [
            (1, "branch", None, "pass", None, None, None, None, None),
            (2, "commits", None, "fail", "too_few_commits", None, None, 0, 1),
            (3, "verify", "0", "not_evaluated", "commits_failed", None, None, None, None),
            (4, "verify", "1", "not_evaluated", "commits_failed", None, None, None, None),
            (5, "task", "T002", "fail", "task_unchecked", None, None, None, None),
            (6, "task", "T001", "fail", "task_absent", None, None, None, None),
            (7, "pr", None, "not_evaluated", "no_git_host", None, None, None, None),
        ],
    )

    assert store.count_by_verification_outcome() == {"delivered": 2, "partial": 1}, (
        "orders must be counted by the outcome of their verification"
    )
    assert store.failed_checks_by_kind_reason() == [
        {"kind": "commits", "reason": "too_few_commits", "count": 1},
        {"kind": "pr", "reason": "no_git_host", "count": 1},
        {"kind": "task", "reason": "task_absent", "count": 1},
        {"kind": "task", "reason": "task_unchecked", "count": 1},
        {"kind": "verify", "reason": "commits_failed", "count": 2},
    ], "only fail and not_evaluated checks count (no pass, no skipped), sorted by kind and reason"


def test_audit_questions_find_bad_rows(store, store_root):
    require_reads("delivered_without_clean_verification", "verification_hash_mismatches")
    clean, partial, unverified, failing, unevaluated, mismatched, mismatched_partial = (
        f"ord_{n:016x}" for n in range(1, 8)
    )
    passed = (1, "branch", None, "pass", None, None, None, None, None)
    skipped = (2, "pr", None, "skipped", "pr_optional", None, None, None, None)
    failed = (2, "task", "T001", "fail", "task_unchecked", None, None, None, None)
    commit_results(store, clean, "delivered", [passed, skipped])
    commit_results(store, partial, "partial", [passed, failed])
    commit_results(store, mismatched, "delivered", [passed])
    commit_results(store, mismatched_partial, "partial", [passed, failed])

    assert store.delivered_without_clean_verification() == [], (
        "a skipped check, or a partial order's failed one, is no delivery without verification"
    )
    assert store.verification_hash_mismatches() == [], (
        "verifications that carry their order's request hash are no mismatch"
    )

    for order_id in (unverified, failing, unevaluated):
        finished_order(store, order_id)
    bad_checks = {
        failing: [("task", "fail", "task_unchecked"), ("report", "fail", "report_missing")],
        unevaluated: [("pr", "not_evaluated", "no_git_host")],
    }
    with raw(store_root) as conn:

        def mark_delivered(order_id):
            conn.execute(
                "UPDATE orders SET status = 'delivered', version = version + 1 WHERE order_id = ?",
                (order_id,),
            )

        trigger = drop_trigger(conn, "orders_verdict_needs_verification")
        mark_delivered(unverified)
        conn.execute(trigger)

        for order_id, checks in bad_checks.items():
            insert_verification(conn, order_id)
            for seq, (kind, outcome, reason) in enumerate(checks, start=1):
                conn.execute(
                    "INSERT INTO verification_checks (order_id, seq, kind, outcome, reason)"
                    " VALUES (?, ?, ?, ?, ?)",
                    (order_id, seq, kind, outcome, reason),
                )
            mark_delivered(order_id)

        trigger = drop_trigger(conn, "verifications_no_update")
        conn.execute(
            "UPDATE verifications SET request_hash = ? WHERE order_id IN (?, ?)",
            ("sha256:" + "cd" * 32, mismatched, mismatched_partial),
        )
        conn.execute(trigger)

    assert store.delivered_without_clean_verification() == [unverified, failing, unevaluated], (
        "each delivered order with no verification, a failed check or an unevaluated one"
        " must be listed once, sorted"
    )
    assert store.verification_hash_mismatches() == [mismatched, mismatched_partial], (
        "each verification whose request hash is not its order's must be listed, sorted"
    )

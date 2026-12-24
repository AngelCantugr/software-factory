"""verify_order (006 FR-001, FR-015, FR-016): the refusals, none of which looks or stores anything.

Expected codes are written out from spec.md FR-001 and FR-016. States are reached through the public
operations; ``closed`` has no operation yet, so its event is committed through the store.
"""

import copy
import os
import subprocess
import threading
import time
import traceback
import uuid

import pytest

from software_factory.core import OrderCore
from software_factory.errors import FactoryError, ReasonCode
from software_factory.runner import Outputs, Poll
from software_factory.sqlite_store import SqliteStore
from software_factory.verifier import CommandResult, VerifyLimits
from software_factory.verifiers.local_git import LocalGitVerifier
from tests.fakes.runner import FakeRunner
from tests.fakes.verifier import FakeVerifier, PassthroughConfinement
from tests.support import raw_db
from tests.support.seed import seed_commit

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
UNKNOWN_ID = "ord_" + "f" * 16
HANDLE = "run-handle-1"
STORED_TABLES = (*raw_db.TABLES, "verifications", "verification_checks", "verify_claims")


def _create(core, runner):
    return core.create_order("operator", dict(FIELDS))


def _sealed(core, runner):
    order_id = _create(core, runner)
    core.seal_order("operator", order_id)
    return order_id


def _dispatch(core, order_id):
    sealed_hash = core.seal_order("operator", order_id)
    core.dispatch("operator", order_id, {"request_hash": sealed_hash, "source": "operator_signal"})


def _running(core, runner):
    runner.launch_returns(HANDLE)
    order_id = _create(core, runner)
    _dispatch(core, order_id)
    return order_id


def _launching(core, runner):
    order_id = _create(core, runner)
    runner.raise_on_launch(RuntimeError("boom"))
    with pytest.raises(FactoryError):
        _dispatch(core, order_id)
    return order_id


def _finished(core, runner):
    order_id = _running(core, runner)
    runner.poll_returns(Poll("finished", None))
    runner.collect_returns(Outputs("factory/x", None))
    core.observe_order("core", order_id)
    return order_id


def _failed(core, runner):
    order_id = _running(core, runner)
    runner.poll_returns(Poll("failed", None))
    core.observe_order("core", order_id)
    return order_id


def _cancelled(core, runner):
    order_id = _sealed(core, runner)
    core.cancel_order("operator", order_id)
    return order_id


def _closed(core, runner):
    order_id = _cancelled(core, runner)
    store = core._store
    order = store.read_order(order_id)
    event = {"type": "closed", "actor": "operator", "from_status": "cancelled", "to_status": "closed"}
    seed_commit(store, order_id, {**order, "status": "closed"}, event)
    return order_id


def _unknown(core, runner):
    return UNKNOWN_ID


def _stored(store_root):
    """Every row of every table, verification and claim tables included."""
    with raw_db.raw(store_root) as conn:
        return {t: conn.execute(f"SELECT * FROM {t} ORDER BY 1, 2").fetchall() for t in STORED_TABLES}


# (build the order, expected status, actor, whether a verifier is configured, expected refusal)
_REFUSALS = {
    # A finished order is the one a missing actor check would go on to verify.
    "actor-model": (_finished, "running", "model", True, ReasonCode.INVALID_ACTOR),
    "actor-none": (_finished, "running", None, True, ReasonCode.INVALID_ACTOR),
    "actor-unknown-string": (_finished, "running", "admin", True, ReasonCode.INVALID_ACTOR),
    "actor-before-existence": (_unknown, None, "model", True, ReasonCode.INVALID_ACTOR),
    "unknown-id": (_unknown, None, "core", True, ReasonCode.ORDER_NOT_FOUND),
    "draft": (_create, "draft", "core", True, ReasonCode.INVALID_TRANSITION),
    "sealed": (_sealed, "sealed", "operator", True, ReasonCode.INVALID_TRANSITION),
    "launching": (_launching, "launching", "core", True, ReasonCode.INVALID_TRANSITION),
    "running-not-finished": (_running, "running", "core", True, ReasonCode.INVALID_TRANSITION),
    "failed": (_failed, "failed", "core", True, ReasonCode.INVALID_TRANSITION),
    "cancelled": (_cancelled, "cancelled", "core", True, ReasonCode.INVALID_TRANSITION),
    "closed": (_closed, "closed", "core", True, ReasonCode.INVALID_TRANSITION),
    "status-before-outputs": (_create, "draft", "core", False, ReasonCode.INVALID_TRANSITION),
    "no-verifier": (_finished, "running", "core", False, ReasonCode.OUTPUTS_UNAVAILABLE),
}


@pytest.mark.parametrize(
    ("build", "status", "actor", "has_verifier", "expected"),
    list(_REFUSALS.values()),
    ids=list(_REFUSALS),
)
def test_refusals_store_nothing(
    tmp_path, store_root, fixed_clock, fixed_ids, build, status, actor, has_verifier, expected
) -> None:
    runner = FakeRunner(tmp_path / "runner-calls.jsonl")
    setup = OrderCore(store_root, {"stub": runner}, clock=fixed_clock, ids=fixed_ids)
    order_id = build(setup, runner)
    store = SqliteStore(store_root)
    if status is not None:
        order = store.read_order(order_id)
        assert order["status"] == status, f"setup: expected a {status} order"
    if build is _finished:
        types = [event["type"] for event in store.read_events(order_id)]
        assert "run_finished" in types, "setup: the run must be recorded finished"

    assert callable(getattr(OrderCore, "verify_order", None)), (
        f"OrderCore.verify_order(actor, order_id) must exist and refuse with {expected} (006 FR-001)"
    )
    verifier = FakeVerifier(tmp_path / "verifier-calls.jsonl")
    options = {"verifier": verifier} if has_verifier else {}
    core = OrderCore(store_root, {"stub": runner}, clock=fixed_clock, ids=fixed_ids, **options)

    stored_before = _stored(store_root)
    collects_before = runner.collect_count(order_id)
    try:
        returned = core.verify_order(actor, order_id)
    except FactoryError as refusal:
        assert refusal.code is expected, f"verify_order must be refused {expected}, got {refusal.code} (FR-001)"
    else:
        pytest.fail(f"verify_order must be refused {expected}, returned {returned!r} (FR-001)")

    assert runner.collect_count(order_id) == collects_before, "a refused verify makes 0 collect calls (FR-001)"
    assert verifier.run_commands_count(order_id) == 0, "a refused verify runs 0 commands (FR-001)"
    assert _stored(store_root) == stored_before, "a refused verify stores nothing (FR-001, FR-015)"


# The verdict (006 FR-001, FR-002, FR-005, FR-008). Expected rows are written out from spec.md
# FR-004 and Story 1; the repository facts are scripted on the fake port.

BRANCH = "factory/x"
TIP = "c" * 40
STALE_TIP = "a" * 40
DURATION_MS = 7
PREDICATE = {**FIELDS["deliverable_predicate"], "tasks": ["T1", "T2"]}


class _HookedRunner(FakeRunner):
    """A ``FakeRunner`` that can change the repository the moment ``collect`` is called."""

    on_collect = None

    def collect(self, order_id, handle, launch_description):
        outputs = super().collect(order_id, handle, launch_description)
        if self.on_collect is not None:
            self.on_collect()
        return outputs


class _World:
    """One store holding one finished run whose work meets ``PREDICATE``, unless a test says not."""

    def __init__(self, root, clock, ids):
        root.mkdir(parents=True)
        self.store_root = root / "store"
        self.runner_log = root / "runner-calls.jsonl"
        self.runner = _HookedRunner(self.runner_log)
        self.verifier = FakeVerifier(root / "verifier-calls.jsonl")
        self.clock = clock
        self.ids = ids
        self.core = self.new_core(self.runner)
        self.store = SqliteStore(self.store_root)

        self.runner.launch_returns(HANDLE)
        fields = {**FIELDS, "deliverable_predicate": PREDICATE}
        self.order_id = self.core.create_order("operator", fields)
        _dispatch(self.core, self.order_id)
        self.runner.poll_returns(Poll("finished", None))
        self.runner.collect_returns(Outputs(BRANCH, str(root / "checkout")))
        self.core.observe_order("core", self.order_id)
        types = [event["type"] for event in self.store.read_events(self.order_id)]
        assert "run_finished" in types, "setup: the run must be recorded finished"

        repo, base = FIELDS["repo"], FIELDS["base_sha"]
        answer = self.verifier.answer
        answer("head", (repo, BRANCH), TIP)
        answer("is_ancestor", (repo, base, TIP), True)
        answer("count_commits", (repo, base, TIP), 2)
        for path in ("tasks.md", "report.md"):
            answer("file_kind", (repo, TIP, path), "file")
            answer("file_size", (repo, TIP, path), 64)
        answer("read_file", (repo, TIP, "tasks.md"), "- [x] T1 one\n- [x] T2 two\n")
        answer("run_commands", (self.order_id,), [CommandResult("ran", 0, DURATION_MS)])

    def new_core(self, runner):
        return OrderCore(
            self.store_root,
            {"stub": runner},
            clock=self.clock,
            ids=self.ids,
            verifier=self.verifier,
        )

    def status(self):
        return self.store.read_order(self.order_id)["status"]

    def verdict_events(self):
        return [
            (e["type"], e["actor"], e["reason"], e["from_status"], e["to_status"])
            for e in self.store.read_events(self.order_id)
            if e["type"] in ("delivered", "partial")
        ]

    def commands_run(self):
        return self.verifier.run_commands_count(self.order_id)

    def runner_calls(self):
        return self.runner_log.read_text(encoding="utf-8").splitlines()


def _verify(world, actor="core", core=None):
    """``verify_order``, with any raise reported as the missing verdict rather than an error."""
    try:
        return (core or world.core).verify_order(actor, world.order_id)
    except Exception as exc:
        pytest.fail(
            "verify_order must return the verification result of a finished run "
            f"(006 FR-001, FR-002, FR-008), raised {type(exc).__name__}: {exc}"
        )


def _rows(checks):
    return [(c["seq"], c["kind"], c["ref"], c["outcome"], c["reason"]) for c in checks]


def _expected_rows(**changed):
    """The 8 rows of ``PREDICATE`` on a run that meets it, with the named rows replaced."""
    rows = {
        "branch": ("branch", None, "pass", None),
        "commits": ("commits", None, "pass", None),
        "verify": ("verify", "0", "pass", None),
        "t1": ("task", "T1", "pass", None),
        "t2": ("task", "T2", "pass", None),
        "report": ("report", None, "pass", None),
        "pr": ("pr", None, "skipped", "pr_optional"),
        # 008 FR-001: the appended row; the fake port reports no changed path.
        "scope": ("scope", None, "pass", None),
    }
    for name, verdict in changed.items():
        rows[name] = (*rows[name][:2], *verdict)
    return [(seq, *row) for seq, row in enumerate(rows.values(), start=1)]


def _assert_verdict(world, result, outcome, actor, head_sha, rows):
    """The result, the stored verification, the status and the one event all say the same."""
    assert result["order_id"] == world.order_id
    assert result["status"] == outcome, (
        f"expected {outcome}, got {result['status']} (FR-008)"
    )
    assert world.status() == outcome, "the order's status change is committed (FR-008)"
    stored = world.store.read_verification(world.order_id)
    assert stored is not None, "the verification and its check rows are stored (FR-008)"
    for source, verification in (("result", result["verification"]), ("store", stored)):
        assert verification["outcome"] == outcome, f"{source} outcome (FR-008)"
        assert verification["head_sha"] == head_sha, (
            f"{source} head_sha must be the branch tip after collect (FR-002)"
        )
        assert _rows(verification["checks"]) == rows, f"{source} check rows (Story 1)"
    assert world.verdict_events() == [(outcome, actor, None, "running", outcome)], (
        f"exactly one {outcome} event, reason null, actor as called (FR-008)"
    )
    assert world.store.delivered_without_clean_verification() == [], (
        "no order is delivered with a fail or not_evaluated check (SC-001)"
    )
    return stored


def test_story_one_scenarios(tmp_path, fixed_clock, fixed_ids) -> None:
    repo, base = FIELDS["repo"], FIELDS["base_sha"]

    def world(name):
        return _World(tmp_path / name, fixed_clock, fixed_ids)

    # Scenario 1: every part is met. The branch moves while `collect` runs.
    met = world("met")
    met.verifier.answer("head", (repo, BRANCH), STALE_TIP)
    met.runner.on_collect = lambda: met.verifier.answer("head", (repo, BRANCH), TIP)
    collects_before = met.runner.collect_count(met.order_id)
    result = _verify(met, "operator")
    _assert_verdict(met, result, "delivered", "operator", TIP, _expected_rows())
    assert met.runner.collect_count(met.order_id) - collects_before == 1, (
        "verify_order calls collect exactly once (FR-002)"
    )
    assert met.commands_run() == 1, "the verify command is run"

    # Scenario 2: the verify command exits 1; every other row is still evaluated.
    failing = world("failing")
    failing.verifier.answer(
        "run_commands", (failing.order_id,), [CommandResult("ran", 1, DURATION_MS)]
    )
    result = _verify(failing)
    rows = _expected_rows(verify=("fail", "wrong_exit_code"))
    stored = _assert_verdict(failing, result, "partial", "core", TIP, rows)
    for verification in (result["verification"], stored):
        row = verification["checks"][2]
        assert (row["exit_code"], row["duration_ms"]) == (1, DURATION_MS), (
            "the verify row keeps the exit code and duration (Story 1 scenario 2)"
        )

    # Scenario 3: no commits past base, so no command is run.
    short = world("short")
    short.verifier.answer("count_commits", (repo, base, TIP), 0)
    result = _verify(short)
    rows = _expected_rows(
        commits=("fail", "too_few_commits"), verify=("not_evaluated", "commits_failed")
    )
    stored = _assert_verdict(short, result, "partial", "core", TIP, rows)
    for verification in (result["verification"], stored):
        row = verification["checks"][1]
        assert (row["found"], row["needed"]) == (0, 1), (
            "found 0, needed 1 (Story 1 scenario 3)"
        )
    assert short.commands_run() == 0, (
        "too few commits runs no command (Story 1 scenario 3)"
    )

    # The branch does not resolve: head_sha is NULL all the way through.
    gone = world("gone")
    gone.verifier.answer("head", (repo, BRANCH), None)
    result = _verify(gone)
    unseen = ("not_evaluated", "branch_failed")
    rows = _expected_rows(
        branch=("fail", "branch_missing"),
        commits=unseen,
        verify=unseen,
        t1=unseen,
        t2=unseen,
        report=unseen,
        scope=unseen,  # 008 FR-013: no branch, so no diff to judge
    )
    _assert_verdict(gone, result, "partial", "core", None, rows)
    assert gone.commands_run() == 0, "an unresolved branch runs no command"

    # A command's output can reach the core only as the text of a raised exception: the port's
    # result type carries none. First a read that raises on its own row, so a verdict is stored.
    marker = f"marker-{uuid.uuid4().hex}"
    noisy = world("noisy-read")
    noisy.verifier.answer("read_file", (repo, TIP, "tasks.md"), RuntimeError(marker))
    result = _verify(noisy)
    errored = ("fail", "check_error")
    _assert_verdict(
        noisy, result, "partial", "core", TIP, _expected_rows(t1=errored, t2=errored)
    )
    for source, text in (
        ("result", repr(result)),
        ("stored rows", repr(_stored(noisy.store_root))),
        ("events", repr(noisy.store.read_events(noisy.order_id))),
    ):
        assert marker not in text, (
            f"command output must not appear in the {source} (FR-007)"
        )

    # Then the command run itself raising with what the command printed.
    loud = world("noisy-command")
    loud.verifier.answer("run_commands", (loud.order_id,), RuntimeError(marker))
    try:
        returned = loud.core.verify_order("core", loud.order_id)
    except FactoryError as refusal:
        assert refusal.code is ReasonCode.OUTPUTS_UNAVAILABLE
        raised = "".join(traceback.format_exception(refusal))
    except Exception as exc:
        pytest.fail(f"a failed command run must be OUTPUTS_UNAVAILABLE, raised {exc!r}")
    else:
        pytest.fail(
            f"a failed command run must be OUTPUTS_UNAVAILABLE, returned {returned!r}"
        )
    assert marker not in raised, (
        "command output must not appear in exception text (FR-007)"
    )
    assert marker not in repr(_stored(loud.store_root)), (
        "command output must not be stored"
    )


def test_repeat_and_cancel_race(tmp_path, fixed_clock, fixed_ids) -> None:
    # A second call on a verified order (Story 3 scenario 1), delivered and partial alike.
    for outcome, exit_code in (("delivered", 0), ("partial", 1)):
        world = _World(tmp_path / outcome, fixed_clock, fixed_ids)
        world.verifier.answer(
            "run_commands",
            (world.order_id,),
            [CommandResult("ran", exit_code, DURATION_MS)],
        )
        first = _verify(world)
        assert first["status"] == outcome, f"setup: expected a {outcome} verdict"
        runner_calls = world.runner_calls()
        commands = world.commands_run()
        events = world.store.read_events(world.order_id)
        rows = _stored(world.store_root)

        second = _verify(world, "operator")

        assert second == first, "a second verify returns the stored result (FR-001)"
        assert world.runner_calls() == runner_calls, (
            "a second verify makes 0 runner calls (FR-001)"
        )
        assert world.commands_run() == commands, (
            "a second verify runs 0 commands (FR-001)"
        )
        assert world.store.read_events(world.order_id) == events, (
            "no new event (FR-001)"
        )
        assert _stored(world.store_root) == rows, (
            "a second verify writes nothing (FR-001)"
        )

    # The order is cancelled while its verify command is running (FR-008).
    world = _World(tmp_path / "cancelled", fixed_clock, fixed_ids)
    world.verifier.block_run_commands()
    outcome = {}

    def verify():
        try:
            outcome["returned"] = world.core.verify_order("core", world.order_id)
        except Exception as exc:
            outcome["raised"] = exc

    thread = threading.Thread(target=verify, daemon=True)
    thread.start()
    try:
        deadline = time.monotonic() + 10
        while (
            thread.is_alive()
            and not world.commands_run()
            and time.monotonic() < deadline
        ):
            time.sleep(0.01)
        assert world.commands_run() == 1, (
            f"verify_order must be running the verify command, got {outcome} (FR-002)"
        )
        world.new_core(world.runner).cancel_order("operator", world.order_id)
        after_cancel = _stored(world.store_root)
    finally:
        world.verifier.open_run_commands_gate()
        thread.join(10)

    assert not thread.is_alive(), "verify_order must return once its command ends"
    assert "returned" in outcome, (
        f"verify_order on a cancelled order must return, got {outcome}"
    )
    returned = outcome["returned"]
    assert returned == {
        "order_id": world.order_id,
        "status": "cancelled",
        "verification": None,
    }, "an order that moved returns its status and no verification (FR-008)"
    assert world.store.read_claim(world.order_id) is None, (
        "the claim is released (FR-001)"
    )
    after = _stored(world.store_root)
    assert after.pop("verify_claims") == [], "the claim is released (FR-001)"
    after_cancel.pop("verify_claims")
    assert after == after_cancel, (
        "an order cancelled while verifying writes nothing (FR-008)"
    )


@pytest.mark.parametrize(
    "cause", ["hash-mismatch", "collect-raises", "no-checkout", "run-commands-raises"]
)
def test_hash_and_outputs_refusals_release_the_claim(
    tmp_path, fixed_clock, fixed_ids, cause
) -> None:
    world = _World(tmp_path / "world", fixed_clock, fixed_ids)
    expected = ReasonCode.OUTPUTS_UNAVAILABLE
    if cause == "hash-mismatch":
        expected = ReasonCode.HASH_MISMATCH
        raw_db.edit_sealed_request(
            world.store_root, world.order_id, lambda body: {**body, "brief": "altered"}
        )
    elif cause == "collect-raises":
        world.runner.raise_on_collect(RuntimeError("collect failed"))
    elif cause == "no-checkout":
        world.runner.collect_returns(Outputs(BRANCH, None))
    else:
        world.verifier.answer(
            "run_commands", (world.order_id,), RuntimeError("no checkout")
        )
    rows = _stored(world.store_root)
    collects_before = world.runner.collect_count(world.order_id)

    try:
        returned = world.core.verify_order("core", world.order_id)
    except FactoryError as refusal:
        assert refusal.code is expected, (
            f"expected {expected}, got {refusal.code} (FR-001)"
        )
    except Exception as exc:
        pytest.fail(
            f"verify_order must be refused {expected} (006 FR-001), raised {exc!r}"
        )
    else:
        pytest.fail(
            f"verify_order must be refused {expected} (006 FR-001), returned {returned!r}"
        )

    assert world.store.read_claim(world.order_id) is None, (
        "the claim is released (FR-001)"
    )
    assert _stored(world.store_root) == rows, (
        "a refused verify stores nothing (FR-001, FR-005)"
    )
    assert world.status() == "running", (
        "the order stays running (Story 3 scenarios 3-4)"
    )
    if cause == "hash-mismatch":
        assert world.runner.collect_count(world.order_id) == collects_before, (
            "an altered request makes 0 collect calls (FR-001)"
        )
        assert world.commands_run() == 0, (
            "an altered request runs no command (Story 3 scenario 4)"
        )
        return

    # The cause goes away and a later call succeeds (Story 3 scenario 3, FR-005).
    healthy = _HookedRunner(world.runner_log)
    healthy.collect_returns(Outputs(BRANCH, str(tmp_path / "world" / "checkout")))
    world.verifier.answer(
        "run_commands", (world.order_id,), [CommandResult("ran", 0, DURATION_MS)]
    )
    result = _verify(world, core=world.new_core(healthy))
    assert result["status"] == "delivered", "a later call retries and succeeds (FR-005)"


# The read operation (006 FR-012). Every expected field and value is written out here.

NOW = "2026-01-01T12:00:00+00:00"
CHECK_FIELDS = (
    "seq",
    "kind",
    "ref",
    "outcome",
    "reason",
    "exit_code",
    "duration_ms",
    "found",
    "needed",
)


def _without_passing_counts(result):
    """``result`` less ``found``/``needed`` of the passing commits row, which no requirement fixes."""
    result = copy.deepcopy(result)
    commits = result["verification"]["checks"][1]
    for field in ("found", "needed"):
        assert field in commits, f"every check carries {field} (FR-012)"
        del commits[field]
    return result


def test_get_verification_fixed_fields(tmp_path, fixed_clock, fixed_ids) -> None:
    world = _World(tmp_path / "world", fixed_clock, fixed_ids)
    assert callable(getattr(OrderCore, "get_verification", None)), (
        "OrderCore.get_verification(actor, order_id) must exist and return the fixed fields (006 FR-012)"
    )

    def refused(actor, order_id, expected):
        with pytest.raises(FactoryError) as refusal:
            world.core.get_verification(actor, order_id)
        assert refusal.value.code is expected, (
            f"get_verification({actor!r}) must be refused {expected}, got {refusal.value.code} (FR-012)"
        )

    unverified = world.core.get_verification("core", world.order_id)
    assert unverified == {
        "order_id": world.order_id,
        "status": "running",
        "verification": None,
    }, "an order with no verification returns an empty result, not a refusal (FR-012)"

    verified = _verify(world, "operator")

    rows = [
        (1, "branch", None, "pass", None, None, None, None, None),
        (2, "commits", None, "pass", None, None, None, None, None),
        (3, "verify", "0", "pass", None, 0, DURATION_MS, None, None),
        (4, "task", "T1", "pass", None, None, None, None, None),
        (5, "task", "T2", "pass", None, None, None, None, None),
        (6, "report", None, "pass", None, None, None, None, None),
        (7, "pr", None, "skipped", "pr_optional", None, None, None, None),
        (8, "scope", None, "pass", None, None, None, None, None),
    ]
    expected = {
        "order_id": world.order_id,
        "status": "delivered",
        "verification": {
            "outcome": "delivered",
            "head_sha": TIP,
            "started_at": NOW,
            "finished_at": NOW,
            "checks": [dict(zip(CHECK_FIELDS, row)) for row in rows],
        },
    }
    del expected["verification"]["checks"][1]["found"]
    del expected["verification"]["checks"][1]["needed"]
    assert _without_passing_counts(verified) == expected, (
        "verify_order returns the fixed fields only (FR-012)"
    )

    stored = _stored(world.store_root)
    runner_calls = world.runner_calls()
    commands = world.commands_run()
    for actor in ("core", "operator", "model"):
        read = world.core.get_verification(actor, world.order_id)
        assert _without_passing_counts(read) == expected, (
            f"get_verification({actor!r}) returns the fixed fields only, no hash-derived field (FR-012)"
        )
        assert read == verified, "verify_order and get_verification return the same result (FR-012)"
    assert _stored(world.store_root) == stored, "get_verification writes nothing (FR-012)"
    assert world.runner_calls() == runner_calls, "get_verification makes 0 runner calls (FR-012)"
    assert world.commands_run() == commands, "get_verification runs 0 commands (FR-012)"

    refused("core", UNKNOWN_ID, ReasonCode.ORDER_NOT_FOUND)
    for actor in ("admin", None):
        refused(actor, world.order_id, ReasonCode.INVALID_ACTOR)


# The time limits (006 FR-006, SC-005). Every number of seconds is written out here.


class _BudgetVerifier(FakeVerifier):
    """A ``FakeVerifier`` that keeps the budget it is given and obeys it, as the port requires.

    With ``hang`` its command never exits, so only ``seconds_left`` and ``command_seconds`` end it.
    """

    def __init__(self, log_path, hang=False) -> None:
        super().__init__(log_path)
        self.budgets: list[tuple[VerifyLimits, float]] = []
        self.hang = hang
        self.release = threading.Event()
        self.on_count_commits = None

    def count_commits(self, repo, base, head):
        if self.on_count_commits is not None:
            self.on_count_commits()
        return super().count_commits(repo, base, head)

    def run_commands(self, repo, head, order_id, token, argvs, limits, seconds_left, on_group):
        self.budgets.append((limits, seconds_left))
        answered = super().run_commands(
            repo, head, order_id, token, argvs, limits, seconds_left, on_group
        )
        if self.hang:
            self.release.wait(max(0, min(limits.command_seconds, seconds_left)))
        elif seconds_left > 0:
            return answered
        return [CommandResult("timed_out", None, 0) for _ in argvs]


def _limited(world, limits, hang=False):
    """A core over ``world``'s order with injected ``limits``, and its budget-keeping verifier."""
    verifier = _BudgetVerifier(world.store_root.parent / "budget-calls.jsonl", hang)
    verifier._answers = dict(world.verifier._answers)
    core = OrderCore(
        world.store_root,
        {"stub": world.runner},
        clock=world.clock,
        ids=world.ids,
        verifier=verifier,
        verify_limits=limits,
    )
    return core, verifier


def _verify_row(result):
    row = result["verification"]["checks"][2]
    return row["kind"], row["outcome"], row["reason"]


def _git_repo(root):
    """A repository whose ``BRANCH`` is one commit past the returned base commit."""
    repo = root / "repo"
    repo.mkdir()
    env = {
        "PATH": os.environ["PATH"],
        "HOME": str(root),
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_AUTHOR_NAME": "t",
        "GIT_AUTHOR_EMAIL": "t@e",
        "GIT_COMMITTER_NAME": "t",
        "GIT_COMMITTER_EMAIL": "t@e",
    }

    def git(*argv):
        done = subprocess.run(
            ["git", *argv], cwd=repo, env=env, check=True, capture_output=True, text=True
        )
        return done.stdout.strip()

    git("init", "-q", "-b", "main")
    git("commit", "-q", "--allow-empty", "-m", "base")
    base = git("rev-parse", "HEAD")
    git("checkout", "-q", "-b", BRANCH)
    (repo / "report.md").write_text("done\n")
    git("add", "report.md")
    git("commit", "-q", "-m", "work")
    return repo, base


def test_limits_are_injected_and_bound_the_whole_verify(tmp_path, fixed_clock, fixed_ids) -> None:
    def world(name):
        return _World(tmp_path / name, fixed_clock, fixed_ids)

    # Time spent before the commands (the sweep, `collect`, a repository read) comes out of the total.
    slow = world("slow-collect")
    limits = VerifyLimits(command_seconds=500, total_seconds=3600)
    core, verifier = _limited(slow, limits)
    slow.runner.on_collect = lambda: fixed_clock.advance(seconds=1000)
    verifier.on_count_commits = lambda: fixed_clock.advance(seconds=200)
    sweep = verifier.clean

    def slow_sweep(order_id):
        fixed_clock.advance(seconds=100)
        sweep(order_id)

    verifier.clean = slow_sweep
    result = _verify(slow, core=core)
    assert result["status"] == "delivered", "work inside the limits is still delivered (FR-006)"
    assert [given for given, _ in verifier.budgets] == [limits], (
        "the verifier gets the injected limits (FR-006)"
    )
    assert verifier.budgets[0][1] == 2300, (
        "the verifier must get the seconds left of the whole bound, 3600 - (100 + 1000 + 200) = 2300, "
        f"counted from the claim on the injected clock, got {verifier.budgets[0][1]} (FR-006)"
    )

    # The whole bound is already spent in `collect`: no time is left, and the verdict still commits.
    spent = world("spent-in-collect")
    core, verifier = _limited(spent, VerifyLimits(total_seconds=3600))
    spent.runner.on_collect = lambda: fixed_clock.advance(seconds=3601)
    result = _verify(spent, core=core)
    assert all(left <= 0 for _, left in verifier.budgets), (
        f"no time is left after a 3601 second collect, got {verifier.budgets} (FR-006)"
    )
    assert _verify_row(result) == ("verify", "fail", "timed_out"), (
        f"a command left over at the bound is fail timed_out, got {_verify_row(result)} (FR-006)"
    )
    assert spent.status() == "partial", "the commit follows the reached bound (FR-006)"

    # A command that never exits, with the suite's 2 second limit.
    hung = world("hung-command")
    core, verifier = _limited(hung, VerifyLimits(total_seconds=2), hang=True)
    returned = {}
    thread = threading.Thread(
        target=lambda: returned.update(result=core.verify_order("core", hung.order_id)), daemon=True
    )
    thread.start()
    try:
        thread.join(2 + 30)
        assert not thread.is_alive(), "verify_order must return within its limit + 30 s (SC-005)"
    finally:
        verifier.release.set()
        thread.join(10)
    assert "result" in returned, "verify_order must return a result for a hung command (SC-005)"
    assert _verify_row(returned["result"]) == ("verify", "fail", "timed_out"), (
        "a hung command is fail timed_out (FR-006)"
    )

    # The same through the real adapter: 10 of 12 seconds go in `collect`, so the command gets 2.
    root = tmp_path / "real"
    root.mkdir()
    repo, base = _git_repo(root)
    runner = _HookedRunner(root / "runner-calls.jsonl")
    core = OrderCore(
        root / "store",
        {"stub": runner},
        clock=fixed_clock,
        ids=fixed_ids,
        verifier=LocalGitVerifier(
            root / "verify-root",
            runner_home=root / "verify-home",
            confinement=PassthroughConfinement(),
        ),
        verify_limits=VerifyLimits(total_seconds=12),
    )
    runner.launch_returns(HANDLE)
    predicate = {**PREDICATE, "verify": [{"cmd": "sleep 60", "expect": "0"}], "tasks": []}
    order_id = core.create_order(
        "operator",
        {**FIELDS, "repo": str(repo), "base_sha": base, "deliverable_predicate": predicate},
    )
    _dispatch(core, order_id)
    runner.poll_returns(Poll("finished", None))
    runner.collect_returns(Outputs(BRANCH, str(root / "checkout")))
    core.observe_order("core", order_id)
    runner.on_collect = lambda: fixed_clock.advance(seconds=10)

    began = time.monotonic()
    result = core.verify_order("core", order_id)
    elapsed = time.monotonic() - began

    assert elapsed < 12 + 30, f"verify_order took {elapsed:.1f} s, over its limit + 30 s (SC-005)"
    row = result["verification"]["checks"][2]
    assert _verify_row(result) == ("verify", "fail", "timed_out"), (
        f"the hung command is fail timed_out, got {_verify_row(result)} (FR-006)"
    )
    assert row["duration_ms"] < 8000, (
        f"the command had 2 s left, not the whole 12 s: it ran {row['duration_ms']} ms (FR-006)"
    )

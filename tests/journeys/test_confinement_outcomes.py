"""`sf order status` when a verification cannot be trusted (009 FR-011, FR-012).

The verifier port raises the confinement's error from `run_commands`, so these run on any platform
and start no process. The expected fields are those of contracts/cli-output.md.
"""

from software_factory import cli
from software_factory.errors import FactoryError, ReasonCode
from software_factory.runner import Outputs, Poll
from tests.fakes.runner import FakeRunner
from tests.fakes.verifier import FakeVerifier
from tests.journeys.test_file_inspection import FIELDS
from tests.support import raw_db
from tests.support.audit import assert_clean
from tests.support.journey import Journey


def _finished_run_that_raises(tmp_path, monkeypatch, code):
    """A dispatched order whose run finished, and whose commands end in `code`."""
    for name in ("SF_RUNNER_CONTEXT", "SF_RUNNER_ROOT"):
        monkeypatch.delenv(name, raising=False)
    j = Journey(tmp_path / "t")
    order_id, request_hash = j.seal(FIELDS)
    j.dispatch(order_id, request_hash)
    j.close()

    runner = FakeRunner(j.log)
    runner.poll_returns(Poll("finished", None))
    runner.collect_returns(Outputs("factory/x", "repo-a"))
    verifier = FakeVerifier(tmp_path / "verifier-calls.jsonl")
    head = "c" * 40
    verifier.answer("head", ("repo-a", "factory/x"), head)
    verifier.answer("is_ancestor", ("repo-a", "b" * 40, head), True)
    verifier.answer("count_commits", ("repo-a", "b" * 40, head), 1)
    verifier.answer("run_commands", (order_id,), FactoryError(code))

    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("SF_HOME", str(j.root))
    monkeypatch.setattr(cli, "_runners", lambda data_dir, settings: {"stub": runner})
    monkeypatch.setattr(cli, "LocalGitVerifier", lambda *args, **kwargs: verifier)
    return j, order_id, verifier


def _status_fields(capsys, order_id):
    cli.main(["order", "status", order_id])
    out = capsys.readouterr().out
    return dict(line.split("=", 1) for line in out.splitlines() if "=" in line), out


def _assert_nothing_stored(j, order_id):
    state = j.core().get_verification("operator", order_id)
    assert state == {"order_id": order_id, "status": "running", "verification": None}, (
        f"FR-011/FR-012: nothing is stored and the order stays running, got {state}"
    )
    with raw_db.raw(j.root) as conn:
        counts = [
            conn.execute(f"SELECT COUNT(*) FROM {table} WHERE order_id=?", (order_id,)).fetchone()[0]
            for table in ("verifications", "verification_checks")
        ]
    assert counts == [0, 0], f"FR-011/FR-012: no verdict or check row is stored, got {counts}"
    events = [event["type"] for event in j.core().get_events("core", order_id)]
    assert not {"delivered", "partial"} & set(events), (
        f"FR-011/FR-012: no verdict event is recorded, got {events}"
    )
    j.close()
    assert_clean(j.root, j.log)


def test_unavailable_stores_nothing(tmp_path, monkeypatch, capsys):
    j, order_id, verifier = _finished_run_that_raises(
        tmp_path, monkeypatch, ReasonCode.CONFINEMENT_UNAVAILABLE
    )

    fields, out = _status_fields(capsys, order_id)

    assert verifier.run_commands_count(order_id) == 1, (
        f"FR-012: setup, the status call must reach the commands: {out!r}"
    )
    printed = (fields.get("verification"), fields.get("next"))
    assert printed == ("confinement_unavailable", "run_sf_outside_sandbox"), (
        "FR-012: status must print verification=confinement_unavailable and "
        f"next=run_sf_outside_sandbox, printed {out!r}"
    )
    _assert_nothing_stored(j, order_id)


def test_processes_left_stores_nothing(tmp_path, monkeypatch, capsys):
    j, order_id, verifier = _finished_run_that_raises(
        tmp_path, monkeypatch, ReasonCode.PROCESSES_LEFT
    )

    fields, out = _status_fields(capsys, order_id)

    assert verifier.run_commands_count(order_id) == 1, (
        f"FR-011: setup, the status call must reach the commands: {out!r}"
    )
    printed = (fields.get("verification"), fields.get("next"))
    assert printed == ("processes_left", "retry"), (
        f"FR-011: status must print verification=processes_left and next=retry, printed {out!r}"
    )
    _assert_nothing_stored(j, order_id)

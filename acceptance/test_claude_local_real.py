"""Real-CLI acceptance of the claude-local runner (spec US6, FR-013, FR-014, SC-005; research R8a, R9).

Opt-in and paid: run it only through ``scripts/acceptance_claude_local.py`` (``task acceptance:claude-local``),
which sets ``SF_ACCEPTANCE_RESULT`` and ``SF_ACCEPTANCE_MODEL``. It lives outside ``testpaths`` so the default
suite never collects it. No spend cap is passed and spend never fails the run (amendment A-002); the token
usage is read from the session transcript (S4 row 36) and written for the wrapper to record.

It fails, never skips, when the ``claude`` CLI is missing or logged out.

Prerequisite: the repository it seals must already be trusted by the CLI (S4 rows 5, 11, 18: an untrusted
workspace makes ``--bg`` refuse). It defaults to this checkout and ``SF_ACCEPTANCE_REPO`` overrides it. The
runner only adds a worktree and a branch under its own root; the test asserts the repository's status is
unchanged. The "crash" is simulated: a fresh runner and core are built over the same store and the order is
resolved through them; no process is killed.
"""

import io
import json
import os
import secrets
import shutil
import subprocess
import time
from datetime import UTC, datetime
from pathlib import Path

from acceptance.teardown import teardown
from software_factory.core import OrderCore
from software_factory.errors import FactoryError, ReasonCode
from software_factory.runners.claude_local import RUNNER_ID, ClaudeLocalRunner
from software_factory.sqlite_store import SqliteStore

DEFAULT_MODEL = "claude-haiku-5-5"
CANARY = "CANARY-acceptance-7f3a9c1e-never-leak"
BRIEF = (
    "Create one file named hello.txt in the current directory containing the single line "
    f"'hello', then stop. Do nothing else. (Marker, ignore: {CANARY})"
)
SESSION_WAIT_SECONDS = 600
USAGE_KEYS = (
    "input_tokens",
    "cache_creation_input_tokens",
    "cache_read_input_tokens",
    "output_tokens",
)


def _acceptance_runner_paths(tmp_path: Path) -> dict[str, Path]:
    """The ``runner_home``/``artefact_root`` the wrapper passes in the environment (007 FR-008).

    Fails, never skips, when run without the wrapper's variables.
    """
    home = os.environ.get("SF_ACCEPTANCE_RUNNER_HOME")
    assert home, (
        "SF_ACCEPTANCE_RUNNER_HOME must name the runner home (run via scripts/acceptance_claude_local.py)"
    )
    artefacts = os.environ.get("SF_ACCEPTANCE_ARTEFACT_ROOT") or str(tmp_path / "artefacts")
    return {"runner_home": Path(home), "artefact_root": Path(artefacts)}


def _runner_home() -> Path:
    """The runner home the wrapper names; the runner's sessions and transcripts live under it."""
    home = os.environ.get("SF_ACCEPTANCE_RUNNER_HOME")
    assert home, (
        "SF_ACCEPTANCE_RUNNER_HOME must name the runner home (run via scripts/acceptance_claude_local.py)"
    )
    return Path(home)


def _runner_env() -> dict[str, str]:
    """The environment ``claude`` runs under, as the runner launches it: ``HOME`` is the runner home."""
    return {
        "PATH": os.environ["PATH"],
        "HOME": str(_runner_home()),
        "USER": os.environ.get("USER", "acceptance"),
    }


def _claude(env: dict[str, str]) -> tuple[str, str]:
    """The ``claude`` on PATH and its version; a missing or logged-out CLI is a failure, not a skip."""
    claude = shutil.which("claude")
    assert claude, (
        "the claude CLI was not found on PATH (acceptance fails, it does not skip)"
    )
    version = subprocess.run(
        [claude, "--version"], capture_output=True, text=True, timeout=60, check=False
    )
    assert version.returncode == 0 and version.stdout.strip(), (
        "`claude --version` failed; the CLI is not usable"
    )
    auth = subprocess.run(
        [claude, "auth", "status"],
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert auth.returncode == 0 and "not logged in" not in auth.stdout.lower(), (
        "`claude auth status` failed or reports not logged in under the runner's PATH/HOME/USER "
        "environment; log in to the CLI first"
    )
    return claude, version.stdout.strip()


def _listed(claude: str, repo: str, name: str) -> list[dict]:
    out = subprocess.run(
        [claude, "agents", "--json", "--all"],
        cwd=repo,
        env=_runner_env(),
        capture_output=True,
        text=True,
        timeout=60,
        check=True,
    ).stdout
    return [s for s in json.loads(out) if s.get("name") == name]


def _wait_done(claude: str, repo: str, name: str) -> dict:
    deadline = time.monotonic() + SESSION_WAIT_SECONDS
    while True:
        sessions = _listed(claude, repo, name)
        assert len(sessions) == 1, (
            f"expected exactly one session {name}, saw {sessions}"
        )
        if sessions[0].get("state") == "done":
            return sessions[0]
        assert time.monotonic() < deadline, f"session {name} did not finish in time"
        time.sleep(5)


def _transcript(session: dict) -> Path:
    """The ``--bg`` transcript (S4 rows 35-36): ``<runner home>/.claude/projects/<cwd, / and . as ->/<sessionId>.jsonl``."""
    projects = _runner_home() / ".claude" / "projects"
    mangled = session["cwd"].replace("/", "-").replace(".", "-")
    expected = projects / mangled / f"{session['sessionId']}.jsonl"
    if expected.is_file():
        return expected
    found = sorted(projects.glob(f"*/{session['sessionId']}.jsonl"))
    assert found, f"no transcript found for session {session['sessionId']}"
    return found[0]


def _tokens(path: Path) -> int:
    """Sum of the usage tokens over the transcript's assistant messages (one count per message id)."""
    per_message: dict[str, int] = {}
    for index, line in enumerate(path.read_text().splitlines()):
        if not line.strip():
            continue
        message = json.loads(line).get("message")
        if not isinstance(message, dict) or not isinstance(message.get("usage"), dict):
            continue
        usage = message["usage"]
        per_message[message.get("id") or f"line-{index}"] = sum(
            usage.get(key) or 0 for key in USAGE_KEYS
        )
    assert per_message, "the transcript holds no assistant message usage"
    return sum(per_message.values())


def _fields(repo: str, sha: str, order_id: str, model: str) -> dict:
    return {
        "intent": "Acceptance: create hello.txt",
        "brief": BRIEF,
        "repo": repo,
        "base_sha": sha,
        "runner_id": RUNNER_ID,
        "launch_description": {
            "model": model,
            "args": {
                "brief": BRIEF,
                "repo": repo,
                "base_sha": sha,
                "branch": f"factory/{order_id}",
                "permission_mode": "acceptEdits",
            },
        },
        "deliverable_predicate": {
            "branch": f"factory/{order_id}",
            "min_commits_past_base": 0,
            "verify": [{"cmd": "true", "expect": "0"}],
            "tasks": ["T1"],
            "pr": "optional",
            "report_path": "report.md",
        },
        "memories": [],
        "conventions": "",
    }


def _forge_late_handle(store_root: Path, order_id: str) -> None:
    """Move the order to running with another handle, as 003 FR-008b does (see the crash tests)."""
    with SqliteStore(store_root) as store:
        current = store.read_order(order_id)
        at = datetime.now(UTC).isoformat()
        event = {
            "version": current["version"],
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
            **current,
            "status": "running",
            "response": {"handle": "forged-handle", "launched_at": at},
            "launch_attempt": None,
            "updated_at": at,
        }
        store.commit(order_id, record, event, current["version"])


def _git(repo: str, *argv: str) -> str:
    return subprocess.run(
        ["git", *argv], cwd=repo, capture_output=True, text=True, check=True
    ).stdout.strip()


def _source_repo() -> tuple[str, str]:
    """The already-trusted repository to seal and its HEAD; a clear failure when it is not a git repo."""
    start = os.environ.get("SF_ACCEPTANCE_REPO") or str(Path(__file__).resolve().parent)
    try:
        repo = _git(start, "rev-parse", "--show-toplevel")
        sha = _git(repo, "rev-parse", "--verify", "HEAD")
    except (OSError, subprocess.CalledProcessError) as exc:
        raise AssertionError(
            f"{start} must be a git repository with a HEAD (set SF_ACCEPTANCE_REPO)"
        ) from exc
    return repo, sha


def _leaks(runner_root: Path, order_ids: list[str]) -> list[str]:
    """Files under the runner root, outside every order's work/ checkout, that hold the canary."""
    works = [(runner_root / oid / "work").resolve() for oid in order_ids]
    found = []
    for path in runner_root.rglob("*"):
        if (
            path.is_symlink()
            or not path.is_file()
            or any(path.resolve().is_relative_to(work) for work in works)
        ):
            continue
        if CANARY.encode() in path.read_bytes():
            found.append(str(path))
    return found


def test_real_claude_local_launch(tmp_path):
    env = _runner_env()
    claude, cli_version = _claude(env)
    model = os.environ.get("SF_ACCEPTANCE_MODEL", DEFAULT_MODEL)
    result_path = os.environ.get("SF_ACCEPTANCE_RESULT")
    assert result_path, (
        "SF_ACCEPTANCE_RESULT must name the usage file (run via the wrapper)"
    )
    started = time.monotonic()

    runner_paths = _acceptance_runner_paths(tmp_path)
    repo, sha = _source_repo()
    status_before = _git(repo, "status", "--porcelain")
    runner_root = tmp_path / "runner-root"
    store_root = tmp_path / "store"
    suffix = secrets.token_hex(8)
    order_id = f"ord_{suffix}"
    texts: list[str] = []
    next_ids = [suffix]

    def build_core():
        runner = ClaudeLocalRunner(
            root=runner_root,
            claude=claude,
            env=env,
            **runner_paths,
        )
        core = OrderCore(store_root, {RUNNER_ID: runner}, ids=lambda: next_ids.pop(0))
        return runner, core

    order_ids = [order_id]
    try:
        runner, core = build_core()
        created = core.create_order("model", _fields(repo, sha, order_id, model))
        assert created == order_id
        request_hash = core.seal_order("operator", order_id)

        # Dispatch with the late_handle race forged through the store while the real launch is in flight.
        real_launch = runner.launch

        def racing_launch(oid, description):
            _forge_late_handle(store_root, oid)
            return real_launch(oid, description)

        runner.launch = racing_launch
        try:
            status = core.dispatch("operator", order_id, {"request_hash": request_hash, "source": "operator_signal"})
        except Exception as exc:
            texts.append(repr(exc))
            raise
        assert status == "running", f"dispatch must end running, got {status!r}"

        name = f"factory/{order_id}"
        listed = _listed(claude, repo, name)
        assert len(listed) == 1, (
            f"exactly one session {name} must be listed, saw {listed}"
        )
        handle = listed[0]["id"]
        with SqliteStore(store_root) as store:
            assert store.read_order(order_id)["response"]["handle"] == handle, (
                "the stored handle must equal the listed session id after the late_handle race"
            )
        events = core.get_events("operator", order_id)
        assert [e["type"] for e in events].count("late_handle") == 1, (
            "the forged race must be recorded as exactly one late_handle event"
        )

        # Simulated crash: a fresh runner and core over the same store find the same session.
        runner2, core2 = build_core()
        try:
            found = runner2.lookup(order_id)
        except Exception as exc:
            texts.append(repr(exc))
            raise
        assert found == handle, (
            f"lookup after the crash must return {handle!r}, got {found!r}"
        )
        assert core2.get_order("operator", order_id)["status"] == "running"
        assert len(_listed(claude, repo, name)) == 1, (
            "lookup must not start a second session"
        )

        # Interrupted persistence: a second order whose launch really starts a session, but the
        # process "dies" before core stores the handle. A fresh core must settle it through
        # OrderCore.resolve, store the recovered handle and leave exactly one session.
        suffix2 = secrets.token_hex(8)
        order_id2 = f"ord_{suffix2}"
        order_ids.append(order_id2)
        next_ids.append(suffix2)
        runner3, core3 = build_core()
        created2 = core3.create_order("model", _fields(repo, sha, order_id2, model))
        assert created2 == order_id2
        hash2 = core3.seal_order("operator", order_id2)
        real_launch3 = runner3.launch

        def crashing_launch(oid, description):
            real_launch3(
                oid, description
            )  # the session starts; the handle is never stored
            raise RuntimeError("process died before the handle was stored")

        runner3.launch = crashing_launch
        try:
            core3.dispatch("operator", order_id2, {"request_hash": hash2, "source": "operator_signal"})
        except FactoryError as exc:
            assert exc.code == ReasonCode.LAUNCH_OUTCOME_UNKNOWN, exc.code
        else:
            raise AssertionError(
                "an interrupted launch must raise LAUNCH_OUTCOME_UNKNOWN"
            )
        with SqliteStore(store_root) as store:
            assert store.read_order(order_id2)["status"] == "launching", (
                "the interrupted order must be left launching"
            )
        name2 = f"factory/{order_id2}"
        listed2 = _listed(claude, repo, name2)
        assert len(listed2) == 1, (
            f"the interrupted launch must have one session, saw {listed2}"
        )
        _, core4 = build_core()
        settled = core4.resolve("core", order_id2)
        assert settled == "running", (
            f"resolve must settle the order running, got {settled!r}"
        )
        with SqliteStore(store_root) as store:
            assert (
                store.read_order(order_id2)["response"]["handle"] == listed2[0]["id"]
            ), "core recovery must store the recovered handle"
        assert len(_listed(claude, repo, name2)) == 1, (
            "recovery must not start a second session"
        )

        # The canary (in the brief) must not reach what the runner could leak into.
        export = io.StringIO()
        with SqliteStore(store_root) as store:
            store.export_events(export, order_id)
        reasons = [str(e.get("reason")) for e in core2.get_events("operator", order_id)]
        assert CANARY not in export.getvalue(), (
            "the canary must not appear in the event export"
        )
        assert all(CANARY not in r for r in reasons), (
            "the canary must not appear in event reasons"
        )
        assert all(CANARY not in t for t in texts), (
            "the canary must not appear in exceptions"
        )
        assert _leaks(runner_root, order_ids) == [], (
            "the canary must not appear in the receipt or any runner file outside work/"
        )

        session = _wait_done(claude, repo, name)
        tokens = _tokens(_transcript(session))
        tokens += _tokens(_transcript(_wait_done(claude, repo, name2)))
        Path(result_path).write_text(
            json.dumps(
                {
                    "cli_version": cli_version,
                    "tokens": tokens,
                    "seconds": round(time.monotonic() - started, 1),
                }
            )
        )
    finally:
        teardown(
            claude=claude, order_ids=order_ids, root=runner_root, repo=repo, env=env
        )

    for oid in order_ids:
        assert _listed(claude, repo, f"factory/{oid}") == [], (
            "0 sessions must remain after teardown"
        )
    assert _git(repo, "status", "--porcelain") == status_before, (
        "the sealed repository's status must be unchanged"
    )

"""An order placed with `sf order new` and sealed with `sf order seal` can be launched (007 FR-003).

Plan-sourced anchor: specs/004-claude-local-runner/data-model.md "Launch args": the sealed
`launch_description` of a `claude@local` order carries `model` and `args` = brief, repo (absolute),
base_sha (40 hex), branch `factory/<order_id>` and permission_mode. FR-003 (amendment A-002) fixes
`acceptEdits` and the branch filled at seal. Reuses the journey fixture of test_cli_journey.py.
"""

import json
import subprocess
from pathlib import Path

import pytest

from software_factory.runners._proc import RunnerError
from software_factory.runners.claude_local_args import parse_launch_args
from tests.integration import test_cli_journey
from tests.integration.test_cli_journey import _sf
from tests.support.raw_db import raw

journey = (
    test_cli_journey.journey
)  # the journey fixture: data dir, fake runner, claude probe

# A full model id: the fixture's default `model-x` is not one the runner accepts.
MODEL = "claude-haiku-5-5"
TYPED = "Add GET /health.\nReturn 200."
FROM_FILE = "Line one\n  indented line two\n\nlast line\n"


@pytest.mark.parametrize("source", ["brief", "from"])
def test_sealed_order_new_request_parses_as_launch_args(journey, capsys, source):
    # FR-003: repository = the working tree's root, base_sha = its HEAD, --from content frozen as the brief.
    repo = Path.cwd()
    if source == "from":
        (repo / "brief.md").write_text(FROM_FILE)
        brief_argv, brief = ["--from", "brief.md"], FROM_FILE
    else:
        brief_argv, brief = ["--brief", TYPED], TYPED
    head = subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=repo,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()

    status, new, text = _sf(
        capsys,
        "order",
        "new",
        "--intent",
        "Add health",
        *brief_argv,
        "--verify",
        "true",
        "--report",
        "report.md",
        "--model",
        MODEL,
    )
    assert status == 0, f"setup: order new failed: {text!r}"
    order_id = new["order_id"]
    status, _, text = _sf(capsys, "order", "seal", order_id)
    assert status == 0, f"setup: order seal failed: {text!r}"
    with raw(journey.home) as conn:
        (body,) = conn.execute(
            "SELECT body FROM requests WHERE order_id=?", (order_id,)
        ).fetchone()
    description = json.loads(body)["launch_description"]

    try:
        args = parse_launch_args(order_id, description)
    except RunnerError:
        pytest.fail(
            "FR-003: the claude@local runner must accept the launch_description sealed for an "
            f"`sf order new` order; it refused {description!r}"
        )

    assert args.model == MODEL, (
        f"FR-003: model must be the --model value; got {args.model!r}"
    )
    assert args.brief == brief, (
        f"FR-003: args.brief must be the order's brief; got {args.brief!r}"
    )
    assert Path(args.repo).resolve() == repo.resolve(), (
        f"FR-003: args.repo must be the working tree's root {repo}; got {args.repo!r}"
    )
    assert args.base_sha == head, (
        f"FR-003: args.base_sha must be HEAD {head}; got {args.base_sha!r}"
    )
    assert args.branch == f"factory/{order_id}", (
        f"FR-003 (A-002): args.branch must be factory/<order id>, filled at seal; got {args.branch!r}"
    )
    assert args.permission_mode == "acceptEdits", (
        f"FR-003 (A-002): the permission mode must be acceptEdits; got {args.permission_mode!r}"
    )


def test_launch_repo_is_the_root_from_a_subdirectory(journey, capsys, monkeypatch):
    # FR-003: the repository is the working tree's root, not the directory `order new` runs in.
    root = Path.cwd()
    (root / "sub").mkdir()
    monkeypatch.chdir(root / "sub")
    status, new, text = _sf(
        capsys, "order", "new", "--intent", "Add health", "--brief", TYPED, "--verify", "true", "--report", "report.md"
    )
    assert status == 0, f"setup: order new failed: {text!r}"
    with raw(journey.home) as conn:
        (draft,) = conn.execute("SELECT draft FROM orders WHERE order_id=?", (new["order_id"],)).fetchone()
    stored = json.loads(draft)["launch_description"]["args"]["repo"]
    assert Path(stored).resolve() == root.resolve(), f"FR-003: args.repo must be the root {root}; got {stored!r}"

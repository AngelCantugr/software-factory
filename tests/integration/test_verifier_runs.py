"""What one verification run may touch of another run and of the source repository (009 FR-011).

Only `test_each_run_has_its_own_marker` uses the real confinement. The sweep signals nothing but the
processes these tests start.
"""

import os
import subprocess
import threading
import time
from pathlib import Path

import pytest

from software_factory import confinement
from software_factory.errors import FactoryError
from software_factory.verifier import VerifyLimits
from tests.fakes.verifier import PassthroughConfinement
from tests.integration.test_local_git_verifier import _adapter, _commit, _git, _new_repo

_LIMITS = VerifyLimits(command_seconds=30)


def _run(verifier, repo: Path, head: str, order_id: str, token: str, argv: list[str]):
    results = verifier.run_commands(
        str(repo), head, order_id, token, [argv], _LIMITS, 60, lambda pgid, started_at: None
    )
    return [(result.state, result.exit_code) for result in results]


class _RecordingConfinement:
    """The real confinement, noting the marker and checkout of each command."""

    self_test = staticmethod(confinement.self_test)
    environment = staticmethod(confinement.environment)
    sweep = staticmethod(confinement.sweep)

    def __init__(self) -> None:
        self.commands: list[tuple[Path, Path]] = []

    def build_argv(self, argv, *, work, vhome, vtmp, marker):
        self.commands.append((Path(marker), Path(work)))
        return confinement.build_argv(
            argv, work=work, vhome=vhome, vtmp=vtmp, marker=marker
        )


class _UnsweepableConfinement(PassthroughConfinement):
    """Runs commands unconfined; until `can_sweep`, a sweep fails and so the markers are left."""

    def __init__(self) -> None:
        super().__init__()
        self.can_sweep = False
        self.markers: list[str] = []
        self.swept: list[str] = []

    def build_argv(self, argv, **paths):
        self.markers.append(os.path.realpath(paths["marker"]))
        return super().build_argv(argv, **paths)

    def sweep(self, marker) -> None:
        if not self.can_sweep:
            raise OSError("the processes cannot be listed")
        self.swept.append(os.path.realpath(marker))


@pytest.mark.macos
def test_each_run_has_its_own_marker(tmp_path):
    """FR-011: runs of one order do not share the files by which their processes are found."""
    repo = _new_repo(tmp_path)
    head = _commit(repo, "base")
    recording = _RecordingConfinement()
    verifier = _adapter(tmp_path, "run_commands() confines each command", confinement=recording)

    # The first run's command stays until the test lets it go, then exits 7.
    waiting = [
        "/bin/sh",
        "-c",
        "/usr/bin/touch ready; while [ ! -e go ]; do /bin/sleep 0.05; done; exit 7",
    ]
    first = {}

    def first_run() -> None:
        try:
            first["outcome"] = _run(verifier, repo, head, "order-1", "run-a", waiting)
        except Exception as exc:  # reported by the assertion below, not lost with the thread
            first["outcome"] = repr(exc)

    thread = threading.Thread(target=first_run, daemon=True)
    thread.start()
    work = None
    try:
        give_up_at = time.monotonic() + 30
        while not (recording.commands and (recording.commands[0][1] / "ready").exists()):
            assert time.monotonic() < give_up_at and thread.is_alive(), (
                f"setup: the first run's command did not start: {first}"
            )
            time.sleep(0.05)
        first_marker, work = recording.commands[0]

        second = _run(verifier, repo, head, "order-1", "run-b", ["/usr/bin/true"])
        second_marker = recording.commands[1][0]
        first_markers_kept = first_marker.is_file() and Path(f"{first_marker}.not").is_file()
    finally:
        # Gone already if the second run's sweep killed the command and the first run ended.
        if work is not None and work.is_dir():
            (work / "go").touch()
        thread.join(timeout=60)

    observed = {
        "second run": second,
        "runs use different markers": first_marker != second_marker,
        "first run's markers kept by the second's cleanup": first_markers_kept,
        "first run's command": first.get("outcome"),
    }
    assert observed == {
        "second run": [("ran", 0)],
        "runs use different markers": True,
        "first run's markers kept by the second's cleanup": True,
        "first run's command": [("ran", 7)],  # a negative code means it was signalled
    }, f"FR-011: a run's cleanup must leave another run of the order alone; observed {observed}"

    # Two runs that could not be swept each leave a marker; clean() must sweep them all.
    unsweepable = _UnsweepableConfinement()
    verifier = _adapter(tmp_path, "clean() sweeps every marker", confinement=unsweepable)
    for token in ("run-c", "run-d"):
        with pytest.raises(FactoryError):
            _run(verifier, repo, head, "order-2", token, ["/usr/bin/true"])
    left = unsweepable.markers
    assert len(set(left)) == 2 and all(os.path.isfile(marker) for marker in left), (
        f"FR-011: each unswept run must leave a marker of its own; got {left}"
    )

    unsweepable.can_sweep = True
    verifier.clean("order-2")

    assert set(unsweepable.swept) == set(left), (
        f"FR-011: clean(order_id) must sweep every marker left in the order directory; "
        f"left {left}, swept {unsweepable.swept}"
    )
    assert not (tmp_path / "verify-root" / "order-2").exists(), (
        "FR-011: clean(order_id) must remove the order directory once every marker is swept"
    )


def test_shallow_source_verifies(tmp_path):
    """FR-011: a shallow source gives a checkout; a symlinked shallow file is never copied."""
    origin = _new_repo(tmp_path)
    cut = _commit(origin, "older than the shallow boundary")
    base = _commit(origin, "base")
    head = _commit(origin, "work")
    shallow = tmp_path / "shallow-repo"
    _git(tmp_path, "clone", "-q", "--depth=2", origin.as_uri(), str(shallow))
    shallow_file = shallow / ".git" / "shallow"
    assert shallow_file.read_text() == f"{base}\n", "setup: history must be cut below base"

    verifier = _adapter(tmp_path, "run_commands() accepts a shallow source repository")
    # The commit's history ends at base in the checkout, as it does in the source.
    history = [
        "/bin/sh",
        "-c",
        f'test "$(git rev-list HEAD)" = "$(printf "%s\\n%s" {head} {base})"'
        f" && ! git cat-file -e {cut}",
    ]
    try:
        outcome = _run(verifier, shallow, head, "order-1", "run-a", history)
    except Exception as exc:  # today the checkout itself fails
        outcome = repr(exc)
    assert outcome == [("ran", 0)], (
        f"FR-011: a shallow source must verify, with a checkout whose history ends where the "
        f"source's does; got {outcome}"
    )

    # The source's shallow file now points outside the repository, at a list with one more id.
    canary = "5f" * 20
    outside = tmp_path / "outside-file"
    outside.write_text(f"{base}\n{canary}\n")
    shallow_file.unlink()
    shallow_file.symlink_to(outside)
    seen = tmp_path / "seen-by-command"
    look = [
        "/bin/sh",
        "-c",
        'cat .git/shallow > "$0"; if [ -h .git/shallow ]; then echo symlink >> "$0"; fi',
        str(seen),
    ]
    try:
        _run(verifier, shallow, head, "order-2", "run-b", look)
    except Exception:  # refusing the source is one way not to follow the link
        pass

    copied = seen.read_text() if seen.exists() else ""
    assert canary not in copied and "symlink" not in copied, (
        f"FR-011: a symlinked shallow file must never be followed into the command's checkout; "
        f"the command found {copied!r}"
    )


def test_no_lazy_fetch(tmp_path):
    """FR-011: factory git does not fetch what the source lacks, so no configured program runs."""
    repo = _new_repo(tmp_path)
    (repo / "report.md").write_text("done\n")
    head = _commit(repo, "work")
    blob = _git(repo, "rev-parse", f"{head}:report.md")

    canary = tmp_path / "uploadpack-ran"
    uploadpack = tmp_path / "uploadpack"
    uploadpack.write_text(f'#!/bin/sh\n: > "{canary}"\nexit 1\n')
    uploadpack.chmod(0o755)
    promisor = tmp_path / "promisor"
    promisor.mkdir()
    with (repo / ".git" / "config").open("a") as config:
        config.write(
            f'[remote "origin"]\n\turl = {promisor.as_uri()}\n'
            f"\tpromisor = true\n\tuploadpack = {uploadpack}\n"
        )
    (repo / ".git" / "objects" / blob[:2] / blob[2:]).unlink()

    # Without this, a canary that could never run would pass for a refusal to fetch.
    subprocess.run(
        ["git", "cat-file", "blob", blob],
        cwd=repo,
        env={"PATH": os.environ["PATH"], "HOME": str(tmp_path), "GIT_CONFIG_NOSYSTEM": "1"},
        capture_output=True,
        check=False,
    )
    assert canary.exists(), "setup: plain git must lazy-fetch the missing blob here"
    canary.unlink()

    verifier = _adapter(tmp_path, "factory git never lazy-fetches")
    attempts = {
        "file_size": lambda: verifier.file_size(str(repo), head, "report.md"),
        "read_file": lambda: verifier.read_file(str(repo), head, "report.md"),
        "run_commands": lambda: _run(verifier, repo, head, "order-1", "run-a", ["/usr/bin/true"]),
    }
    fetched = []
    for name, attempt in attempts.items():
        try:
            attempt()
        except Exception:  # the blob is missing, so an error is expected; the canary is the point
            pass
        if canary.exists():
            fetched.append(name)
            canary.unlink()

    assert fetched == [], (
        f"FR-011: factory git must never lazy-fetch from the source's promisor remote; "
        f"its uploadpack ran during: {fetched}"
    )

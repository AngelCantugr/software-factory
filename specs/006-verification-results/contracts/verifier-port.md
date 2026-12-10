# Contract: the `Verifier` port

Lives in `src/software_factory/verifier.py`. Every method may raise any exception; the core treats it
as a failed check (`check_error`) or, for `open_checkout`, as that check's failure, and stores none of
its text. All arguments are plain values.

```python
@dataclass(frozen=True)
class CommandResult:
    state: Literal["ran", "timed_out", "not_started"]
    exit_code: int | None        # None unless state == "ran"
    duration_ms: int

@dataclass(frozen=True)
class VerifyLimits:
    command_seconds: float = 600
    total_seconds: float = 3600
    claim_seconds: float = 4000

class Verifier(Protocol):
    def head(self, repo: str, branch: str) -> str | None:
        """40-hex tip of refs/heads/<branch>, or None if it does not resolve."""
    def is_ancestor(self, repo: str, base: str, head: str) -> bool: ...
    def count_commits(self, repo: str, base: str, head: str) -> int: ...
    def file_kind(self, repo: str, head: str, path: str) -> Literal["file", "absent", "unsafe"]: ...
    def file_size(self, repo: str, head: str, path: str) -> int: ...
    def read_file(self, repo: str, head: str, path: str) -> str:
        """Text of a regular file at head, at most 1 MiB, else raises."""
    def run_commands(self, repo: str, head: str, order_id: str, argvs: list[list[str]],
                     limits: VerifyLimits, deadline: float) -> list[CommandResult]:
        """Create a throwaway detached checkout of head, run each argv in it, remove it in all cases."""
    def clean(self, order_id: str) -> None:
        """Remove any leftover throwaway checkout for the order (claim takeover)."""
```

Rules every implementation follows (the fake records them, the adapter enforces them):

- argv is a list; no shell; environment `PATH`, `HOME`, `USER`; stdin, stdout, stderr discarded.
- each command is stopped (whole process group) at `min(command_seconds, time left before deadline)`;
  commands not started because the deadline passed are returned `timed_out` with duration 0.
- `run_commands` returns one result per argv, in order, and never a text field.
- paths are validated before any git call: no NUL, backslash, leading `/` or a `..` component
  (`file_kind` returns `unsafe`).
- `FakeVerifier` (tests) is driven by a table of facts and results, keeps a durable JSONL call log, can
  block in `run_commands` until a gate opens, and counts `run_commands` and `collect` calls so "no
  command ran" is an assertion.

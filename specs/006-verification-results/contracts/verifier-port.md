# Contract: the `Verifier` port

Lives in `src/software_factory/verifier.py`. Every method may raise any exception; the core treats a
raise from a read as that check's `fail` `check_error`, a raise from `open`/`run_commands` setup as
`OUTPUTS_UNAVAILABLE` (nothing stored), and stores none of the exception's text. Arguments are plain
values. There is no separate `Facts` type: the decision function calls the port directly.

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
    def run_commands(self, repo: str, head: str, order_id: str, token: str,
                     argvs: list[list[str]], limits: VerifyLimits, seconds_left: float,
                     on_group: Callable[[int, int | str | None], None]) -> list[CommandResult]:
        """Clone and detach at head, run each argv in it, remove it in all cases.

        Raises (nothing stored by the caller) if the checkout cannot be made. `on_group(pgid,
        started_at)` is called before each wait so the core records the group in the claim."""
    def holder_alive(self, pid: int, started_at: int | str | None) -> bool:
        """True if a process has this pid and start time; unreadable start time is True."""
    def stop_group(self, pgid: int, started_at: int | str | None) -> bool:
        """Kill the group only if its start time is readable and matches; True if it is gone."""
    def clean(self, order_id: str) -> None:
        """Remove leftover throwaway directories of the order, and of orders with no live claim."""
```

Rules every implementation follows (the fake records them, the adapter enforces them):

- argv is a list; no shell; environment `PATH` (absolute entries only), `HOME`, `USER`; stdin, stdout and
  stderr discarded. A `cmd` that cannot be split never reaches the port (the core marks it
  `invalid_predicate`).
- `seconds_left` is computed by the core from its injected clock; the adapter counts it down on an
  injected wall clock in 0.25 s slices, so a clock jump or a sleep is noticed. Each command is stopped
  (whole process group, also after a normal exit) at `min(command_seconds, time left)`; commands not
  started because time ran out are `timed_out` with duration 0.
- every adapter git call runs with hooks off (the 005 `_hooks_off` approach), `core.fsmonitor=false`,
  `GIT_TERMINAL_PROMPT=0`, `GIT_CONFIG_NOSYSTEM=1` and a timeout; paths are validated first (no NUL,
  backslash, leading `/` or `..` component; such a path is `unsafe`).
- `run_commands` returns one result per argv, in order, and never a text field.
- the adapter's root is passed explicitly (`SF_VERIFY_ROOT` in production, a `tmp_path` in every test).
- `FakeVerifier` (tests) is table driven, keeps a durable JSONL call log, counts its own calls
  (`run_commands`, `stop_group`), can block in `run_commands` until a gate opens, and simulates holders.
  Runner `collect` calls are counted by `FakeRunner`, not by it.

# software-factory core

Personal software factory: sealed order -> human-approved dispatch -> runner -> core decides done.
Governing: `.specify/memory/constitution.md`. Workflow rules: `AGENTS.md` (`CLAUDE.md` is a symlink to it).

## Map (`src/software_factory/`)
- `core.py` OrderCore; `lifecycle.py` transition + actor tables; `sqlite_store.py` system of record
- ports: `runner.py` (adapter `runners/`), `verifier.py` (adapter `verifiers/`)
- `verification*.py` decide delivered/partial
- `cli*.py`: `sf`, the only entry point
- `specs/NNN-*/` per-feature spec, plan, tasks; `docs/architecture.md` may lag the code

## Invariants
- Only actor `operator` may dispatch; the factory never merges PRs.
- Core never branches on runner kind.
- Runner text never reaches the model or the store.
- Store is concrete (no port); its public method set is pinned by a contract test.
- Exactly one entry point (`sf`): no other `[project.scripts]` or `__main__.py` (contract test).

Stack and versions: `mem:tech_stack`. Commands, including paid and timing runs: `mem:suggested_commands`.
Code patterns and test doubles: `mem:conventions`. Checks before calling work done: `mem:task_completion`.

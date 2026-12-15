# Review record — 006-verification-results, section 1

Mode: unknown — no run record

Tasks: T001-T032

## Reconciliation
- report: PR 1/claim-operations producer dispatch at 2026-12-10T03:14:44Z has no report

## Rulings
- U-20261210T023214Z-6419-001 (class reviewer-override, PR 1/tables-constraints-and-triggers, by controller) RED review marked T006 not clean for one reason: the assertion "no check row can be inserted for an order that is not running" is not covered by the cited FR-010. The behaviour is required by data-model.md (trigger checks_only_while_running) and by the T006 task text, both part of the approved spec…
- U-20261210T023214Z-6419-002 (class reviewer-override, PR 1/forward-migration, by controller) RED review marked T012 not clean for one reason: the STORE_CORRUPT refusals trace to 002 FR-011, contracts/store-api.md and the task text, not to the cited 006 FR-011. The behaviour is required by approved documents and no test code needs to change, so the loop proceeds. Follow-up for the owner: ad…
- U-20261210T023214Z-6419-003 (class danger-diff, PR 1/forward-migration, by controller) Danger path touched: src/software_factory/sqlite_store.py (the forward migration). It was required by tasks T011 and T013 and plan R1. The migration only runs on a version 1 store with the right application id, inside one exclusive transaction, with SQL built from constants. Independent review appr…
- U-20261210T023214Z-6419-004 (class plan-amendment, PR 1/claim-operations, by controller) The test writer for T016 was blocked: contracts/store-api.md gave claim_verification(order_id, holder, now, dead) and said dead counts only if the token of the row the core read is unchanged, but no parameter carried that token. Resolved by adding dead_token=None to the contract and stating that re…
- U-20261210T023214Z-6419-005 (class abandon, PR 1/claim-operations, by controller) spec-ambiguous
- U-20261210T023214Z-6419-006 (class danger-diff, PR 1/claim-operations, by controller) Danger path touched: src/software_factory/sqlite_store.py. The change is required by this slice's own tasks and the approved plan, uses bound parameters or constant SQL, and an independent review approved it with no Critical or Important findings.
- U-20261210T023214Z-6419-007 (class danger-diff, PR 1/verification-commit, by controller) Danger path touched: src/software_factory/sqlite_store.py. The change is required by this slice's own tasks and the approved plan, uses bound parameters or constant SQL, and an independent review approved it with no Critical or Important findings.
- U-20261210T035303Z-8712-001 (class danger-diff, PR 1/reads-and-questions, by controller) Danger path touched: src/software_factory/sqlite_store.py. The change adds the read and question operations this slice requires, with bound parameters and constant SQL, and an independent review approved it with no Critical or Important findings.

## Parked
- none

## Stuck
- none

## Samples
- sample U-20261210T023214Z-6419-002 (class reviewer-override, PR 1/forward-migration)
- sample U-20261210T023214Z-6419-003 (class danger-diff, PR 1/forward-migration)
- sample U-20261210T023214Z-6419-004 (class plan-amendment, PR 1/claim-operations)

## Ledger
### PR 1/reason-code-and-frozen-schema
```
- PR 1/reason-code-and-frozen-schema: slice started (mode simple, tasks T001/T002/T003)
- PR 1/reason-code-and-frozen-schema: red clean (reviewer approved, 0 findings)
- PR 1/reason-code-and-frozen-schema: calibration — reviewer clean / no human (unattended)
- PR 1/reason-code-and-frozen-schema: green clean (reviewer approved, 0 findings)
- PR 1/reason-code-and-frozen-schema: slice closed (round 1)
```

### T001
```
- T001: red approved (test tests/unit/test_errors.py committed ba3a27344fc39493ae4dde4bdfd6453a035f8cf8)
```

### T001/T002
```
- T001/T002: complete (commits ba3a27344fc39493ae4dde4bdfd6453a035f8cf8..da4a119ba009d5e1657e079a2f804d93fd2238a5, slice PR 1/reason-code-and-frozen-schema)
```

### T003
```
- T003: complete (commit da4a119ba009d5e1657e079a2f804d93fd2238a5, skip-tdd in slice PR 1/reason-code-and-frozen-schema)
```

### PR 1/tables-constraints-and-triggers
```
- PR 1/tables-constraints-and-triggers: slice started (mode simple, tasks T004/T005/T006/T007/T008/T009)
- PR 1/tables-constraints-and-triggers: ruling U-20261210T023214Z-6419-001 (class reviewer-override, by controller, key PR 1/tables-constraints-and-triggers:red-citation) RED review marked T006 not clean for one reason: the assertion "no check row can be inserted for an order that is not running" i…
- PR 1/tables-constraints-and-triggers: calibration — reviewer parked / agent ruled (U-20261210T023214Z-6419-001)
- PR 1/tables-constraints-and-triggers: green clean (reviewer approved, 0 critical or important)
- PR 1/tables-constraints-and-triggers: slice closed (round 1)
```

### T004
```
- T004: red approved (test tests/unit/test_store_open.py committed f10874802c2b0c1ca617fc79331841322dcd711b)
```

### T006
```
- T006: red approved (test tests/unit/test_store_verification.py committed f10874802c2b0c1ca617fc79331841322dcd711b)
```

### T008
```
- T008: red approved (test tests/unit/test_store_verification.py committed f10874802c2b0c1ca617fc79331841322dcd711b)
```

### T004/T005
```
- T004/T005: complete (commits f10874802c2b0c1ca617fc79331841322dcd711b..d0c7cf1710ebe5d075de87ac6e0baaf49cf7d8dc, slice PR 1/tables-constraints-and-triggers)
```

### T006/T007
```
- T006/T007: complete (commits f10874802c2b0c1ca617fc79331841322dcd711b..d0c7cf1710ebe5d075de87ac6e0baaf49cf7d8dc, slice PR 1/tables-constraints-and-triggers)
```

### T008/T009
```
- T008/T009: complete (commits f10874802c2b0c1ca617fc79331841322dcd711b..d0c7cf1710ebe5d075de87ac6e0baaf49cf7d8dc, slice PR 1/tables-constraints-and-triggers)
```

### PR 1/forward-migration
```
- PR 1/forward-migration: slice started (mode simple, tasks T010/T011/T012/T013)
- PR 1/forward-migration: ruling U-20261210T023214Z-6419-002 (class reviewer-override, by controller, key PR 1/forward-migration:red-citation) RED review marked T012 not clean for one reason: the STORE_CORRUPT refusals trace to 002 FR-011, contracts/store-api.md and the task text, not to the cited …
- PR 1/forward-migration: calibration — reviewer parked / agent ruled (U-20261210T023214Z-6419-002)
- PR 1/forward-migration: green clean (reviewer approved, 0 critical or important)
- PR 1/forward-migration: ruling U-20261210T023214Z-6419-003 (class danger-diff, by controller, key PR 1/forward-migration:danger-diff) Danger path touched: src/software_factory/sqlite_store.py (the forward migration). It was required by tasks T011 and T013 and plan R1. The migration only runs on a…
- PR 1/forward-migration: slice closed (round 1)
```

### T010
```
- T010: red approved (test tests/integration/test_store_migration.py committed c0f3ba72a484106e202e44c004d074444140c3db)
```

### T012
```
- T012: red approved (test tests/integration/test_store_migration.py committed c0f3ba72a484106e202e44c004d074444140c3db)
```

### T010/T011
```
- T010/T011: complete (commits c0f3ba72a484106e202e44c004d074444140c3db..593578151413466fe5a1f8edb51195e9c335c539, slice PR 1/forward-migration)
```

### T012/T013
```
- T012/T013: complete (commits c0f3ba72a484106e202e44c004d074444140c3db..593578151413466fe5a1f8edb51195e9c335c539, slice PR 1/forward-migration)
```

### PR 1/claim-operations
```
- PR 1/claim-operations: slice started (mode simple, tasks T014/T015/T016/T017/T018/T019)
- PR 1/claim-operations: ruling U-20261210T023214Z-6419-004 (class plan-amendment, by controller, key PR 1/claim-operations:dead-token) The test writer for T016 was blocked: contracts/store-api.md gave claim_verification(order_id, holder, now, dead) and said dead counts only if the token of the row…
- PR 1/claim-operations: ruling U-20261210T023214Z-6419-005 (class abandon, by controller, key PR 1/claim-operations:slice-abandon:1:spec-ambiguous) spec-ambiguous
- PR 1/claim-operations: slice abandoned (round 1)
- PR 1/claim-operations: slice started (mode simple, round 2, tasks T014/T015/T016/T017/T018/T019)
- PR 1/claim-operations: red clean (reviewer approved, 0 critical or important)
- PR 1/claim-operations: calibration — reviewer clean / no human (unattended)
- PR 1/claim-operations: green clean (reviewer approved, 0 critical or important)
- PR 1/claim-operations: ruling U-20261210T023214Z-6419-006 (class danger-diff, by controller, key PR 1/claim-operations:danger-diff) Danger path touched: src/software_factory/sqlite_store.py. The change is required by this slice's own tasks and the approved plan, uses bound parameters or constant …
- PR 1/claim-operations: slice closed (round 2)
```

### T014
```
- T014: red approved (test tests/unit/test_store_verification.py committed 7f8ee912d43f27528b0643ddee4643eec9eeb272)
```

### T016
```
- T016: red approved (test tests/unit/test_store_verification.py committed 7f8ee912d43f27528b0643ddee4643eec9eeb272)
```

### T018
```
- T018: red approved (test tests/unit/test_store_verification.py committed 7f8ee912d43f27528b0643ddee4643eec9eeb272)
```

### T014/T015
```
- T014/T015: complete (commits 7f8ee912d43f27528b0643ddee4643eec9eeb272..99fd1500a1ccf53d27b931f5960887907f3098fe, slice PR 1/claim-operations)
```

### T016/T017
```
- T016/T017: complete (commits 7f8ee912d43f27528b0643ddee4643eec9eeb272..99fd1500a1ccf53d27b931f5960887907f3098fe, slice PR 1/claim-operations)
```

### T018/T019
```
- T018/T019: complete (commits 7f8ee912d43f27528b0643ddee4643eec9eeb272..99fd1500a1ccf53d27b931f5960887907f3098fe, slice PR 1/claim-operations)
```

### PR 1/verification-commit
```
- PR 1/verification-commit: slice started (mode simple, tasks T020/T021/T022/T023)
- PR 1/verification-commit: red clean (reviewer approved, 0 critical or important)
- PR 1/verification-commit: calibration — reviewer clean / no human (unattended)
- PR 1/verification-commit: green clean (reviewer approved, 0 critical or important)
- PR 1/verification-commit: ruling U-20261210T023214Z-6419-007 (class danger-diff, by controller, key PR 1/verification-commit:danger-diff) Danger path touched: src/software_factory/sqlite_store.py. The change is required by this slice's own tasks and the approved plan, uses bound parameters or con…
- PR 1/verification-commit: slice closed (round 1)
```

### T020
```
- T020: red approved (test tests/unit/test_store_verification.py committed f1fe5453ade0fa7308d1e4e17e88f6fb0d313f57)
```

### T022
```
- T022: red approved (test tests/unit/test_store_verification.py committed f1fe5453ade0fa7308d1e4e17e88f6fb0d313f57)
```

### T020/T021
```
- T020/T021: complete (commits f1fe5453ade0fa7308d1e4e17e88f6fb0d313f57..0dab6e07faf8cfeec464c22d2e788aae40c512e8, slice PR 1/verification-commit)
```

### T022/T023
```
- T022/T023: complete (commits f1fe5453ade0fa7308d1e4e17e88f6fb0d313f57..0dab6e07faf8cfeec464c22d2e788aae40c512e8, slice PR 1/verification-commit)
```

### T028/T029
```
- T028/T029: parked (reason tasks-malformed)
- T028/T029: unparked (by human)
- T028/T029: complete (commits 5c6d9e95ec4801021e6ea3e00bc517c1b5b5e576..01126687ef1f4e80df4bcca27a48482f1c061529, slice PR 1/reads-and-questions)
```

### T030/T031
```
- T030/T031: parked (reason tasks-malformed)
- T030/T031: unparked (by human)
- T030/T031: complete (commits a68ba4d6bb32dd92f7c9792b3f1afdb3425f8be7..51273efd0831b8d5472667f70392fdff31a8c181, slice PR 1/audit-checks)
```

### T024/T025
```
- T024/T025: parked (reason run-stopped)
- T024/T025: unparked (by human)
- T024/T025: complete (commits 5c6d9e95ec4801021e6ea3e00bc517c1b5b5e576..01126687ef1f4e80df4bcca27a48482f1c061529, slice PR 1/reads-and-questions)
```

### T026/T027
```
- T026/T027: parked (reason run-stopped)
- T026/T027: unparked (by human)
- T026/T027: complete (commits 5c6d9e95ec4801021e6ea3e00bc517c1b5b5e576..01126687ef1f4e80df4bcca27a48482f1c061529, slice PR 1/reads-and-questions)
```

### PR 1/reads-and-questions
```
- PR 1/reads-and-questions: slice started (mode simple, tasks T024/T025/T026/T027/T028/T029)
- PR 1/reads-and-questions: calibration — reviewer clean / no human (unattended)
- PR 1/reads-and-questions: ruling U-20261210T035303Z-8712-001 (class danger-diff, by controller, key reads-danger) Danger path touched: src/software_factory/sqlite_store.py. The change adds the read and question operations this slice requires, with bound parameters and constant SQL, and an indepen…
- PR 1/reads-and-questions: slice closed (round 1)
```

### T024
```
- T024: red approved (test tests/unit/test_store_verification.py committed 5c6d9e95ec4801021e6ea3e00bc517c1b5b5e576)
```

### T026
```
- T026: red approved (test tests/unit/test_store_verification.py committed 5c6d9e95ec4801021e6ea3e00bc517c1b5b5e576)
```

### T028
```
- T028: red approved (test tests/unit/test_store_verification.py committed 5c6d9e95ec4801021e6ea3e00bc517c1b5b5e576)
```

### PR 1/audit-checks
```
- PR 1/audit-checks: slice started (mode simple, tasks T030/T031)
- PR 1/audit-checks: calibration — reviewer clean / no human (unattended)
- PR 1/audit-checks: slice parked (round 1, reason producer-blocked)
- PR 1/audit-checks: unparked (by human)
- PR 1/audit-checks: slice started (mode simple, round 2, tasks T030/T031)
- PR 1/audit-checks: calibration — reviewer clean / no human (unattended)
- PR 1/audit-checks: slice closed (round 2)
```

### T030
```
- T030: red approved (test tests/unit/test_book_audit.py committed 05a8b2e8880c592d59f2ee4fe6d24bbce449fc90)
- T030: red approved (test tests/unit/test_book_audit.py committed a68ba4d6bb32dd92f7c9792b3f1afdb3425f8be7)
```

### T032
```
- T032: verified (check exit 0, tree 4cf6e58b204c326d0b729ee286bc45cb71403ed4, log sha256 252c0c41d4a2715a63c4e792515e41d063ff2c9fd650f2ddea8695a9fb5347ec)
```

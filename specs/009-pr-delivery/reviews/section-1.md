# Review record — 009-pr-delivery, section 1

Mode: unattended (runs R-20261224T022800Z-678b): 16 agent rulings

Tasks: T001-T022, T200-T204, T023-T034, T205, T217-T218, T206-T210, T035-T048, T219-T222, T224, T049-T053

## Reconciliation
- none

## Rulings
- U-20261224T022800Z-678b-001 (class plan-amendment, PR 1/confinement-module, by controller) Contract gains the leftover-sweep rules: MARKER.not must exist, a match needs True and False, an inconclusive answer is never signalled. Raised by the RED review of T019/T021, because the unpinned twin could let the sweep match unrelated processes. spec.md is unchanged.
- U-20261224T022800Z-678b-002 (class scope-add, PR 1/confinement-module, by controller) Add one RED/GREEN pair: a sweep whose scan stays inconclusive for a live process must end in processes_left. The contract and FR-011 require it and no task tests it (Minor finding of the RED re-review).
- U-20261224T022800Z-678b-003 (class reviewer-override, PR 1/confinement-module, by controller) GREEN review verdict Approved. Its one Important item, that an inconclusive scan still counts as clean, is deferred on purpose so T200 can fail first; T200/T201 are now in tasks.md, which is what the reviewer required.
- U-20261224T022800Z-678b-004 (class danger-diff, PR 1/confinement-module, by controller) Danger paths: .github/workflows/ci.yml (T002 adds a GitHub-hosted macos-latest job, contents: read, pull_request and push to main, no secrets) and pyproject.toml (registers the macos pytest marker, no dependency change). Both are what T002 asks for; the GREEN review judged the job safe.
- U-20261224T022800Z-678b-005 (class scope-add, PR 1/confinement-module, by controller) Add one RED/GREEN pair for the pre-existing question-order race that makes a sweep test fail about half the time, and one test-only task for the two coverage gaps the GREEN review named.
- U-20261224T022800Z-678b-006 (class scope-add, PR 1/confinement-module, by controller) T204 is test-only and edits the file holding T202's approved test, so it is committed separately after the GREEN commit 1a6767ee4f77ff1f07ab09040ce2bd4cd8a2faa8; the slice is closed at the GREEN commit, and the GREEN review confirmed no existing assertion changed.
- U-20261224T022800Z-678b-007 (class plan-amendment, PR 1/verifier, by controller) The confinement contract omitted the next=retry that cli-output.md and T031 require for processes_left; added it. spec.md is unchanged.
- U-20261224T022800Z-678b-008 (class reviewer-override, PR 1/verifier, by controller) Both failed RED verdicts are citation gaps with no test change needed. T025's placement outside the data directory comes from plan.md and the task text. T031's next=retry comes from contracts/cli-output.md, now also in the confinement contract (U-20261224T022800Z-678b-007). Proceeding with the test…
- U-20261224T022800Z-678b-009 (class reviewer-override, PR 1/verifier, by controller) The GREEN review found no changed RED assertion. Its open points (a marker shared by all runs of an order, a swallowed assertion in the rewritten checkout test, four stale tests, shallow source repositories, an unpinned takeover sweep and other uncaught mutations) need new or edited tests, so they …
- U-20261224T022800Z-678b-010 (class scope-add, PR 1/verifier, by controller) Follow-ups the GREEN review of PR 1/verifier round 1 named: per-run marker names, shallow source repositories, no lazy fetch in factory git, and test-only updates and coverage.
- U-20261224T022800Z-678b-011 (class tasks-amendment, PR 1/verifier, by controller) T211 to T216 are exact duplicates of T205 to T210: the controller re-ran the add after the first batch had partly succeeded. Removed T211 to T216 from tasks.md and the sidecar before any of them was dispatched; T217 and T218 stand.
- U-20261224T022800Z-678b-012 (class tasks-amendment, PR 1/verifier, by controller) T207 and T208 now also cite FR-010, which covers a command reading files beyond its checkout; T209 and T210 cite FR-010 and the new contract section on factory git.
- U-20261224T022800Z-678b-013 (class reviewer-override, PR 1/verifier, by controller) Both failed RED verdicts are citation gaps with no test change needed. Citations fixed (U-20261224T022800Z-678b-012) and the two rules are now written in contracts/confinement.md, which tightens the design without changing spec.md. Proceeding with the tests as written.
- U-20261224T022800Z-678b-014 (class reviewer-override, PR 1/toolchain-directories-session-and-filters, by controller) GREEN review verdict Needs fixes. Both Important items (a repository filter can still run in the leftover commit, and the check passes when git cannot read the repository) and the three stale tests outside the manifest are deferred to a new round of this slice so each fix gets a failing test first.
- U-20261224T022800Z-678b-015 (class scope-add, PR 1/toolchain-directories-session-and-filters, by controller) Add two RED/GREEN pairs for the GREEN review's two Important findings, and one test-only task for the three tests outside the manifest that pin the old run_commands parameters, sealed fields and command environment.
- U-20261224T022800Z-678b-016 (class reviewer-override, PR 1/docs-and-gates, by controller) GREEN review verdict Needs fixes: two README claims were wrong. The producer corrected both and the minor wording, and the controller checked the diff. The read bypass doubt was tested and the read is refused.

## Parked
- T001: attest (dependents T002-T022, T200-T204, T023-T034, T205, T217-T218, T206-T210, T035-T048, T219-T222, T224, T049-T199)

## Stuck
- none

## Samples
- sample U-20261224T022800Z-678b-016 (class reviewer-override, PR 1/docs-and-gates)
- sample U-20261224T022800Z-678b-004 (class danger-diff, PR 1/confinement-module)
- sample U-20261224T022800Z-678b-007 (class plan-amendment, PR 1/verifier)

## Ledger
### PR 1/confinement-module
```
- PR 1/confinement-module: slice started (mode simple, tasks T002/T003/T004/T005/T006/T007/T008/T009/T010/T011/T012/T013/T014/T015/T016/T017/T018/T019/T020/T021/T022)
- PR 1/confinement-module: ruling U-20261224T022800Z-678b-001 (class plan-amendment, by controller, key PR 1/confinement-module:marker-twin) Contract gains the leftover-sweep rules: MARKER.not must exist, a match needs True and False, an inconclusive answer is never signalled. Raised by the RED rev…
- PR 1/confinement-module: red fix round 1/5 (4 addressed, 0 open; agent a285c8d54a053dacc)
- PR 1/confinement-module: ruling U-20261224T022800Z-678b-002 (class scope-add, by controller, key PR 1/confinement-module:inconclusive-scan) Add one RED/GREEN pair: a sweep whose scan stays inconclusive for a live process must end in processes_left. The contract and FR-011 require it and no task t…
- PR 1/confinement-module: calibration — reviewer clean / no human (unattended)
- PR 1/confinement-module: ruling U-20261224T022800Z-678b-003 (class reviewer-override, by controller, key PR 1/confinement-module:inconclusive-deferred) GREEN review verdict Approved. Its one Important item, that an inconclusive scan still counts as clean, is deferred on purpose so T200 can fail f…
- PR 1/confinement-module: ruling U-20261224T022800Z-678b-004 (class danger-diff, by controller, key PR 1/confinement-module:danger-diff) Danger paths: .github/workflows/ci.yml (T002 adds a GitHub-hosted macos-latest job, contents: read, pull_request and push to main, no secrets) and pyproject.toml…
- PR 1/confinement-module: slice closed (round 1)
- PR 1/confinement-module: slice started (mode simple, round 2, tasks T200/T201)
- PR 1/confinement-module: calibration — reviewer clean / no human (unattended)
- PR 1/confinement-module: ruling U-20261224T022800Z-678b-005 (class scope-add, by controller, key PR 1/confinement-module:scan-order-race) Add one RED/GREEN pair for the pre-existing question-order race that makes a sweep test fail about half the time, and one test-only task for the two coverage g…
- PR 1/confinement-module: slice closed (round 2)
- PR 1/confinement-module: slice started (mode simple, round 3, tasks T202/T203/T204)
- PR 1/confinement-module: calibration — reviewer clean / no human (unattended)
- PR 1/confinement-module: ruling U-20261224T022800Z-678b-006 (class scope-add, by controller, key PR 1/confinement-module:r3-split-commit) T204 is test-only and edits the file holding T202's approved test, so it is committed separately after the GREEN commit 1a6767ee4f77ff1f07ab09040ce2bd4cd8a2faa…
- PR 1/confinement-module: slice closed (round 3)
```

### T200
```
- T200: added — from T019: Write failing test: a sweep where a live test-owned child keeps answering inconclusively (MARKER.not is None) signals nothing for it and ends in processes_left — tests/integration/test_confinement.py::test_inconclusive_scan_is_not_clean. Mark macos; run outside Claude Cod…
- T200: red approved (test tests/integration/test_confinement.py committed 19bdca8d8b113eab9d01066783589e55d94e6ebf)
```

### T201
```
- T201: added — from T020: Implement: a scan with a live process whose answer is inconclusive is not clean, so sweep cannot report success — src/software_factory/confinement.py
```

### T003
```
- T003: red approved (test tests/integration/test_confinement.py committed 4972a80c08809349945ca21036a0370b4a022f59)
```

### T005
```
- T005: red approved (test tests/integration/test_confinement.py committed 4972a80c08809349945ca21036a0370b4a022f59)
```

### T007
```
- T007: red approved (test tests/integration/test_confinement.py committed 4972a80c08809349945ca21036a0370b4a022f59)
```

### T009
```
- T009: red approved (test tests/integration/test_confinement.py committed 4972a80c08809349945ca21036a0370b4a022f59)
```

### T011
```
- T011: red approved (test tests/integration/test_confinement.py committed 4972a80c08809349945ca21036a0370b4a022f59)
```

### T013
```
- T013: red approved (test tests/integration/test_confinement.py committed 4972a80c08809349945ca21036a0370b4a022f59)
```

### T015
```
- T015: red approved (test tests/integration/test_confinement.py committed 4972a80c08809349945ca21036a0370b4a022f59)
```

### T017
```
- T017: red approved (test tests/integration/test_confinement.py committed 4972a80c08809349945ca21036a0370b4a022f59)
```

### T019
```
- T019: red approved (test tests/integration/test_confinement.py committed 4972a80c08809349945ca21036a0370b4a022f59)
```

### T021
```
- T021: red approved (test tests/integration/test_confinement.py committed 4972a80c08809349945ca21036a0370b4a022f59)
```

### T003/T004
```
- T003/T004: complete (commits 4972a80c08809349945ca21036a0370b4a022f59..4f8a003b080f033ce92c0f740ef882bd34c244c8, slice PR 1/confinement-module)
```

### T005/T006
```
- T005/T006: complete (commits 4972a80c08809349945ca21036a0370b4a022f59..4f8a003b080f033ce92c0f740ef882bd34c244c8, slice PR 1/confinement-module)
```

### T007/T008
```
- T007/T008: complete (commits 4972a80c08809349945ca21036a0370b4a022f59..4f8a003b080f033ce92c0f740ef882bd34c244c8, slice PR 1/confinement-module)
```

### T009/T010
```
- T009/T010: complete (commits 4972a80c08809349945ca21036a0370b4a022f59..4f8a003b080f033ce92c0f740ef882bd34c244c8, slice PR 1/confinement-module)
```

### T011/T012
```
- T011/T012: complete (commits 4972a80c08809349945ca21036a0370b4a022f59..4f8a003b080f033ce92c0f740ef882bd34c244c8, slice PR 1/confinement-module)
```

### T013/T014
```
- T013/T014: complete (commits 4972a80c08809349945ca21036a0370b4a022f59..4f8a003b080f033ce92c0f740ef882bd34c244c8, slice PR 1/confinement-module)
```

### T015/T016
```
- T015/T016: complete (commits 4972a80c08809349945ca21036a0370b4a022f59..4f8a003b080f033ce92c0f740ef882bd34c244c8, slice PR 1/confinement-module)
```

### T017/T018
```
- T017/T018: complete (commits 4972a80c08809349945ca21036a0370b4a022f59..4f8a003b080f033ce92c0f740ef882bd34c244c8, slice PR 1/confinement-module)
```

### T019/T020
```
- T019/T020: complete (commits 4972a80c08809349945ca21036a0370b4a022f59..4f8a003b080f033ce92c0f740ef882bd34c244c8, slice PR 1/confinement-module)
```

### T021/T022
```
- T021/T022: complete (commits 4972a80c08809349945ca21036a0370b4a022f59..4f8a003b080f033ce92c0f740ef882bd34c244c8, slice PR 1/confinement-module)
```

### T002
```
- T002: complete (commit 4f8a003b080f033ce92c0f740ef882bd34c244c8, skip-tdd in slice PR 1/confinement-module)
```

### T202
```
- T202: added — from T019: Write failing test: a test-owned child whose first sandbox_check answer is allowed for either path and every later answer is denied (it entered a sandbox mid-scan) is not reported by marked_processes — tests/integration/test_confinement.py::test_process_entering_a_sandbox…
- T202: red approved (test tests/integration/test_confinement.py committed a833fbc114cd5eb63d089a0142845707e75ac2fb)
```

### T203
```
- T203: added — from T020: Implement: ask sandbox_check about MARKER.not before MARKER (entering a sandbox is one-way, so the race cannot produce a match); run test_survivor_reports_processes_left 40 times — src/software_factory/confinement.py
```

### T204
```
- T204: added — from T019: Add coverage for behavior that already holds: parametrize the inconclusive-scan test over which path answers None, and assert a listed but reaped pid does not make a sweep unclean — tests/integration/test_confinement.py
- T204: pin hint (likely pin)
- T204: complete (commit 1a6767ee4f77ff1f07ab09040ce2bd4cd8a2faa8, skip-tdd in slice PR 1/confinement-module)
```

### T200/T201
```
- T200/T201: complete (commits 19bdca8d8b113eab9d01066783589e55d94e6ebf..5c28db0bd51a9e1ea3234672f4876cd92235539b, slice PR 1/confinement-module)
```

### T202/T203
```
- T202/T203: complete (commits a833fbc114cd5eb63d089a0142845707e75ac2fb..1a6767ee4f77ff1f07ab09040ce2bd4cd8a2faa8, slice PR 1/confinement-module)
```

### T025
```
- T025: pin hint (likely pin)
- T025: red approved (test tests/integration/test_local_git_verifier.py committed 992060f491cc69d4df061ebb590c6e4f3cc3d7d0)
```

### T026
```
- T026: pin hint (likely pin)
```

### T028
```
- T028: pin hint (likely pin)
```

### PR 1/verifier
```
- PR 1/verifier: slice started (mode simple, tasks T023/T024/T025/T026/T027/T028/T029/T030/T031/T032/T033/T034)
- PR 1/verifier: ruling U-20261224T022800Z-678b-007 (class plan-amendment, by controller, key PR 1/verifier:next-retry) The confinement contract omitted the next=retry that cli-output.md and T031 require for processes_left; added it. spec.md is unchanged.
- PR 1/verifier: ruling U-20261224T022800Z-678b-008 (class reviewer-override, by controller, key PR 1/verifier:red-citations) Both failed RED verdicts are citation gaps with no test change needed. T025's placement outside the data directory comes from plan.md and the task text. T031's next=retry co…
- PR 1/verifier: calibration — reviewer blocked / agent ruled (U-20261224T022800Z-678b-008)
- PR 1/verifier: ruling U-20261224T022800Z-678b-009 (class reviewer-override, by controller, key PR 1/verifier:r1-green) The GREEN review found no changed RED assertion. Its open points (a marker shared by all runs of an order, a swallowed assertion in the rewritten checkout test, four stale tests,…
- PR 1/verifier: slice closed (round 1)
- PR 1/verifier: ruling U-20261224T022800Z-678b-010 (class scope-add, by controller, key PR 1/verifier:r2-followups) Follow-ups the GREEN review of PR 1/verifier round 1 named: per-run marker names, shallow source repositories, no lazy fetch in factory git, and test-only updates and coverage.
- PR 1/verifier: ruling U-20261224T022800Z-678b-011 (class tasks-amendment, by controller, key PR 1/verifier:duplicate-adds) T211 to T216 are exact duplicates of T205 to T210: the controller re-ran the add after the first batch had partly succeeded. Removed T211 to T216 from tasks.md and the sideca…
- PR 1/verifier: slice started (mode simple, round 2, tasks T205/T217/T218/T206/T207/T208/T209/T210)
- PR 1/verifier: ruling U-20261224T022800Z-678b-012 (class tasks-amendment, by controller, key PR 1/verifier:r2-citations) T207 and T208 now also cite FR-010, which covers a command reading files beyond its checkout; T209 and T210 cite FR-010 and the new contract section on factory git.
- PR 1/verifier: ruling U-20261224T022800Z-678b-013 (class reviewer-override, by controller, key PR 1/verifier:r2-red-citations) Both failed RED verdicts are citation gaps with no test change needed. Citations fixed (U-20261224T022800Z-678b-012) and the two rules are now written in contracts/confin…
- PR 1/verifier: calibration — reviewer blocked / agent ruled (U-20261224T022800Z-678b-013)
- PR 1/verifier: slice closed (round 2)
```

### T023
```
- T023: red approved (test tests/integration/test_local_git_verifier.py committed 992060f491cc69d4df061ebb590c6e4f3cc3d7d0)
```

### T027
```
- T027: red approved (test tests/integration/test_factory_git_hardening.py committed 992060f491cc69d4df061ebb590c6e4f3cc3d7d0)
```

### T029
```
- T029: red approved (test tests/journeys/test_confinement_outcomes.py committed 992060f491cc69d4df061ebb590c6e4f3cc3d7d0)
```

### T031
```
- T031: red approved (test tests/journeys/test_confinement_outcomes.py committed 992060f491cc69d4df061ebb590c6e4f3cc3d7d0)
```

### T033
```
- T033: red approved (test tests/integration/test_confinement_takeover.py committed 992060f491cc69d4df061ebb590c6e4f3cc3d7d0)
```

### T023/T024
```
- T023/T024: complete (commits 992060f491cc69d4df061ebb590c6e4f3cc3d7d0..2f743a09c5d6e2cbd555bf7ad36fa4b699edf413, slice PR 1/verifier)
```

### T025/T026
```
- T025/T026: complete (commits 992060f491cc69d4df061ebb590c6e4f3cc3d7d0..2f743a09c5d6e2cbd555bf7ad36fa4b699edf413, slice PR 1/verifier)
```

### T027/T028
```
- T027/T028: complete (commits 992060f491cc69d4df061ebb590c6e4f3cc3d7d0..2f743a09c5d6e2cbd555bf7ad36fa4b699edf413, slice PR 1/verifier)
```

### T029/T030
```
- T029/T030: complete (commits 992060f491cc69d4df061ebb590c6e4f3cc3d7d0..2f743a09c5d6e2cbd555bf7ad36fa4b699edf413, slice PR 1/verifier)
```

### T031/T032
```
- T031/T032: complete (commits 992060f491cc69d4df061ebb590c6e4f3cc3d7d0..2f743a09c5d6e2cbd555bf7ad36fa4b699edf413, slice PR 1/verifier)
```

### T033/T034
```
- T033/T034: complete (commits 992060f491cc69d4df061ebb590c6e4f3cc3d7d0..2f743a09c5d6e2cbd555bf7ad36fa4b699edf413, slice PR 1/verifier)
```

### T205
```
- T205: added — from T023: Write failing test: two runs of one order use different marker files; one run's cleanup neither signals the other run's processes nor deletes its markers, and clean(order_id) sweeps every marker left in the order directory — tests/integration/test_verifier_runs.py::test_e…
- T205: red approved (test tests/integration/test_verifier_runs.py committed 7b2a36bfd83bef385375acd85d8065494195a2ab)
```

### T206
```
- T206: added — from T024: Implement: per-run marker names and a clean() that sweeps every marker left in the order directory — src/software_factory/verifiers/local_git.py
```

### T207
```
- T207: added — from T023: Write failing test: a shallow source repository verifies, and a symlinked shallow file is never followed into the command's checkout — tests/integration/test_verifier_runs.py::test_shallow_source_verifies
- T207: red approved (test tests/integration/test_verifier_runs.py committed 7b2a36bfd83bef385375acd85d8065494195a2ab)
```

### T208
```
- T208: added — from T024: Implement: copy the source's shallow list into the per-command repository, refusing a symlink and any line that is not an object id — src/software_factory/verifiers/local_git.py
```

### T209
```
- T209: added — from T027: Write failing test: factory git never lazy-fetches from a promisor remote named in the source repository's config (a canary uploadpack does not run) — tests/integration/test_verifier_runs.py::test_no_lazy_fetch
- T209: red approved (test tests/integration/test_verifier_runs.py committed 7b2a36bfd83bef385375acd85d8065494195a2ab)
```

### T210
```
- T210: added — from T028: Implement: GIT_NO_LAZY_FETCH=1 in the factory git environment — src/software_factory/verifiers/local_git.py
```

### T217
```
- T217: added — from T023: Update the four tests that still assume the old command environment and checkout path to the confinement contract, keeping their refusal assertions, and record is_dir() in FailingPopen and assert it outside pytest.raises — tests/integration/test_local_git_verifier.py
```

### T218
```
- T218: added — from T033: Add coverage for behavior that already holds: the old processes are gone before a rerun command starts (takeover sweep alone), clean() sweeps nothing under a failing self-test, another FactoryError from the verifier stays OUTPUTS_UNAVAILABLE, a leftover /tmp directory of …
```

### T205/T206
```
- T205/T206: complete (commits 7b2a36bfd83bef385375acd85d8065494195a2ab..3149738129cbf727f0b9c9d1bdfe0572d6d09d44, slice PR 1/verifier)
```

### T207/T208
```
- T207/T208: complete (commits 7b2a36bfd83bef385375acd85d8065494195a2ab..3149738129cbf727f0b9c9d1bdfe0572d6d09d44, slice PR 1/verifier)
```

### T209/T210
```
- T209/T210: complete (commits 7b2a36bfd83bef385375acd85d8065494195a2ab..3149738129cbf727f0b9c9d1bdfe0572d6d09d44, slice PR 1/verifier)
```

### T217/T218
```
- T217/T218: complete (commit 3149738129cbf727f0b9c9d1bdfe0572d6d09d44, skip-tdd in slice PR 1/verifier)
```

### PR 1/toolchain-directories-session-and-filters
```
- PR 1/toolchain-directories-session-and-filters: slice started (mode simple, tasks T035/T036/T037/T038/T039/T040/T041/T042/T043/T044/T045/T046/T047/T048)
- PR 1/toolchain-directories-session-and-filters: red fix round 1/5 (2 addressed, 0 open; agent a3cb52c8235d9716d)
- PR 1/toolchain-directories-session-and-filters: calibration — reviewer clean / no human (unattended)
- PR 1/toolchain-directories-session-and-filters: ruling U-20261224T022800Z-678b-014 (class reviewer-override, by controller, key PR 1/toolchain-directories-session-and-filters:override) GREEN review verdict Needs fixes. Both Important items (a repository filter can still run in the leftover commit…
- PR 1/toolchain-directories-session-and-filters: slice closed (round 1)
- PR 1/toolchain-directories-session-and-filters: ruling U-20261224T022800Z-678b-015 (class scope-add, by controller, key PR 1/toolchain-directories-session-and-filters:scope3) Add two RED/GREEN pairs for the GREEN review's two Important findings, and one test-only task for the three tests outside …
- PR 1/toolchain-directories-session-and-filters: slice started (mode simple, round 2, tasks T219/T220/T221/T222/T224)
- PR 1/toolchain-directories-session-and-filters: calibration — reviewer clean / no human (unattended)
- PR 1/toolchain-directories-session-and-filters: slice closed (round 2)
```

### T035
```
- T035: red approved (test tests/journeys/test_toolchain_dirs.py committed 40cfb8e98102fda1d33d42de7af55e8fca2eb9ae)
```

### T037
```
- T037: red approved (test tests/journeys/test_toolchain_dirs.py committed 40cfb8e98102fda1d33d42de7af55e8fca2eb9ae)
```

### T039
```
- T039: red approved (test tests/journeys/test_toolchain_dirs.py committed 40cfb8e98102fda1d33d42de7af55e8fca2eb9ae)
```

### T041
```
- T041: red approved (test tests/unit/test_claude_local_args.py committed 40cfb8e98102fda1d33d42de7af55e8fca2eb9ae)
```

### T043
```
- T043: red approved (test tests/integration/test_leftover_commit_hardening.py committed 40cfb8e98102fda1d33d42de7af55e8fca2eb9ae)
```

### T045
```
- T045: red approved (test tests/journeys/test_git_filter_refusal.py committed 40cfb8e98102fda1d33d42de7af55e8fca2eb9ae)
```

### T047
```
- T047: red approved (test tests/journeys/test_git_filter_refusal.py committed 40cfb8e98102fda1d33d42de7af55e8fca2eb9ae)
```

### T035/T036
```
- T035/T036: complete (commits 40cfb8e98102fda1d33d42de7af55e8fca2eb9ae..a1ab97864dd6f4bb5aa7d8b7ec174e4abd1c4fbf, slice PR 1/toolchain-directories-session-and-filters)
```

### T037/T038
```
- T037/T038: complete (commits 40cfb8e98102fda1d33d42de7af55e8fca2eb9ae..a1ab97864dd6f4bb5aa7d8b7ec174e4abd1c4fbf, slice PR 1/toolchain-directories-session-and-filters)
```

### T039/T040
```
- T039/T040: complete (commits 40cfb8e98102fda1d33d42de7af55e8fca2eb9ae..a1ab97864dd6f4bb5aa7d8b7ec174e4abd1c4fbf, slice PR 1/toolchain-directories-session-and-filters)
```

### T041/T042
```
- T041/T042: complete (commits 40cfb8e98102fda1d33d42de7af55e8fca2eb9ae..a1ab97864dd6f4bb5aa7d8b7ec174e4abd1c4fbf, slice PR 1/toolchain-directories-session-and-filters)
```

### T043/T044
```
- T043/T044: complete (commits 40cfb8e98102fda1d33d42de7af55e8fca2eb9ae..a1ab97864dd6f4bb5aa7d8b7ec174e4abd1c4fbf, slice PR 1/toolchain-directories-session-and-filters)
```

### T045/T046
```
- T045/T046: complete (commits 40cfb8e98102fda1d33d42de7af55e8fca2eb9ae..a1ab97864dd6f4bb5aa7d8b7ec174e4abd1c4fbf, slice PR 1/toolchain-directories-session-and-filters)
```

### T047/T048
```
- T047/T048: complete (commits 40cfb8e98102fda1d33d42de7af55e8fca2eb9ae..a1ab97864dd6f4bb5aa7d8b7ec174e4abd1c4fbf, slice PR 1/toolchain-directories-session-and-filters)
```

### T219
```
- T219: added — from T043: Write failing test: a repository filter hidden behind an onbranch conditional include, or added after seal, does not run in the leftover commit even when the run writes a matching .gitattributes (canary not created) — tests/integration/test_leftover_commit_hardening.py::t…
- T219: red approved (test tests/integration/test_leftover_commit_hardening.py committed edef905320524f7444312ca10e8e11aaa4974d13)
```

### T220
```
- T220: added — from T044: Implement: the leftover commit's git never runs a repository filter (check the run worktree's effective config and refuse or override every filter.*.clean, smudge and process) and sets GIT_NO_LAZY_FETCH=1 — src/software_factory/runners/claude_local_control.py and src/soft…
```

### T221
```
- T221: added — from T045: Write failing test: a repository that git cannot read (corrupt .git/config) is refused at order new, while a directory that is not a git repository is still accepted — tests/journeys/test_git_filter_refusal.py::test_unreadable_repository_refused
- T221: red approved (test tests/journeys/test_git_filter_refusal.py committed edef905320524f7444312ca10e8e11aaa4974d13)
```

### T222
```
- T222: added — from T046: Implement: the filter check treats only a non-repository as having no filters and refuses when git fails for any other reason — src/software_factory/verifiers/local_git.py
```

### T224
```
- T224: added — from T036: Update the three tests that pin the old run_commands parameters, sealed request fields and leftover-commit environment to include toolchain_dirs and the git config variables, keeping their other assertions — tests/unit/test_fake_verifier.py, tests/unit/test_seal.py and te…
- T224: complete (commit 16bc112799fb99c91948731bfff1e2efa849ed6a, skip-tdd in slice PR 1/toolchain-directories-session-and-filters)
```

### T219/T220
```
- T219/T220: complete (commits edef905320524f7444312ca10e8e11aaa4974d13..16bc112799fb99c91948731bfff1e2efa849ed6a, slice PR 1/toolchain-directories-session-and-filters)
```

### T221/T222
```
- T221/T222: complete (commits edef905320524f7444312ca10e8e11aaa4974d13..16bc112799fb99c91948731bfff1e2efa849ed6a, slice PR 1/toolchain-directories-session-and-filters)
```

### PR 1/docs-and-gates
```
- PR 1/docs-and-gates: slice started (mode simple, tasks T049/T050/T051)
- PR 1/docs-and-gates: calibration — reviewer clean / no human (unattended)
- PR 1/docs-and-gates: ruling U-20261224T022800Z-678b-016 (class reviewer-override, by controller, key PR1-docs:override) GREEN review verdict Needs fixes: two README claims were wrong. The producer corrected both and the minor wording, and the controller checked the diff. The read bypass doubt was…
- PR 1/docs-and-gates: slice closed (round 1)
```

### T049
```
- T049: red approved (test tests/contract/test_sc_coverage.py committed fc023e4edc53643d76707c31059dad30808ac61b)
```

### T049/T050
```
- T049/T050: complete (commits fc023e4edc53643d76707c31059dad30808ac61b..4bdb6b65f4c5ab414df30c10e7b75cbe0285af06, slice PR 1/docs-and-gates)
```

### T051
```
- T051: complete (commit 4bdb6b65f4c5ab414df30c10e7b75cbe0285af06, skip-tdd in slice PR 1/docs-and-gates)
```

### T052
```
- T052: verified (check exit 0, tree db7b3e1338d8e84e725a75178134db507df34708, log sha256 1178d5400e95c3c41e9da43e0bc33b7cf760ad4608b24813d5d791a4160cbd0f)
```

### T001
```
- T001: parked (reason attest)
```

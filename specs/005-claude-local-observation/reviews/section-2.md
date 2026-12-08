# Review record — 005-claude-local-observation, section 2

Mode: unknown — no run record

Tasks: T008-T024, T098-T101, T025-T039

## Reconciliation
- none

## Rulings
- U-20261208T011001Z-a56a-001 (class tasks-amendment, PR 2/port-fake-and-stand-in, by controller) T008 renames FakeRunner.release to open_launch_gate, and one of its files, tests/unit/test_fake_runner.py, is also the RED test file of T009, which the GREEN half may not edit. T008's edit to that one file therefore lands in the RED commit (the RED writer renames the launch-gate calls there, so tho…
- U-20261208T011001Z-a56a-002 (class reviewer-override, PR 2/port-fake-and-stand-in, by controller) The RED review's one Important finding is a citation gap, not a test defect: T009 cites FR-002, but its Poll and Outputs field assertions come from FR-003 and FR-005, and the fake runner's logging and scripting come from the T009 task text. The reviewer found no mechanical defect and proposes no te…
- U-20261208T011001Z-a56a-003 (class reviewer-override, PR 2/handle-check-and-poll, by controller) The RED review's two Important findings are citation gaps, not test defects, and neither proposes a test change. T013's unsafe order id case is required by the T013 task text and contracts/runner-observation.md ("Input check, all four") although FR-002 names only the handle. T019's symlink case is …
- U-20261208T011001Z-a56a-004 (class tasks-amendment, PR 2/handle-check-and-poll, by controller) T016 is a GREEN task that also adds the poll cases to two tests in tests/integration/test_claude_local_text.py, which is one of its target paths. The slice implementer may not touch any test file, so it left that part undone. A separate test-writing agent adds the two tests; they pin behaviour the …
- U-20261208T011001Z-a56a-005 (class reviewer-override, PR 2/cancel, by controller) One Important finding stays open after fix round 1 and no test edit can close it: T025's bounded lock waits come from contracts/runner-observation.md "Bounds", while the cited FR-016 only bounds commands. The assertions are correct and match the approved plan, so the test is accepted and spec.md is…
- U-20261208T011001Z-a56a-006 (class reviewer-override, PR 2/cancel, by controller) The GREEN re-review found all three safety findings addressed and left one item open only because no passing run had been seen: 10 cancel tests fail inside the command sandbox, where an ancestor process cannot be inspected and cancel now refuses to signal. The controller ran the release, text and p…
- U-20261208T011001Z-a56a-007 (class reviewer-override, PR 2/collect-the-factory-s-commit, by controller) The two Important findings are citation gaps with no test defect: the exact commit message comes from the T027 task text and research R4, and collect's refusal of a symlinked path or a rejected launch description comes from contracts/runner-observation.md and the T031 and T032 task text, while FR-0…
- U-20261208T011001Z-a56a-008 (class plan-amendment, PR 2/collect-the-factory-s-commit, by controller) research.md R4 and T028 give core.hooksPath=/dev/null and --no-verify as the way the factory's commit runs no hook. git 2.54 and later also run hooks defined in configuration (hook.&lt;name&gt;.event and command), which those flags do not stop; verified on git 2.56.1, where a post-commit and prepare-comm…
- U-20261208T011001Z-a56a-009 (class tasks-amendment, PR 2/release, by controller) T034's implementer reported three behaviours of release that no approved test pins: the hook-disabling arguments on git worktree remove, the second symlink check just before it, and both locks. The approved RED file may not change in the GREEN half, so one test for each is added to tests/integratio…

## Parked
- none

## Stuck
- none

## Samples
- sample U-20261208T011001Z-a56a-007 (class reviewer-override, PR 2/collect-the-factory-s-commit)
- sample U-20261208T011001Z-a56a-008 (class plan-amendment, PR 2/collect-the-factory-s-commit)
- sample U-20261208T011001Z-a56a-001 (class tasks-amendment, PR 2/port-fake-and-stand-in)

## Ledger
### T008
```
- T008: parked (reason preflight-setup)
- T008: unparked (by human)
- T008: complete (commit fa544c144298777f8166bb61b8a60879f625f03b, skip-tdd in slice PR 2/port-fake-and-stand-in)
```

### PR 2/port-fake-and-stand-in
```
- PR 2/port-fake-and-stand-in: slice started (mode simple, tasks T008/T009/T010/T011/T012)
- PR 2/port-fake-and-stand-in: ruling U-20261208T011001Z-a56a-001 (class tasks-amendment, by controller, key PR 2/port-fake-and-stand-in:t008-red-file) T008 renames FakeRunner.release to open_launch_gate, and one of its files, tests/unit/test_fake_runner.py, is also the RED test file of T009, which…
- PR 2/port-fake-and-stand-in: ruling U-20261208T011001Z-a56a-002 (class reviewer-override, by controller, key PR 2/port-fake-and-stand-in:red-citation) The RED review's one Important finding is a citation gap, not a test defect: T009 cites FR-002, but its Poll and Outputs field assertions come fro…
- PR 2/port-fake-and-stand-in: calibration — reviewer parked / agent ruled (U-20261208T011001Z-a56a-002)
- PR 2/port-fake-and-stand-in: green clean (reviewer approved, 0 findings)
- PR 2/port-fake-and-stand-in: slice closed (round 1)
```

### T009
```
- T009: red approved (test tests/unit/test_fake_runner.py committed 39673aae424635ba56b7d6fb2186511b39cbbfe5)
```

### T011
```
- T011: red approved (test tests/unit/test_claude_stub.py committed 39673aae424635ba56b7d6fb2186511b39cbbfe5)
```

### T009/T010
```
- T009/T010: complete (commits 39673aae424635ba56b7d6fb2186511b39cbbfe5..fa544c144298777f8166bb61b8a60879f625f03b, slice PR 2/port-fake-and-stand-in)
```

### T011/T012
```
- T011/T012: complete (commits 39673aae424635ba56b7d6fb2186511b39cbbfe5..fa544c144298777f8166bb61b8a60879f625f03b, slice PR 2/port-fake-and-stand-in)
```

### T017
```
- T017: pin hint (likely pin)
- T017: red approved (test tests/integration/test_observation_poll.py committed b7e3ac66e0b15bcddb92684e83256990a8128c75)
```

### T018
```
- T018: pin hint (likely pin)
```

### PR 2/handle-check-and-poll
```
- PR 2/handle-check-and-poll: slice started (mode simple, tasks T013/T014/T015/T016/T017/T018/T019/T020)
- PR 2/handle-check-and-poll: ruling U-20261208T011001Z-a56a-003 (class reviewer-override, by controller, key PR 2/handle-check-and-poll:red-citation) The RED review's two Important findings are citation gaps, not test defects, and neither proposes a test change. T013's unsafe order id case is requ…
- PR 2/handle-check-and-poll: calibration — reviewer parked / agent ruled (U-20261208T011001Z-a56a-003)
- PR 2/handle-check-and-poll: ruling U-20261208T011001Z-a56a-004 (class tasks-amendment, by controller, key PR 2/handle-check-and-poll:t016-text-cases) T016 is a GREEN task that also adds the poll cases to two tests in tests/integration/test_claude_local_text.py, which is one of its target paths. T…
- PR 2/handle-check-and-poll: green clean (reviewer approved, 0 findings)
- PR 2/handle-check-and-poll: slice closed (round 1)
```

### T013
```
- T013: red approved (test tests/integration/test_observation_poll.py committed b7e3ac66e0b15bcddb92684e83256990a8128c75)
```

### T015
```
- T015: red approved (test tests/integration/test_observation_poll.py committed b7e3ac66e0b15bcddb92684e83256990a8128c75)
```

### T019
```
- T019: red approved (test tests/integration/test_observation_poll.py committed b7e3ac66e0b15bcddb92684e83256990a8128c75)
```

### T013/T014
```
- T013/T014: complete (commits b7e3ac66e0b15bcddb92684e83256990a8128c75..4e4d9ff39e9d667ad253c2c56bb053828a4da7f9, slice PR 2/handle-check-and-poll)
```

### T015/T016
```
- T015/T016: complete (commits b7e3ac66e0b15bcddb92684e83256990a8128c75..4e4d9ff39e9d667ad253c2c56bb053828a4da7f9, slice PR 2/handle-check-and-poll)
```

### T017/T018
```
- T017/T018: complete (commits b7e3ac66e0b15bcddb92684e83256990a8128c75..4e4d9ff39e9d667ad253c2c56bb053828a4da7f9, slice PR 2/handle-check-and-poll)
```

### T019/T020
```
- T019/T020: complete (commits b7e3ac66e0b15bcddb92684e83256990a8128c75..4e4d9ff39e9d667ad253c2c56bb053828a4da7f9, slice PR 2/handle-check-and-poll)
```

### PR 2/cancel
```
- PR 2/cancel: slice started (mode simple, tasks T021/T022/T023/T024/T098/T099/T100/T101/T025/T026)
- PR 2/cancel: red fix round 1/5 (2 addressed, 1 open; agent a6b616cda4417e2cd)
- PR 2/cancel: ruling U-20261208T011001Z-a56a-005 (class reviewer-override, by controller, key PR 2/cancel:red-citation) One Important finding stays open after fix round 1 and no test edit can close it: T025's bounded lock waits come from contracts/runner-observation.md "Bounds", while the cited FR…
- PR 2/cancel: calibration — reviewer parked / agent ruled (U-20261208T011001Z-a56a-005)
- PR 2/cancel: green fix round 2/5 (2 addressed, 0 open; agent ad557cd62974ecd59)
- PR 2/cancel: ruling U-20261208T011001Z-a56a-006 (class reviewer-override, by controller, key PR 2/cancel:green-unsandboxed) The GREEN re-review found all three safety findings addressed and left one item open only because no passing run had been seen: 10 cancel tests fail inside the command sandb…
- PR 2/cancel: slice closed (round 1)
```

### T021
```
- T021: red approved (test tests/integration/test_observation_release.py committed c36e9f4cb1865f3c85cc716b7749085a385a219a)
```

### T023
```
- T023: red approved (test tests/integration/test_observation_release.py committed c36e9f4cb1865f3c85cc716b7749085a385a219a)
```

### T098
```
- T098: red approved (test tests/integration/test_observation_release.py committed c36e9f4cb1865f3c85cc716b7749085a385a219a)
```

### T100
```
- T100: red approved (test tests/integration/test_observation_release.py committed c36e9f4cb1865f3c85cc716b7749085a385a219a)
```

### T025
```
- T025: red approved (test tests/integration/test_observation_release.py committed c36e9f4cb1865f3c85cc716b7749085a385a219a)
```

### T021/T022
```
- T021/T022: complete (commits c36e9f4cb1865f3c85cc716b7749085a385a219a..56b55a0f83673ce4be9783c567b6c58cc9f7a6dd, slice PR 2/cancel)
```

### T023/T024
```
- T023/T024: complete (commits c36e9f4cb1865f3c85cc716b7749085a385a219a..56b55a0f83673ce4be9783c567b6c58cc9f7a6dd, slice PR 2/cancel)
```

### T098/T099
```
- T098/T099: complete (commits c36e9f4cb1865f3c85cc716b7749085a385a219a..56b55a0f83673ce4be9783c567b6c58cc9f7a6dd, slice PR 2/cancel)
```

### T100/T101
```
- T100/T101: complete (commits c36e9f4cb1865f3c85cc716b7749085a385a219a..56b55a0f83673ce4be9783c567b6c58cc9f7a6dd, slice PR 2/cancel)
```

### T025/T026
```
- T025/T026: complete (commits c36e9f4cb1865f3c85cc716b7749085a385a219a..56b55a0f83673ce4be9783c567b6c58cc9f7a6dd, slice PR 2/cancel)
```

### PR 2/collect-the-factory-s-commit
```
- PR 2/collect-the-factory-s-commit: slice started (mode simple, tasks T027/T028/T029/T030/T031/T032)
- PR 2/collect-the-factory-s-commit: ruling U-20261208T011001Z-a56a-007 (class reviewer-override, by controller, key PR 2/collect-the-factory-s-commited-citation) The two Important findings are citation gaps with no test defect: the exact commit message comes from the T027 task text and research R4…
- PR 2/collect-the-factory-s-commit: calibration — reviewer parked / agent ruled (U-20261208T011001Z-a56a-007)
- PR 2/collect-the-factory-s-commit: ruling U-20261208T011001Z-a56a-008 (class plan-amendment, by controller, key PR 2/collect-the-factory-s-commitonfigured-hooks) research.md R4 and T028 give core.hooksPath=/dev/null and --no-verify as the way the factory's commit runs no hook. git 2.54 and later …
- PR 2/collect-the-factory-s-commit: green fix round 1/5 (1 addressed, 0 open; agent a0fda24487d316770)
- PR 2/collect-the-factory-s-commit: green clean (reviewer approved, 0 findings)
- PR 2/collect-the-factory-s-commit: slice closed (round 1)
```

### T027
```
- T027: red approved (test tests/integration/test_observation_commit.py committed f5575d027b603a61b7ffbb93366a0d3178019a37)
```

### T029
```
- T029: red approved (test tests/integration/test_observation_commit.py committed f5575d027b603a61b7ffbb93366a0d3178019a37)
```

### T031
```
- T031: red approved (test tests/integration/test_observation_commit.py committed f5575d027b603a61b7ffbb93366a0d3178019a37)
```

### T027/T028
```
- T027/T028: complete (commits f5575d027b603a61b7ffbb93366a0d3178019a37..bb063815c033dba5a8f67941c66a0f2fc34933a8, slice PR 2/collect-the-factory-s-commit)
```

### T029/T030
```
- T029/T030: complete (commits f5575d027b603a61b7ffbb93366a0d3178019a37..bb063815c033dba5a8f67941c66a0f2fc34933a8, slice PR 2/collect-the-factory-s-commit)
```

### T031/T032
```
- T031/T032: complete (commits f5575d027b603a61b7ffbb93366a0d3178019a37..bb063815c033dba5a8f67941c66a0f2fc34933a8, slice PR 2/collect-the-factory-s-commit)
```

### PR 2/release
```
- PR 2/release: slice started (mode simple, tasks T033/T034/T035/T036/T037/T038)
- PR 2/release: red fix round 1/5 (2 addressed, 0 open; agent a2bb8e90b0664c711)
- PR 2/release: calibration — reviewer clean / no human (unattended)
- PR 2/release: ruling U-20261208T011001Z-a56a-009 (class tasks-amendment, by controller, key PR 2/release:gap-tests) T034's implementer reported three behaviours of release that no approved test pins: the hook-disabling arguments on git worktree remove, the second symlink check just before it, and…
- PR 2/release: green approved (3 Minor open: second symlink check could sit closer to removal; a process left by a done session could still swap the checkout for a link; release does not check the root's on-disk spelling as cancel does)
- PR 2/release: slice closed (round 1)
```

### T033
```
- T033: red approved (test tests/integration/test_observation_release.py committed 0ffed313d2172ac33cebb2fc828fb20cca98becf)
```

### T035
```
- T035: red approved (test tests/integration/test_observation_release.py committed 0ffed313d2172ac33cebb2fc828fb20cca98becf)
```

### T037
```
- T037: red approved (test tests/integration/test_observation_release.py committed 0ffed313d2172ac33cebb2fc828fb20cca98becf)
```

### T033/T034
```
- T033/T034: complete (commits 0ffed313d2172ac33cebb2fc828fb20cca98becf..468e551b88648995c540e29632f435ac09af9b11, slice PR 2/release)
```

### T035/T036
```
- T035/T036: complete (commits 0ffed313d2172ac33cebb2fc828fb20cca98becf..468e551b88648995c540e29632f435ac09af9b11, slice PR 2/release)
```

### T037/T038
```
- T037/T038: complete (commits 0ffed313d2172ac33cebb2fc828fb20cca98becf..468e551b88648995c540e29632f435ac09af9b11, slice PR 2/release)
```

### T039
```
- T039: verified (check exit 0, tree 3dc07c936bb6c229636fde0608db53835987259b, log sha256 7971128554d306b415bfcef598b3f0d4f4673be48bea9cfcb2297d133294ff9e)
```

# Review record — 006-verification-results, section 2

Mode: unattended (runs R-20261210T055945Z-abe4): 2 agent rulings

Tasks: T033-T060

## Reconciliation
- none

## Rulings
- U-20261210T055945Z-abe4-001 (class reviewer-override, PR 2/port-and-fake, by controller) RED review marked T033 not clean for one reason: some assertions are not covered by the text of FR-017 or FR-005a. They come from the T033 task text and contracts/verifier-port.md, both part of the approved documents, and no test code needs to change, so the loop proceeds. Follow-up for the owner: …
- U-20261210T055945Z-abe4-002 (class reviewer-override, PR 2/verify-commands, by controller) RED review marked T041 not clean for one reason: its duration_ms assertions are not covered by the text of FR-004, the only anchor cited. The T041 task text requires them and FR-007 and FR-010 support them; no test code needs to change, so the loop proceeds. Follow-ups for the owner: add FR-007 or …

## Parked
- PR 2/invalid-predicates-precedence-and-errors: producer-blocked (dependents T060-T085, T125-T126, T086-T124)

## Stuck
- none

## Samples
- sample U-20261210T055945Z-abe4-001 (class reviewer-override, PR 2/port-and-fake)
- sample U-20261210T055945Z-abe4-002 (class reviewer-override, PR 2/verify-commands)

## Ledger
### PR 2/port-and-fake
```
- PR 2/port-and-fake: slice started (mode simple, tasks T033/T034)
- PR 2/port-and-fake: ruling U-20261210T055945Z-abe4-001 (class reviewer-override, by controller, key PR2-port-and-fake-red-override) RED review marked T033 not clean for one reason: some assertions are not covered by the text of FR-017 or FR-005a. They come from the T033 task text and contracts/ve…
- PR 2/port-and-fake: calibration — reviewer parked / agent ruled (U-20261210T055945Z-abe4-001)
- PR 2/port-and-fake: green fix round 1/5 (1 addressed, 0 open; agent a9e3bb670803ff638)
- PR 2/port-and-fake: slice closed (round 1)
```

### T033
```
- T033: red approved (test tests/unit/test_fake_verifier.py committed c7816253d1e26cf452c249620b7ce8bed804b391)
```

### T033/T034
```
- T033/T034: complete (commits c7816253d1e26cf452c249620b7ce8bed804b391..b4001380c41f2236b75162f59d5717ab22302e4c, slice PR 2/port-and-fake)
```

### PR 2/decision-skeleton-and-properties
```
- PR 2/decision-skeleton-and-properties: slice started (mode simple, tasks T035/T036)
- PR 2/decision-skeleton-and-properties: calibration — reviewer clean / no human (unattended)
- PR 2/decision-skeleton-and-properties: slice closed (round 1)
```

### T035
```
- T035: red approved (test tests/unit/test_verification_checks.py committed 7e074cd695b68f21932faca48bc0cd3db5161753)
```

### T035/T036
```
- T035/T036: complete (commits 7e074cd695b68f21932faca48bc0cd3db5161753..8d7b39b9c09073ee4c1a858530d912e914e189da, slice PR 2/decision-skeleton-and-properties)
```

### PR 2/branch-and-commits
```
- PR 2/branch-and-commits: slice started (mode simple, tasks T037/T038/T039/T040)
- PR 2/branch-and-commits: calibration — reviewer clean / no human (unattended)
- PR 2/branch-and-commits: slice closed (round 1)
```

### T037
```
- T037: red approved (test tests/unit/test_verification_checks.py committed c2fc6eec17316946ccc0204ea0efedea4eecc1c1)
```

### T039
```
- T039: red approved (test tests/unit/test_verification_checks.py committed c2fc6eec17316946ccc0204ea0efedea4eecc1c1)
```

### T037/T038
```
- T037/T038: complete (commits c2fc6eec17316946ccc0204ea0efedea4eecc1c1..8e4f968198f7d76b57da14298dfb1988a45d25b7, slice PR 2/branch-and-commits)
```

### T039/T040
```
- T039/T040: complete (commits c2fc6eec17316946ccc0204ea0efedea4eecc1c1..8e4f968198f7d76b57da14298dfb1988a45d25b7, slice PR 2/branch-and-commits)
```

### PR 2/verify-commands
```
- PR 2/verify-commands: slice started (mode simple, tasks T041/T042/T043/T044/T045/T046)
- PR 2/verify-commands: ruling U-20261210T055945Z-abe4-002 (class reviewer-override, by controller, key PR2-verify-commands-red-override) RED review marked T041 not clean for one reason: its duration_ms assertions are not covered by the text of FR-004, the only anchor cited. The T041 task text requ…
- PR 2/verify-commands: calibration — reviewer parked / agent ruled (U-20261210T055945Z-abe4-002)
- PR 2/verify-commands: slice closed (round 1)
```

### T041
```
- T041: red approved (test tests/unit/test_verification_checks.py committed 08735a4a4da6b015f5d900b2ac23e64174980ed3)
```

### T043
```
- T043: red approved (test tests/unit/test_verification_checks.py committed 08735a4a4da6b015f5d900b2ac23e64174980ed3)
```

### T045
```
- T045: red approved (test tests/unit/test_verification_checks.py committed 08735a4a4da6b015f5d900b2ac23e64174980ed3)
```

### T041/T042
```
- T041/T042: complete (commits 08735a4a4da6b015f5d900b2ac23e64174980ed3..5faaf5338e271aecd50940b95a3deca53d941d8a, slice PR 2/verify-commands)
```

### T043/T044
```
- T043/T044: complete (commits 08735a4a4da6b015f5d900b2ac23e64174980ed3..5faaf5338e271aecd50940b95a3deca53d941d8a, slice PR 2/verify-commands)
```

### T045/T046
```
- T045/T046: complete (commits 08735a4a4da6b015f5d900b2ac23e64174980ed3..5faaf5338e271aecd50940b95a3deca53d941d8a, slice PR 2/verify-commands)
```

### PR 2/tasks-report-and-pr
```
- PR 2/tasks-report-and-pr: slice started (mode simple, tasks T047/T048/T049/T050/T051/T052)
- PR 2/tasks-report-and-pr: calibration — reviewer clean / no human (unattended)
- PR 2/tasks-report-and-pr: slice closed (round 1)
```

### T047
```
- T047: red approved (test tests/unit/test_verification_checks.py committed 843327e840a446c90c603f81c8a3682555e9db4f)
```

### T049
```
- T049: red approved (test tests/unit/test_verification_checks.py committed 843327e840a446c90c603f81c8a3682555e9db4f)
```

### T051
```
- T051: red approved (test tests/unit/test_verification_checks.py committed 843327e840a446c90c603f81c8a3682555e9db4f)
```

### T047/T048
```
- T047/T048: complete (commits 843327e840a446c90c603f81c8a3682555e9db4f..b5e7d0b0b160821e48676ed78a2cd00e342f8f77, slice PR 2/tasks-report-and-pr)
```

### T049/T050
```
- T049/T050: complete (commits 843327e840a446c90c603f81c8a3682555e9db4f..b5e7d0b0b160821e48676ed78a2cd00e342f8f77, slice PR 2/tasks-report-and-pr)
```

### T051/T052
```
- T051/T052: complete (commits 843327e840a446c90c603f81c8a3682555e9db4f..b5e7d0b0b160821e48676ed78a2cd00e342f8f77, slice PR 2/tasks-report-and-pr)
```

### PR 2/invalid-predicates-precedence-and-errors
```
- PR 2/invalid-predicates-precedence-and-errors: slice started (mode simple, tasks T053/T054/T055/T056/T057/T058/T059)
- PR 2/invalid-predicates-precedence-and-errors: slice parked (round 1, reason producer-blocked)
```

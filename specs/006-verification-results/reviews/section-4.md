# Review record — 006-verification-results, section 4

Mode: unattended (runs R-20261210T233615Z-379d): 1 agent rulings

Tasks: T125-T126, T086-T111

## Reconciliation
- report: PR 4/end-to-end-on-a-real-repository producer dispatch at 2026-12-11T03:04:27Z has no report

## Rulings
- U-20261210T233615Z-379d-002 (class reviewer-override, PR 4/claims-concurrency-and-crashes, by controller) RED review marked T094 not clean on traceability only: that a claim sweeps leftover checkouts with clean is in contracts/core-operations.md, plan.md and the T095 task text, all approved documents, and not in the FR-009 or SC-004 text. No assertion needs to change, so the loop proceeds. Follow-up fo…

## Parked
- none

## Stuck
- none

## Samples
- sample U-20261210T233615Z-379d-002 (class reviewer-override, PR 4/claims-concurrency-and-crashes)

## Ledger
### PR 4/refusals-and-wiring
```
- PR 4/refusals-and-wiring: slice started (mode simple, tasks T125/T126/T086/T087)
- PR 4/refusals-and-wiring: calibration — reviewer clean / no human (unattended)
- PR 4/refusals-and-wiring: slice closed (round 1)
```

### T125
```
- T125: red approved (test tests/unit/test_actors.py committed 770bec63034301773c3117a826eefcc85dd78c83)
```

### T086
```
- T086: red approved (test tests/integration/test_verify_order.py committed 770bec63034301773c3117a826eefcc85dd78c83)
```

### T125/T126
```
- T125/T126: complete (commits 770bec63034301773c3117a826eefcc85dd78c83..9321f20e5ccec3655c95c455da27b55a289bf8ad, slice PR 4/refusals-and-wiring)
```

### T086/T087
```
- T086/T087: complete (commits 770bec63034301773c3117a826eefcc85dd78c83..9321f20e5ccec3655c95c455da27b55a289bf8ad, slice PR 4/refusals-and-wiring)
```

### PR 4/the-verdict
```
- PR 4/the-verdict: slice started (mode simple, tasks T088/T089/T090/T091/T092/T093)
- PR 4/the-verdict: calibration — reviewer clean / no human (unattended)
- PR 4/the-verdict: green fix round 1/5 (1 addressed, 0 open; agent a768778e348b24225)
- PR 4/the-verdict: slice closed (round 1)
```

### T088
```
- T088: red approved (test tests/integration/test_verify_order.py committed 83447872523a1dd90cbdf78571f248e7557a55e4)
```

### T090
```
- T090: red approved (test tests/integration/test_verify_order.py committed 83447872523a1dd90cbdf78571f248e7557a55e4)
```

### T092
```
- T092: red approved (test tests/integration/test_verify_order.py committed 83447872523a1dd90cbdf78571f248e7557a55e4)
```

### T088/T089
```
- T088/T089: complete (commits 83447872523a1dd90cbdf78571f248e7557a55e4..5070a32370c4f9e1567ce6d7d6db22fa7a13aa0a, slice PR 4/the-verdict)
```

### T090/T091
```
- T090/T091: complete (commits 83447872523a1dd90cbdf78571f248e7557a55e4..5070a32370c4f9e1567ce6d7d6db22fa7a13aa0a, slice PR 4/the-verdict)
```

### T092/T093
```
- T092/T093: complete (commits 83447872523a1dd90cbdf78571f248e7557a55e4..5070a32370c4f9e1567ce6d7d6db22fa7a13aa0a, slice PR 4/the-verdict)
```

### PR 4/claims-concurrency-and-crashes
```
- PR 4/claims-concurrency-and-crashes: slice started (mode simple, tasks T094/T095/T096/T097/T098/T099)
- PR 4/claims-concurrency-and-crashes: ruling U-20261210T233615Z-379d-002 (class reviewer-override, by controller, key PR4-claims-concurrency-and-crashes-red-override) RED review marked T094 not clean on traceability only: that a claim sweeps leftover checkouts with clean is in contracts/core-opera…
- PR 4/claims-concurrency-and-crashes: calibration — reviewer parked / agent ruled (U-20261210T233615Z-379d-002)
- PR 4/claims-concurrency-and-crashes: green fix round 1/5 (1 addressed, 0 open; agent ab6bcb49e5eda388d)
- PR 4/claims-concurrency-and-crashes: slice closed (round 1)
```

### T094
```
- T094: red approved (test tests/integration/test_verify_concurrency.py committed c6e9fbeb1234dbfe880534c97d2cae885199beca)
```

### T096
```
- T096: red approved (test tests/integration/test_verify_concurrency.py committed c6e9fbeb1234dbfe880534c97d2cae885199beca)
```

### T098
```
- T098: red approved (test tests/integration/test_verify_concurrency.py committed c6e9fbeb1234dbfe880534c97d2cae885199beca)
```

### T094/T095
```
- T094/T095: complete (commits c6e9fbeb1234dbfe880534c97d2cae885199beca..d7ea7446bd30231a9ef78462ae3be92881eef17a, slice PR 4/claims-concurrency-and-crashes)
```

### T096/T097
```
- T096/T097: complete (commits c6e9fbeb1234dbfe880534c97d2cae885199beca..d7ea7446bd30231a9ef78462ae3be92881eef17a, slice PR 4/claims-concurrency-and-crashes)
```

### T098/T099
```
- T098/T099: complete (commits c6e9fbeb1234dbfe880534c97d2cae885199beca..d7ea7446bd30231a9ef78462ae3be92881eef17a, slice PR 4/claims-concurrency-and-crashes)
```

### PR 4/reads
```
- PR 4/reads: slice started (mode simple, tasks T100/T101)
- PR 4/reads: calibration — reviewer clean / no human (unattended)
- PR 4/reads: green fix round 1/5 (1 addressed, 0 open; agent a6d6dbd745291bee1)
- PR 4/reads: slice closed (round 1)
```

### T100
```
- T100: red approved (test tests/integration/test_verify_order.py committed f66134c4ed32aec818300eeb0808b7fcd6b22e94)
```

### T100/T101
```
- T100/T101: complete (commits f66134c4ed32aec818300eeb0808b7fcd6b22e94..91dce3407a6426eebfc214695678ede0d9f3368c, slice PR 4/reads)
```

### PR 4/limits
```
- PR 4/limits: slice started (mode simple, tasks T102/T103)
- PR 4/limits: calibration — reviewer clean / no human (unattended)
- PR 4/limits: slice closed (round 1)
```

### T102
```
- T102: red approved (test tests/integration/test_verify_order.py committed 9fe6a2e027cecc8f76c205dadbf0d51a0327d24e)
```

### T102/T103
```
- T102/T103: complete (commits 9fe6a2e027cecc8f76c205dadbf0d51a0327d24e..e3f1c8fad174aeb4596a945cda6835e8ca34ad5b, slice PR 4/limits)
```

### PR 4/end-to-end-on-a-real-repository
```
- PR 4/end-to-end-on-a-real-repository: slice started (mode simple, tasks T104/T105/T106)
- PR 4/end-to-end-on-a-real-repository: slice closed (round 1)
```

### T104/T105/T106
```
- T104/T105/T106: complete (commit f4cebbc6159ee1ae5d3d93c0c3eeacb599d3448e, skip-tdd in slice PR 4/end-to-end-on-a-real-repository)
```

### PR 4/teardown-amendment
```
- PR 4/teardown-amendment: slice started (mode simple, tasks T107/T108/T109/T110)
- PR 4/teardown-amendment: calibration — reviewer clean / no human (unattended)
- PR 4/teardown-amendment: slice closed (round 1)
```

### T107
```
- T107: red approved (test tests/integration/test_cancel_teardown.py committed 001d27d827d6b1a080f1c8fbf3934c64831afd92)
```

### T109
```
- T109: red approved (test tests/contract/test_acceptance_excluded.py committed 001d27d827d6b1a080f1c8fbf3934c64831afd92)
```

### T107/T108
```
- T107/T108: complete (commits 001d27d827d6b1a080f1c8fbf3934c64831afd92..c3eb6c9b38226611c9276408cdf663567985eeae, slice PR 4/teardown-amendment)
```

### T109/T110
```
- T109/T110: complete (commits 001d27d827d6b1a080f1c8fbf3934c64831afd92..c3eb6c9b38226611c9276408cdf663567985eeae, slice PR 4/teardown-amendment)
```

### T111
```
- T111: verified (check exit 0, tree 6f55c64766f55347f8ece5792a4abb6f6e2ef883, log sha256 0061928a6245db993cb2a9ef11f4d3602b326687174f7e8672bb03fb7256c94b)
```

# Review record — 005-claude-local-observation, section 3

Mode: unattended (runs R-20261208T011001Z-a56a): 1 agent rulings

Tasks: T040-T071

## Reconciliation
- none

## Rulings
- U-20261208T011001Z-a56a-010 (class tasks-amendment, PR 3/codes-events-and-refusals, by controller) T044 and T070 each add a row to the expected table in tests/unit/test_actors.py, a test file the GREEN implementer does not edit. The row is written in the RED half of the same slice instead, by the RED writer, where it fails until the operation exists. spec.md is unchanged.

## Parked
- none

## Stuck
- none

## Samples
- sample U-20261208T011001Z-a56a-010 (class tasks-amendment, PR 3/codes-events-and-refusals)

## Ledger
### PR 3/codes-events-and-refusals
```
- PR 3/codes-events-and-refusals: slice started (mode simple, tasks T040/T041/T042/T043/T044/T045/T046)
- PR 3/codes-events-and-refusals: ruling U-20261208T011001Z-a56a-010 (class tasks-amendment, by controller, key PR 3:actors-row-in-red) T044 and T070 each add a row to the expected table in tests/unit/test_actors.py, a test file the GREEN implementer does not edit. The row is written in the RED hal…
- PR 3/codes-events-and-refusals: calibration — reviewer clean / no human (unattended)
- PR 3/codes-events-and-refusals: green fix round 1/5 (1 addressed, 0 open; agent ab14d2b3868b3384d)
- PR 3/codes-events-and-refusals: slice closed (round 1)
```

### T040
```
- T040: red approved (test tests/unit/test_errors.py committed eb34b3da85716c9d56eae70092f8f1f222c49944)
```

### T043
```
- T043: red approved (test tests/integration/test_observe.py committed eb34b3da85716c9d56eae70092f8f1f222c49944)
```

### T045
```
- T045: red approved (test tests/unit/test_book_audit.py committed eb34b3da85716c9d56eae70092f8f1f222c49944)
```

### T040/T041
```
- T040/T041: complete (commits eb34b3da85716c9d56eae70092f8f1f222c49944..aaad0cd9bf3767403df7fe157d7e916be7d8b101, slice PR 3/codes-events-and-refusals)
```

### T043/T044
```
- T043/T044: complete (commits eb34b3da85716c9d56eae70092f8f1f222c49944..aaad0cd9bf3767403df7fe157d7e916be7d8b101, slice PR 3/codes-events-and-refusals)
```

### T045/T046
```
- T045/T046: complete (commits eb34b3da85716c9d56eae70092f8f1f222c49944..aaad0cd9bf3767403df7fe157d7e916be7d8b101, slice PR 3/codes-events-and-refusals)
```

### T042
```
- T042: complete (commit aaad0cd9bf3767403df7fe157d7e916be7d8b101, skip-tdd in slice PR 3/codes-events-and-refusals)
```

### PR 3/the-fr-009-table
```
- PR 3/the-fr-009-table: slice started (mode simple, tasks T047/T048/T049/T050/T051/T052/T053/T054/T055/T056/T057/T058)
- PR 3/the-fr-009-table: calibration — reviewer clean / no human (unattended)
- PR 3/the-fr-009-table: FR-009 wording on run is ambiguous for the call that fails an order; read as the order as the call found it, as the contract does (reviewer agreed)
- PR 3/the-fr-009-table: green fix round 1/5 (2 addressed, 0 open; agent aa1dc7642e703cd2c)
- PR 3/the-fr-009-table: slice closed (round 1)
```

### T047
```
- T047: red approved (test tests/integration/test_observe.py committed efd824e3588946d9e51d2325776626cd1588e5b7)
```

### T049
```
- T049: red approved (test tests/integration/test_observe.py committed efd824e3588946d9e51d2325776626cd1588e5b7)
```

### T051
```
- T051: red approved (test tests/integration/test_observe.py committed efd824e3588946d9e51d2325776626cd1588e5b7)
```

### T053
```
- T053: red approved (test tests/integration/test_observe.py committed efd824e3588946d9e51d2325776626cd1588e5b7)
```

### T055
```
- T055: red approved (test tests/integration/test_observe.py committed efd824e3588946d9e51d2325776626cd1588e5b7)
```

### T057
```
- T057: red approved (test tests/integration/test_observe.py committed efd824e3588946d9e51d2325776626cd1588e5b7)
```

### T047/T048
```
- T047/T048: complete (commits efd824e3588946d9e51d2325776626cd1588e5b7..38dce28f010fb4aba43ba2987749b21c4ac6385d, slice PR 3/the-fr-009-table)
```

### T049/T050
```
- T049/T050: complete (commits efd824e3588946d9e51d2325776626cd1588e5b7..38dce28f010fb4aba43ba2987749b21c4ac6385d, slice PR 3/the-fr-009-table)
```

### T051/T052
```
- T051/T052: complete (commits efd824e3588946d9e51d2325776626cd1588e5b7..38dce28f010fb4aba43ba2987749b21c4ac6385d, slice PR 3/the-fr-009-table)
```

### T053/T054
```
- T053/T054: complete (commits efd824e3588946d9e51d2325776626cd1588e5b7..38dce28f010fb4aba43ba2987749b21c4ac6385d, slice PR 3/the-fr-009-table)
```

### T055/T056
```
- T055/T056: complete (commits efd824e3588946d9e51d2325776626cd1588e5b7..38dce28f010fb4aba43ba2987749b21c4ac6385d, slice PR 3/the-fr-009-table)
```

### T057/T058
```
- T057/T058: complete (commits efd824e3588946d9e51d2325776626cd1588e5b7..38dce28f010fb4aba43ba2987749b21c4ac6385d, slice PR 3/the-fr-009-table)
```

### PR 3/owed-teardown-and-once-only
```
- PR 3/owed-teardown-and-once-only: slice started (mode simple, tasks T059/T060/T061/T062/T063/T064/T065/T066)
- PR 3/owed-teardown-and-once-only: red fix round 1/5 (2 addressed, 0 open; agent a1aa0363843097b94)
- PR 3/owed-teardown-and-once-only: calibration — reviewer clean / no human (unattended)
- PR 3/owed-teardown-and-once-only: slice closed (round 1)
```

### T059
```
- T059: red approved (test tests/integration/test_observe.py committed e058397b6f74dcd888e9e517945d931503189e99)
```

### T061
```
- T061: red approved (test tests/integration/test_observe.py committed e058397b6f74dcd888e9e517945d931503189e99)
```

### T063
```
- T063: red approved (test tests/integration/test_observe.py committed e058397b6f74dcd888e9e517945d931503189e99)
```

### T065
```
- T065: red approved (test tests/integration/test_observe.py committed e058397b6f74dcd888e9e517945d931503189e99)
```

### T059/T060
```
- T059/T060: complete (commits e058397b6f74dcd888e9e517945d931503189e99..b155c03ecdf41162dae217a950dacae8da50403c, slice PR 3/owed-teardown-and-once-only)
```

### T061/T062
```
- T061/T062: complete (commits e058397b6f74dcd888e9e517945d931503189e99..b155c03ecdf41162dae217a950dacae8da50403c, slice PR 3/owed-teardown-and-once-only)
```

### T063/T064
```
- T063/T064: complete (commits e058397b6f74dcd888e9e517945d931503189e99..b155c03ecdf41162dae217a950dacae8da50403c, slice PR 3/owed-teardown-and-once-only)
```

### T065/T066
```
- T065/T066: complete (commits e058397b6f74dcd888e9e517945d931503189e99..b155c03ecdf41162dae217a950dacae8da50403c, slice PR 3/owed-teardown-and-once-only)
```

### PR 3/outputs
```
- PR 3/outputs: slice started (mode simple, tasks T067/T068/T069/T070)
- PR 3/outputs: calibration — reviewer clean / no human (unattended)
- PR 3/outputs: slice closed (round 1)
```

### T067
```
- T067: red approved (test tests/integration/test_observe.py committed 14bbe351aa0ca312c86badfba09ed28e2a894f50)
```

### T069
```
- T069: red approved (test tests/integration/test_observe.py committed 14bbe351aa0ca312c86badfba09ed28e2a894f50)
```

### T067/T068
```
- T067/T068: complete (commits 14bbe351aa0ca312c86badfba09ed28e2a894f50..8134e74b8d6aa6127f9dc12d667167dccec7e1e8, slice PR 3/outputs)
```

### T069/T070
```
- T069/T070: complete (commits 14bbe351aa0ca312c86badfba09ed28e2a894f50..8134e74b8d6aa6127f9dc12d667167dccec7e1e8, slice PR 3/outputs)
```

### T071
```
- T071: verified (check exit 0, tree 91657e284b371dcf7bff03d999c2b6f960eaf674, log sha256 f52450be0086e413c2f8087920ec9270f9961f2f228897cea7b637675b5106b7)
```

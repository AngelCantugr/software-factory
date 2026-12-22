# Review record — 008-scope-check, section 2

Mode: unattended (runs R-20261222T214744Z-9733): 1 agent rulings

Tasks: T015-T016

## Reconciliation
- none

## Rulings
- U-20261222T214744Z-9733-001 (class danger-diff, PR 2/_lead, by controller) The diff is the store schema migration FR-016 requires (version 3 to 4). It rebuilds verification_checks inside the existing exclusive transaction, with the .v3.bak backup and integrity checks, and changes no existing row. The independent red and green reviewers passed it. Effect: the first sf run …

## Parked
- none

## Stuck
- none

## Samples
- sample U-20261222T214744Z-9733-001 (class danger-diff, PR 2/_lead)

## Ledger
### PR 2/_lead
```
- PR 2/_lead: slice started (mode simple, tasks T015/T016)
- PR 2/_lead: calibration — reviewer clean / no human (unattended)
- PR 2/_lead: ruling U-20261222T214744Z-9733-001 (class danger-diff, by controller, key PR 2/_lead:danger-diff) The diff is the store schema migration FR-016 requires (version 3 to 4). It rebuilds verification_checks inside the existing exclusive transaction, with the .v3.bak backup and integrity c…
- PR 2/_lead: slice closed (round 1)
```

### T015
```
- T015: red approved (test tests/integration/test_store_migration_v4.py committed 2f24e8bda9d2d929ef23ec93f62cd7f37f358a1a)
```

### T015/T016
```
- T015/T016: complete (commits 2f24e8bda9d2d929ef23ec93f62cd7f37f358a1a..8003afb420b353d1aebc7a67941ef3f491d0dff5, slice PR 2/_lead)
```

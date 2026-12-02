# Exploration — factory-database
started: 2026-12-02

## Decided

### D-001 · SQLite (WAL, synchronous=FULL), gateway-owned, is the system of record; orders, events and approvals move first behind the Store seam, other domains added as their features land
Angel chose this on 2026-12-02; Postgres and events-file+projection dropped (E-003, E-004)

### E-005 · E: SQLite for all domains, orders behind the existing Store seam first
phased version of B

Chosen by Angel 2026-12-02

### E-002 · B: SQLite (WAL, synchronous=FULL) as the single system of record
one transaction replaces order.json+events.jsonl pairing; stdlib only

Folded into E-005

### D-002 · Gateway stays the only writer, and the store is still safe under concurrent writers (spec FR-007)
closes: Q-001

Spec assumption, exploration 04 and constitution VI

### Q-001 · Does the gateway stay the only writer for the whole factory (single host, single process)?
Closed by D-002.

### D-003 · Hash-chained events deferred; not in spec 002
closes: Q-002

Adds no guarantee the spec lists; can be added by amending the event record

### Q-002 · Is a hash-chained events table wanted as new tamper evidence, beyond today's request_hash?
Closed by D-003.

### D-004 · No importer: the new store starts empty (001 shipped no entry point, so only test data exists)
closes: Q-003

Recorded when Angel ran /spec-kit-dev:plan after the spec asked him to confirm; not an explicit yes, so Angel can still overturn it

### Q-003 · Do orders migrate by import-and-archive, or start fresh (only 001-order-core test data exists)?
Closed by D-004.

## Open

## Exploring

## Dropped
### E-004 · D: hybrid, events.jsonl truth plus SQL projection
keeps file history, adds queries

Two sources of truth: the projection can drift from events.jsonl, so a reconcile step comes back, and the file code stays alive with none of the simplification.


### E-003 · C: Postgres as system of record
only if multi-writer or multi-host appears

Needs a server, a driver dependency, credentials and backups for a single-user, single-host, single-writer service. Revisit if a second host or concurrent writers appear.

### E-001 · A: stay on files, add a rebuildable SQLite read index
cheapest; keeps proven crash code

Fallback only; keeps reconcile and file hardening alive and does not cover the other domains

## Journal

- 2026-12-02 — Read order-core store.py/core.py and the 2026-12-01 exploration; ran divergence inline (designer agent not spawned, option space is narrow); recommending E (SQLite, orders first behind the Store seam), decision with Angel
- 2026-12-02 — Angel chose SQLite orders-first; terminal state: change to build, decided -> specify
- 2026-12-02 — Directory renamed specs/factory-database -> specs/002-factory-database to follow the 001-order-core numbering convention (Angel: same numbering and layout)
- 2026-12-02 — Spec 002 drafted; PO round 1 returned 5 major, 7 minor; applying all (card posted, recommended). Q-003 (import vs fresh start) stays Open: spec assumes fresh start, needs Angel's confirmation before plan
- 2026-12-02 — PO round 2 approved; 5 minor findings folded in; profile spec-kit-tdd recorded
- 2026-12-02 — Plan written (plan, research, data-model, contract, quickstart); 3-agent review: PO, architect and SWE all not approved; all findings applied (late_handle vs write-once response, append_event version check, seal in one commit, clear_marker, PR split into 5, journal-file/symlink/init-race, STORE_WRITE_FAILED); tasks stage will re-review
- 2026-12-02 — Tasks written (160 tasks, 5 PR layers, 70 RED/GREEN pairs) and Sr SWE review findings applied; sidecar .sdd/tasks.json generated

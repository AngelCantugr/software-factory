# Explorations

An exploration records how we are thinking about something before it is a spec or a design. It
captures direction, decisions taken so far with their reasons, open questions and risks. It is
expected to change: decisions here can be revised, and an exploration can be superseded by a later
one.

An exploration is not a commitment to build, and it is not detailed enough to plan from. When a
piece is ready to build, it gets its own design under `docs/superpowers/specs/` (or wherever the
repo's design docs live by then), which cites the exploration it came from.

## Conventions

- One directory per exploration: `docs/explorations/YYYY-MM-DD-<topic>/`, with a `README.md` that
  is the entry point and states the exploration's status.
- Status is one of: `active` (still being shaped), `settled` (direction agreed, designs being
  written from it), `superseded` (name the exploration that replaced it).
- Decisions carry a date and a reason. Changing one means adding a dated entry to the decision log
  that says what changed and why; do not silently rewrite the old text.
- Claims that were not verified are marked `[unverified]`.

## Index

| Date | Exploration | Status |
|---|---|---|
| 2026-12-01 | [Initial exploration](2026-12-01-initial-exploration/README.md) | active |
| 2026-12-15 | [Council roadmap](2026-12-15-council-roadmap/README.md) | settled |

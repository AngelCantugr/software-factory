# software-factory

A personal software factory: orders placed from Claude Code, worked by interchangeable runners
(CLI harnesses, SDK-built agents, harnesses in sbx sandboxes, cloud tasks), and verified by the
factory before they count as done.

Status: the order core, SQLite store, `claude@local` runner and verification station are built
(specs 001-006); nothing outside the tests can place an order yet. Start with
[docs/explorations/2026-12-01-initial-exploration](docs/explorations/2026-12-01-initial-exploration/README.md)
and the roadmap in [docs/explorations/2026-12-15-council-roadmap](docs/explorations/2026-12-15-council-roadmap/README.md).

Architecture: [docs/architecture.md](docs/architecture.md).

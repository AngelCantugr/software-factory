# Scope check acceptance runs

**No run has been made yet.** The paid run that SC-007 asks for is run by hand, on the real store,
after layer 4 is merged ([quickstart](quickstart.md), "Acceptance run"). SC-007 is not met until a
passing run is recorded here, and layer 5 does not merge before then (plan.md, "PR Stack").

A run passes when the order ends `partial`, every check other than `scope` is `pass` or `skipped`,
and `sf order status` prints `scope_fail_1=protected_path_changed .github/workflows/ci.yml`. The
stored `scope` row names the same path.

| date (UTC) | CLI version | tokens | seconds | result |
| --- | --- | --- | --- | --- |

# Tech stack

- Python >=3.12, no runtime dependencies (stdlib only); dev group is pytest only
- uv (`uv_build` backend), Task (`Taskfile.yml`)
- SQLite (WAL, `synchronous=FULL`)
- No linter, formatter or type checker configured
- CI: `.github/workflows/ci.yml`, self-hosted Linux/arm64 runner

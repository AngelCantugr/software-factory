# Conventions

- Refusals are `FactoryError(ReasonCode, field=, location=)`, no free text; new codes go in `errors.py`.
- Ports are `typing.Protocol`; results are frozen dataclasses that carry no command or runner output.
- Lifecycle is data in `lifecycle.py`; `docs/lifecycle.md` embeds the rendered table (drift fails a test).
- Behaviour is RED then GREEN; gates are tests or checked-in result files, never prose claims.
- Tests: `tests/{unit,contract,integration,journeys}`; doubles in `tests/fakes/`, helpers in `tests/support/`; fixed clock and ids in `tests/conftest.py`.
- Test names are referenced by success-criterion coverage tests in `tests/contract/`; renaming can break them.

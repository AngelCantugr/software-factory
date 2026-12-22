# Amendments — contracts
started: 2026-12-22

## Applied

### A-001 · revision · Returns `{"status", "run", "last_activity"}`. `run` is
date: 2026-12-22

#### was
```markdown
Returns `{"status", "run", "last_activity"}`. `run` is `running`, `finished`, `failed`, `unknown`,
```

#### now
```markdown
Returns `{"status", "run", "last_activity"}`. `run` is `running`, `waiting`, `finished`, `failed`, `unknown`,
```

#### why
Spec 005 FR-003 (A-003) splits a run that waits from one at work.


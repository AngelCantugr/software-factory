# Amendments: 008 Scope Check

## Applied

### A-001 · addition · FR-019

**Trigger**: branch review on 2026-12-22 reproduced a bypass. A new symlink `scripts` next to a
base directory `Scripts/` (also with U+017F for `s`) replaces the directory on a case-insensitive
checkout, so a sealed verify command runs the session's file while `scope` passes.

#### was
Protection and test removal compared each changed path on its own.

#### now
FR-019 also fails a changed path that a checkout of head would merge with another spelling.

#### why
`scope` judges tree paths, but verify commands run on a checkout. Forged git objects are recorded
in FR-019 and the README as not detected; closing that needs the sandbox (issue 72).

### A-002 · revision · FR-004(b)

**Trigger**: code review on 2026-12-23 showed that editing a script stored decomposed (NFD), named
composed (NFC) by a sealed command, passed `scope`.

#### was
A path equal to a sealed command argument ignoring case is protected.

#### now
A path equal to a sealed command argument ignoring case and Unicode form is protected.

#### why
A case-insensitive, form-insensitive file system opens one file for both spellings.

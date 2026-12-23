# AGENTS.md

Guidance for coding agents working in this repository. See [README.md](README.md) for what the
project is.

## Spec-Kit Convention

- `.specify/` and `specs/` live at the repository root, and no package argument is needed
- The SDD lifecycle: constitution → specify → plan → tasks → implement → converge

## Development Workflow (gh stack)

Use `gh stack` for all SDD feature work to enable stacked PRs and incremental review.

```bash
gh stack init <b1> <b2>   # lay down all layers at once, bottom to top
gh stack submit --auto --open  # push branches, open/update PRs ready for review
                               # --auto avoids a title prompt; without --open you get
                               # drafts, which gh stack merge rejects
gh stack view --json      # bare `view` opens a TUI and hangs; always use --json
gh stack merge <pr> --yes # gh pr merge CANNOT merge a stack
gh stack sync --prune     # after a merge: retarget survivors, drop merged branches
```

If `--open` is rejected before anything pushes, the installed `gh-stack` predates the
flag — run `gh extension upgrade gh-stack` and retry, or drop `--open` (drafts) and
promote each PR afterward with `gh pr ready <n>`.

The **`gh-stack` skill is the reference** for everything else — flags, exit codes,
recovery. Install it once:

```bash
gh extension install github/gh-stack
gh skill install github/gh-stack gh-stack --agent claude-code --scope user --pin main
```

`--pin main` is required; the default tag has no worktree guidance.

Each PR section in `tasks.md` must be independently mergeable without breaking main.

## Stack + Worktree Layout

Drive each stack from **one** worktree and move between its layers in place.

- `gh stack` metadata is per-worktree local state — a `gh-stack` file in that worktree's
  `git rev-parse --git-dir`, never committed. Every other worktree is stack-blind: there
  `gh stack view --json` exits 2, the same code as "not a stack".
- A cascading `gh stack rebase` (or a `sync` that cascades) fails if any layer it touches
  is checked out in another worktree — `fatal: '<branch>' is already used by worktree at
  '<path>'`. A worktree-per-layer layout cannot rebase its own stack.
- Before switching layers in place, confirm `git status --porcelain` prints nothing — a
  checkout carries uncommitted changes onto the next layer.
- `up`/`down`/`top`/`bottom` read local state and never cross worktrees; navigate by
  branch name.
- When `gh stack view --json` exits 2 (and only then — any other failure is not proof
  the worktree is stack-blind), first check whether some worktree already tracks the
  stack: for each path in `git worktree list --porcelain`, read the `gh-stack` file in
  `git -C <path> rev-parse --path-format=absolute --git-dir`, if present. One file can
  hold several stacks, so match per `stacks[]` entry: an entry counts only if its
  `branches[]` names one of this stack's branches (`"branch": "<name>"`). Then:
  - Exactly one entry matches, in this worktree's own file — the stack is tracked here,
    just not on the current branch: `gh stack checkout <branch>` (a branch name resolves
    against local stacks only).
  - Exactly one entry matches, in another worktree — drive the stack from there; a
    second metadata copy can diverge from the first.
  - More than one entry matches, in one file or several — stop and ask which is
    authoritative.
  - None matches — recover with `gh stack checkout <PR URL>`, which pulls the stack
    down from GitHub. Use the URL: a bare number resolves as a stack number before a
    PR number.
- Never branch a new worktree from `main` for an existing stack branch — branch from the
  parent tip (`origin/<parent>`).
- For branches an external tool manages (jj, Sapling), use `gh stack link <b1> <b2>`
  (bottom to top); note this disables `up`/`down`/`top`/`bottom`.

## Testing

- Never run the paid acceptance (`task acceptance:claude-local*`, or anything with `SF_ACCEPTANCE=1`); those runs are Angel's.

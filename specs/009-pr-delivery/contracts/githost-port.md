# Contract: GitHostPort

The only way the factory reaches the git host. There is no merge, approve, close, delete or force
operation, and no operation takes an arbitrary ref or URL.

| Operation | In | Out | GitHub adapter |
|---|---|---|---|
| `read_remote(repo, base, order_id)` | | base tip, tip of `factory/<id>` or none; fetches the base history into the order's bare repository | `git ls-remote`, `git fetch` |
| `push_order_branch(repo, order_id, sha)` | | `created`, `present` or `differs` | `git push` (research R6) |
| `open_pr(repo, order_id, base, title, body, draft)` | | PR | `gh pr create` |
| `find_prs(repo, order_id)` | | PRs from `factory/<id>`, any state | `gh pr list --head … --state all --json …` |
| `read_pr(repo, number)` | | state, head, base, cross-repository, author, created, merged, commits | `gh pr view --json` |
| `read_checks(repo, number)` (layer 3) | | name, result, duration; possibly empty | `gh pr checks --json` |
| `list_merged_prs(repo, since)` (layer 2) | | number, merged time, for the operator's non-bot PRs into the default branch | `gh pr list --state merged` |
| `operator()` | | the signed-in login | `gh api user` |

`repo` is `owner/name`, matched against `^[A-Za-z0-9._-]+/[A-Za-z0-9._-]+$`; the branch is derived
from the order id inside the adapter.

The push URL comes only from the sealed destination. `gh` and `git` get an explicit environment
allowlist, `-R github.com/owner/name` and a factory-owned working directory.

## Errors

`host_unreachable` (network, DNS, timeout), `host_auth` (no or refused sign-in), `host_refused`
(anything else, including branch rules). Host output never leaves the adapter.

## Fake

`tests/fakes/githost.py` runs over a local bare repository, counts pushes and PR opens, and can be
told to fail, lose a record mid-delivery, merge, add a commit or close.

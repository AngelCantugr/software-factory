# 03. Capability map: the ten stations

A runner is one station on the line. This map was drafted from the vault's `Factory/README.md`
model, the "Uber context-graph and Spotify verification-loop" reference in ORD-2026-001, the
Production-Guardian tier ladder, and what the work plugin actually built. Each station is a
candidate port in the architecture (04); a port is only introduced when it has two adapters now or
a concrete second one next.

| # | Station | What it does | Source of the idea | First version |
|---|---|---|---|---|
| 1 | Intake | Turns intent into a well-specified order; promotes a draft to an order; accepts orders from surfaces | Factory README rules 2-3; work plugin order-writer | Minimal: one-call order from Claude Code with a brief template |
| 2 | Context | Decides what the runner is given: memories, conventions, skill text, repo facts | "context graph, skills registry" | Hindsight recall at seal (06) |
| 3 | Routing | Chooses runner, model and placement; specializes by project type through templates and environments | sbx note; work plugin router | Manual: Angel names the runner per order |
| 4 | Governance | Sealed approval, policy tiers for what may auto-approve, credentials held by the gateway, audit log | Production-Guardian tier ladder; token gateway insight; "AI governance" pitch | Yes: sealed approval, fused approve-and-dispatch, audit log |
| 5 | Execution | Runs the order | Runner port (05) | Yes |
| 6 | Observation | Watches runs, syncs status back to the source surface, notifies | Factory README rule 2; work plugin watch | Yes, owned by the gateway service |
| 7 | Verification | Checks the deliverable exists, then a quality loop: tests, review, a judge | "Verify, deliver"; Spotify verification loop | Minimal: sealed deliverable predicate and `partial` |
| 8 | Delivery | PR, merge hand-off, close the source issue | Work plugin `land` | Later; hand-off to existing landing tools |
| 9 | Learning | Every delivered order is an eval signal (speed, quality, cost); insights become memories | "Evals: every delivered order = signal" | Insights inbox only; evals later |
| 10 | Registry | One order book that owns every order's status | Factory README rule 1 | Yes, in the factory's store (P2) |

## How the stations relate

```
 Claude Code (surface)
      |  place / approve / ask status
      v
 [1 Intake] -> [2 Context] -> [3 Routing] -> [4 Governance: seal + approve]
                                                    |
                                                    v
                                     [5 Execution] -> [6 Observation]
                                                    |
                                                    v
                                     [7 Verification] -> [8 Delivery]
                                                    |
                                                    v
                                     [9 Learning: evals + insights inbox]

 [10 Registry] underlies every station: each transition is an event on the order.
```

## Order id as the key across stations

Every station writes against the order id (D14): the branch is `factory/<order-id>`, the PR body
carries an `Order: <id>` trailer, audit events and eval records carry it, staged insights carry it,
and a promoted memory is tagged `order:<id>` in Hindsight. Any artifact leads back to the order, its
brief, its runner and its verdict.

## Open edges

- Station 3's "templates or environments per project type" (from the sbx note) probably maps to a
  placement detail: which sbx environment or kit a project type gets. Not explored yet.
- Station 4's policy tiers are deliberately empty in the first version: every order needs Angel.
  The tier ladder comes once Learning has outcomes to calibrate it (also true for insight
  promotion, 06).
- Station 7's quality loop (tests, review, judge) may itself be an order to a reviewer runner; that
  would make verification recursive. Not decided.

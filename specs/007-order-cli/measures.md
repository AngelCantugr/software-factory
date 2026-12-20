# Measures: SC-001 and SC-002 over the first 4 weeks

Read-only SQL over the factory store. Every statement is a single `SELECT`; nothing here writes, and the
store's own triggers would refuse it anyway. Tables and columns are those created in
`src/software_factory/sqlite_store.py`: `orders(order_id, status, created_at, created_ts, ...)` and
`events(order_id, seq, type, actor, at, approval_source, ...)`. `created_at` and `events.at` are ISO-8601
text with an offset, so durations use `julianday()`.

## How to run

```bash
sqlite3 -readonly "$SF_HOME/factory.db" < query.sql      # query.sql holds one block below
sqlite3 -readonly "$SF_HOME/factory.db" -header -column "<query>"   # or inline
```

`-readonly` opens the file without write access, so a mistyped statement cannot change the store. Take
`SF_HOME` from the same shell that runs `sf` (the data directory is `$SF_HOME`, else the home in the
password database, as in `contracts/cli.md`). The window starts at the first `dispatched` event, so the
4 weeks are the first 4 weeks of use, not of the calendar. Replace every `NOT IN ('')` list (in both queries, including the window anchor) to leave out the
acceptance order (SC-006 says it does not count).

## SC-001: median `created` to dispatch time

The time from the order's creation to its `dispatched` event, in seconds, for orders dispatched in the
window. Median is the mean of the middle one or two rows (SQLite has no `median()`).

```sql
WITH first_dispatch AS (
    SELECT min(at) AS at FROM events
    WHERE type = 'dispatched'
      AND order_id NOT IN ('')              -- same acceptance order id(s) as below
),
in_window AS (
    SELECT e.order_id, e.at AS dispatched_at, o.created_at
    FROM events e
    JOIN orders o ON o.order_id = e.order_id
    JOIN first_dispatch f
    WHERE e.type = 'dispatched'
      AND julianday(e.at) < julianday(f.at, '+28 days')
      AND e.order_id NOT IN ('')            -- replace '' with the acceptance order id(s)
),
secs AS (
    SELECT (julianday(dispatched_at) - julianday(created_at)) * 86400.0 AS s
    FROM in_window
),
ranked AS (
    SELECT s,
           row_number() OVER (ORDER BY s) AS rn,
           count(*)     OVER ()           AS n
    FROM secs
)
SELECT coalesce(max(n), 0)              AS orders,
       round(avg(s), 1)                   AS median_seconds
FROM ranked
WHERE rn IN ((n + 1) / 2, (n + 2) / 2);
```

`orders` is the sample size (0 means no dispatch in the window, and `median_seconds` is then NULL). Append the
result to `specs/007-order-cli/acceptance-runs.md` as plan.md "SC to artifact" asks.

## SC-002: dispatch-source count

How many dispatches came from each approval source in the same window. SC-002 holds when every dispatch
was approved from a prompt or the terminal and none came from a runner or an unknown source: the
core records `operator_prompt`, `operator_terminal` or `operator_signal`, and `sf` can only produce the
first two.

```sql
WITH first_dispatch AS (
    SELECT min(at) AS at FROM events
    WHERE type = 'dispatched'
      AND order_id NOT IN ('')              -- replace '' with the acceptance order id(s)
)
SELECT e.approval_source, count(*) AS dispatches
FROM events e
JOIN first_dispatch f
WHERE e.type = 'dispatched'
  AND e.order_id NOT IN ('')                -- same acceptance order id(s)
  AND julianday(e.at) < julianday(f.at, '+28 days')
GROUP BY e.approval_source
ORDER BY dispatches DESC;
```

Refused dispatches are separate events (`dispatch_refused`) and are not counted here. To list the
orders behind a source, add `e.order_id` to the `SELECT` and drop the `GROUP BY`.

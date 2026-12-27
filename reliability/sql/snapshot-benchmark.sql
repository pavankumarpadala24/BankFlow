-- Isolated temporary synthetic data. No real ledger records are touched.
\set ON_ERROR_STOP on
\timing on
BEGIN;
CREATE TEMP TABLE bench_accounts AS SELECT g AS id FROM generate_series(1,500) g;
CREATE TEMP TABLE bench_transfers AS
 SELECT g AS id, 1+(g%500) AS src, 100+g%10000 AS amount
 FROM generate_series(1,100000) g;
CREATE TEMP TABLE bench_events AS
 SELECT id AS transfer, CASE WHEN id%4=0 THEN 'REJECTED' ELSE 'POSTED' END AS action,
   TIMESTAMPTZ '2026-01-01 12:00:00+00' - (id%172800)*interval '1 second' AS occurred
 FROM bench_transfers;
CREATE INDEX ON bench_transfers(id);
CREATE INDEX ON bench_transfers(src);
CREATE INDEX ON bench_events(occurred,transfer) WHERE action='POSTED';
CREATE INDEX ON bench_events(transfer);
ANALYZE bench_accounts; ANALYZE bench_transfers; ANALYZE bench_events;

-- Correlated query models the old per-account summation without network round trips.
CREATE TEMP VIEW old_result AS
 SELECT a.id, coalesce((SELECT sum(t.amount) FROM bench_transfers t
  JOIN bench_events e ON e.transfer=t.id WHERE t.src=a.id AND e.action='POSTED'
  AND e.occurred>=TIMESTAMPTZ '2026-01-01 00:00:00+00'),0) AS posted
 FROM bench_accounts a;
CREATE TEMP VIEW new_result AS
 SELECT a.id, coalesce(x.posted,0) AS posted FROM bench_accounts a
 LEFT JOIN (SELECT t.src,sum(t.amount) AS posted FROM bench_transfers t
 JOIN bench_events e ON e.transfer=t.id WHERE e.action='POSTED'
 AND e.occurred>=TIMESTAMPTZ '2026-01-01 00:00:00+00' GROUP BY t.src) x ON a.id=x.src;
DO $$
BEGIN
 IF EXISTS ((SELECT * FROM old_result EXCEPT ALL SELECT * FROM new_result)
          UNION ALL (SELECT * FROM new_result EXCEPT ALL SELECT * FROM old_result)) THEN
   RAISE EXCEPTION 'Grouped totals differ from old totals';
 END IF;
END $$;
\echo 'Equivalent totals on 500 synthetic accounts; old correlated plan:'
EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) SELECT * FROM old_result ORDER BY id;
\echo 'Grouped query plan:'
EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) SELECT * FROM new_result ORDER BY id;
ROLLBACK;

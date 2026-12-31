# Postgres query plans: 20,000 nodes, 100 links each, 6 hops

From node 18898, one of the starts of the speed sweep. Postgres wrote these plans while it ran each query, after the timing had ended. Measuring every step slows a query down, so do not compare these times with the ones in the results.

## Recursive query (the optimised style)

```
duration: 1758.854 ms  plan:
Query Text: 
        WITH RECURSIVE reached(id, depth) AS (
            SELECT $1::integer, 0
            UNION
            SELECT links.target, reached.depth + 1
            FROM reached JOIN links ON links.source = reached.id
            WHERE reached.depth < 6
        )
        SELECT count(DISTINCT id) FROM reached WHERE id <> $1
Query Parameters: $1 = '18898'
Aggregate  (cost=630.95..630.96 rows=1 width=8) (actual time=1758.841..1758.844 rows=1 loops=1)
  Buffers: shared hit=220872
  CTE reached
    ->  Recursive Union  (cost=0.00..375.22 rows=3011 width=8) (actual time=0.007..1730.153 rows=87540 loops=1)
          Buffers: shared hit=220872
          ->  Result  (cost=0.00..0.01 rows=1 width=8) (actual time=0.002..0.003 rows=1 loops=1)
          ->  Nested Loop  (cost=0.43..34.51 rows=301 width=8) (actual time=0.111..149.647 rows=964795 loops=7)
                Buffers: shared hit=220872
                ->  WorkTable Scan on reached reached_1  (cost=0.00..0.22 rows=3 width=8) (actual time=0.103..0.953 rows=9649 loops=7)
                      Filter: (depth < 6)
                      Rows Removed by Filter: 2857
                ->  Index Only Scan using links_pkey on links  (cost=0.43..10.18 rows=100 width=8) (actual time=0.003..0.008 rows=100 loops=67540)
                      Index Cond: (source = reached_1.id)
                      Heap Fetches: 0
                      Buffers: shared hit=220872
  ->  Sort  (cost=240.75..248.24 rows=2996 width=4) (actual time=1751.709..1754.805 rows=87535 loops=1)
        Sort Key: reached.id
        Sort Method: quicksort  Memory: 3073kB
        Buffers: shared hit=220872
        ->  CTE Scan on reached  (cost=0.00..67.75 rows=2996 width=4) (actual time=0.043..1742.771 rows=87535 loops=1)
              Filter: (id <> $1)
              Rows Removed by Filter: 5
              Buffers: shared hit=220872
```

## Traversal

```
duration: 0.102 ms  plan:
Query Text: INSERT INTO visited VALUES (start, 0)
Insert on visited  (cost=0.00..0.01 rows=0 width=0) (actual time=0.101..0.102 rows=0 loops=1)
  Buffers: local hit=1 dirtied=1 written=1
  ->  Result  (cost=0.00..0.01 rows=1 width=8) (actual time=0.001..0.001 rows=1 loops=1)

duration: 0.114 ms  plan:
Query Text: INSERT INTO visited
            SELECT found.id, hop
            FROM (
                SELECT DISTINCT links.target AS id
                FROM visited JOIN links ON links.source = visited.id
                WHERE visited.depth = hop - 1
            ) AS found
            WHERE NOT EXISTS (SELECT FROM visited WHERE visited.id = found.id)
Insert on visited  (cost=182.40..233.51 rows=0 width=0) (actual time=0.112..0.113 rows=0 loops=1)
  Buffers: shared hit=4, local hit=108
  ->  Hash Right Anti Join  (cost=182.40..233.51 rows=551 width=8) (actual time=0.084..0.094 rows=106 loops=1)
        Hash Cond: (visited_1.id = links.target)
        Buffers: shared hit=4, local hit=2
        ->  Seq Scan on visited visited_1  (cost=0.00..32.60 rows=2260 width=4) (actual time=0.002..0.003 rows=1 loops=1)
              Buffers: local hit=1
        ->  Hash  (cost=168.63..168.63 rows=1102 width=4) (actual time=0.078..0.079 rows=106 loops=1)
              Buckets: 2048  Batches: 1  Memory Usage: 20kB
              Buffers: shared hit=4, local hit=1
              ->  HashAggregate  (cost=157.61..168.63 rows=1102 width=4) (actual time=0.055..0.069 rows=106 loops=1)
                    Group Key: links.target
                    Batches: 1  Memory Usage: 73kB
                    Buffers: shared hit=4, local hit=1
                    ->  Nested Loop  (cost=0.43..154.85 rows=1102 width=4) (actual time=0.024..0.039 rows=106 loops=1)
                          Buffers: shared hit=4, local hit=1
                          ->  Seq Scan on visited visited_2  (cost=0.00..43.90 rows=11 width=4) (actual time=0.006..0.007 rows=1 loops=1)
                                Filter: (depth = ($6 - 1))
                                Buffers: local hit=1
                          ->  Index Only Scan using links_pkey on links  (cost=0.43..9.09 rows=100 width=8) (actual time=0.016..0.023 rows=106 loops=1)
                                Index Cond: (source = visited_2.id)
                                Heap Fetches: 0
                                Buffers: shared hit=4

duration: 6.310 ms  plan:
Query Text: INSERT INTO visited
            SELECT found.id, hop
            FROM (
                SELECT DISTINCT links.target AS id
                FROM visited JOIN links ON links.source = visited.id
                WHERE visited.depth = hop - 1
            ) AS found
            WHERE NOT EXISTS (SELECT FROM visited WHERE visited.id = found.id)
Insert on visited  (cost=182.40..233.51 rows=0 width=0) (actual time=6.307..6.309 rows=0 loops=1)
  Buffers: shared hit=347, local hit=7448 dirtied=33 written=34
  ->  Hash Right Anti Join  (cost=182.40..233.51 rows=551 width=8) (actual time=4.399..4.883 rows=7381 loops=1)
        Hash Cond: (visited_1.id = links.target)
        Buffers: shared hit=347, local hit=2
        ->  Seq Scan on visited visited_1  (cost=0.00..32.60 rows=2260 width=4) (actual time=0.006..0.011 rows=107 loops=1)
              Buffers: local hit=1
        ->  Hash  (cost=168.63..168.63 rows=1102 width=4) (actual time=4.377..4.378 rows=7433 loops=1)
              Buckets: 8192 (originally 2048)  Batches: 1 (originally 1)  Memory Usage: 326kB
              Buffers: shared hit=347, local hit=1
              ->  HashAggregate  (cost=157.61..168.63 rows=1102 width=4) (actual time=3.220..3.815 rows=7433 loops=1)
                    Group Key: links.target
                    Batches: 1  Memory Usage: 913kB
                    Buffers: shared hit=347, local hit=1
                    ->  Nested Loop  (cost=0.43..154.85 rows=1102 width=4) (actual time=0.011..1.752 rows=10451 loops=1)
                          Buffers: shared hit=347, local hit=1
                          ->  Seq Scan on visited visited_2  (cost=0.00..43.90 rows=11 width=4) (actual time=0.003..0.015 rows=106 loops=1)
                                Filter: (depth = ($6 - 1))
                                Rows Removed by Filter: 1
                                Buffers: local hit=1
                          ->  Index Only Scan using links_pkey on links  (cost=0.43..9.09 rows=100 width=8) (actual time=0.004..0.010 rows=99 loops=106)
                                Index Cond: (source = visited_2.id)
                                Heap Fetches: 0
                                Buffers: shared hit=347

duration: 187.745 ms  plan:
Query Text: INSERT INTO visited
            SELECT found.id, hop
            FROM (
                SELECT DISTINCT links.target AS id
                FROM visited JOIN links ON links.source = visited.id
                WHERE visited.depth = hop - 1
            ) AS found
            WHERE NOT EXISTS (SELECT FROM visited WHERE visited.id = found.id)
Insert on visited  (cost=182.40..233.51 rows=0 width=0) (actual time=187.742..187.743 rows=0 loops=1)
  Buffers: shared hit=24120, local hit=12690 dirtied=55 written=55
  ->  Hash Right Anti Join  (cost=182.40..233.51 rows=551 width=8) (actual time=184.387..185.375 rows=12512 loops=1)
        Hash Cond: (visited_1.id = links.target)
        Buffers: shared hit=24120, local hit=68
        ->  Seq Scan on visited visited_1  (cost=0.00..32.60 rows=2260 width=4) (actual time=0.011..0.376 rows=7488 loops=1)
              Buffers: local hit=34
        ->  Hash  (cost=168.63..168.63 rows=1102 width=4) (actual time=183.443..183.444 rows=20000 loops=1)
              Buckets: 32768 (originally 2048)  Batches: 1 (originally 1)  Memory Usage: 960kB
              Buffers: shared hit=24120, local hit=34
              ->  HashAggregate  (cost=157.61..168.63 rows=1102 width=4) (actual time=180.476..181.864 rows=20000 loops=1)
                    Group Key: links.target
                    Batches: 1  Memory Usage: 1809kB
                    Buffers: shared hit=24120, local hit=34
                    ->  Nested Loop  (cost=0.43..154.85 rows=1102 width=4) (actual time=0.019..108.986 rows=737850 loops=1)
                          Buffers: shared hit=24120, local hit=34
                          ->  Seq Scan on visited visited_2  (cost=0.00..43.90 rows=11 width=4) (actual time=0.008..0.617 rows=7381 loops=1)
                                Filter: (depth = ($6 - 1))
                                Rows Removed by Filter: 107
                                Buffers: local hit=34
                          ->  Index Only Scan using links_pkey on links  (cost=0.43..9.09 rows=100 width=8) (actual time=0.003..0.008 rows=100 loops=7381)
                                Index Cond: (source = visited_2.id)
                                Heap Fetches: 0
                                Buffers: shared hit=24120

duration: 306.953 ms  plan:
Query Text: INSERT INTO visited
            SELECT found.id, hop
            FROM (
                SELECT DISTINCT links.target AS id
                FROM visited JOIN links ON links.source = visited.id
                WHERE visited.depth = hop - 1
            ) AS found
            WHERE NOT EXISTS (SELECT FROM visited WHERE visited.id = found.id)
Insert on visited  (cost=182.40..233.51 rows=0 width=0) (actual time=306.950..306.951 rows=0 loops=1)
  Buffers: shared hit=40944, local hit=178
  ->  Hash Right Anti Join  (cost=182.40..233.51 rows=551 width=8) (actual time=306.949..306.950 rows=0 loops=1)
        Hash Cond: (visited_1.id = links.target)
        Buffers: shared hit=40944, local hit=178
        ->  Seq Scan on visited visited_1  (cost=0.00..32.60 rows=2260 width=4) (actual time=0.010..0.976 rows=20000 loops=1)
              Buffers: local hit=89
        ->  Hash  (cost=168.63..168.63 rows=1102 width=4) (actual time=304.308..304.308 rows=20000 loops=1)
              Buckets: 32768 (originally 2048)  Batches: 1 (originally 1)  Memory Usage: 960kB
              Buffers: shared hit=40944, local hit=89
              ->  HashAggregate  (cost=157.61..168.63 rows=1102 width=4) (actual time=301.376..302.779 rows=20000 loops=1)
                    Group Key: links.target
                    Batches: 1  Memory Usage: 1809kB
                    Buffers: shared hit=40944, local hit=89
                    ->  Nested Loop  (cost=0.43..154.85 rows=1102 width=4) (actual time=0.304..182.857 rows=1251593 loops=1)
                          Buffers: shared hit=40944, local hit=89
                          ->  Seq Scan on visited visited_2  (cost=0.00..43.90 rows=11 width=4) (actual time=0.291..1.307 rows=12512 loops=1)
                                Filter: (depth = ($6 - 1))
                                Rows Removed by Filter: 7488
                                Buffers: local hit=89
                          ->  Index Only Scan using links_pkey on links  (cost=0.43..9.09 rows=100 width=8) (actual time=0.003..0.008 rows=100 loops=12512)
                                Index Cond: (source = visited_2.id)
                                Heap Fetches: 0
                                Buffers: shared hit=40944

duration: 501.995 ms  plan:
Query Text: SELECT reached_by_traversal($1::integer, 6)
Query Parameters: $1 = '18898'
Result  (cost=0.00..0.26 rows=1 width=8) (actual time=501.992..501.993 rows=1 loops=1)
  Buffers: shared hit=65415, local hit=20425 dirtied=89 written=90
```

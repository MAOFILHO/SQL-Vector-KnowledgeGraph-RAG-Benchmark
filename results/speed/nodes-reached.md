# Nodes reached

The median number of different nodes within k hops, over the 10 starts of the speed sweep. The start itself is not counted. The percentage is the share of all nodes.

Written by `uv run python -m src.speed.reached`, which counts in plain Python on the same generated networks, without a database.

| Network | 1 hop | 2 hops | 3 hops | 4 hops | 5 hops | 6 hops |
|---|---|---|---|---|---|---|
| 20,000 nodes, 5 links each | 5 (0.0%) | 35 (0.2%) | 144 (0.7%) | 561 (2.8%) | 2,014 (10.1%) | 6,305 (31.5%) |
| 20,000 nodes, 10 links each | 9 (0.0%) | 84 (0.4%) | 672 (3.4%) | 4,692 (23.5%) | 16,736 (83.7%) | 19,971 (99.9%) |
| 20,000 nodes, 25 links each | 25 (0.1%) | 557 (2.8%) | 8,744 (43.7%) | 19,997 (100.0%) | 19,999 (100.0%) | 19,999 (100.0%) |
| 20,000 nodes, 50 links each | 48 (0.2%) | 2,089 (10.4%) | 19,760 (98.8%) | 19,999 (100.0%) | 19,999 (100.0%) | 19,999 (100.0%) |
| 20,000 nodes, 100 links each | 101 (0.5%) | 7,339 (36.7%) | 19,999 (100.0%) | 19,999 (100.0%) | 19,999 (100.0%) | 19,999 (100.0%) |
| 200,000 nodes, 10 links each | 10 (0.0%) | 98 (0.0%) | 817 (0.4%) | 6,214 (3.1%) | 42,358 (21.2%) | 160,300 (80.2%) |

"""`make load`: find or download the dataset, load it, and print the counts."""

import sys

import psycopg
from neo4j.exceptions import DriverError, Neo4jError

from src.config import load_config
from src.containers import ContainerError
from src.load.counts import CountMismatch
from src.load.dataset import DatasetError, ensure_dataset
from src.load.neo4j import load_neo4j
from src.load.normalise import normalise
from src.load.postgres import load_postgres


def main() -> None:
    config = load_config()
    expected = config.dataset.expected_counts
    facts = normalise(ensure_dataset(config.dataset))
    counts = {
        "Postgres": load_postgres(facts, config.postgres, expected),
        "Neo4j": load_neo4j(facts, config.neo4j, expected),
    }

    print(f"{'':<30}" + "".join(f"{title:>10}" for title in [*counts, "expected"]))
    for name, count in expected.items():
        loaded = "".join(f"{engine[name]:>10,}" for engine in counts.values())
        print(f"{name:<30}{loaded}{count:>10,}")
    print("All counts match. Neo4j is read-only.")


if __name__ == "__main__":
    try:
        main()
    except psycopg.OperationalError as error:
        sys.exit(f"Could not use Postgres. Is it running? Try `make up`.\n{error}")
    except (DriverError, Neo4jError, ContainerError) as error:
        sys.exit(f"Could not load Neo4j. Is it running? Try `make up`.\n{error}")
    except (psycopg.Error, CountMismatch, DatasetError, FileNotFoundError, ValueError) as error:
        sys.exit(f"Load failed. {error}")

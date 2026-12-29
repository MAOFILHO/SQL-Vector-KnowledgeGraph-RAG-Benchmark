"""`make load`: find or download the dataset, load it, and print the counts."""

import sys

import psycopg

from src.config import load_config
from src.load.dataset import DatasetError, ensure_dataset
from src.load.normalise import normalise
from src.load.postgres import CountMismatch, load_postgres


def main() -> None:
    config = load_config()
    expected = config.dataset.expected_counts
    facts = normalise(ensure_dataset(config.dataset))
    counts = load_postgres(facts, config.postgres, expected)

    print(f"{'Postgres':<30}{'loaded':>10}{'expected':>10}")
    for name, count in counts.items():
        print(f"{name:<30}{count:>10,}{expected[name]:>10,}")
    print("All counts match.")


if __name__ == "__main__":
    try:
        main()
    except psycopg.OperationalError as error:
        sys.exit(f"Could not use Postgres. Is it running? Try `make up`.\n{error}")
    except (psycopg.Error, CountMismatch, DatasetError, FileNotFoundError, ValueError) as error:
        sys.exit(f"Load failed. {error}")

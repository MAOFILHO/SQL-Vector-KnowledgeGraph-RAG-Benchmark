"""`make load`: find or download the dataset, load it, and print the counts."""

import sys

import psycopg
from neo4j.exceptions import DriverError, Neo4jError

from src.config import ROOT, load_config
from src.containers import ContainerError
from src.load.chunks import Splitter
from src.load.counts import CountMismatch
from src.load.dataset import DatasetError, ensure_dataset
from src.load.neo4j import load_neo4j, measure_neo4j
from src.load.normalise import normalise
from src.load.postgres import load_postgres
from src.load.result import save_build_effort
from src.load.vector import Embedder, load_vector


BUILD_EFFORT = ROOT / "results/build_effort.json"


def main() -> None:
    config = load_config()
    expected = config.dataset.expected_counts
    staging = ensure_dataset(config.dataset)
    # Shared by all arms, so it is not part of any arm's load time.
    facts = normalise(staging, Splitter(config.dataset.model_path).split)
    print(f"Split the 10-K text into {len(facts.chunks):,} chunks.")

    results = {"sql": load_postgres(facts, config.postgres, expected)}
    print("Loaded the sql arm. Now the vector arm, which takes a few minutes ...", flush=True)
    embed = Embedder(config.dataset.model_path)
    results["vector"] = load_vector(facts, embed, config.postgres.vector_store, expected)
    print("Loaded the vector arm. Now the kg arm ...", flush=True)
    load_neo4j(facts, config.neo4j, expected)
    results["kg"] = measure_neo4j(facts, config.neo4j, expected)
    save_build_effort(BUILD_EFFORT, results)

    print(f"\n{'':<30}" + "".join(f"{arm:>10}" for arm in [*results, "expected"]))
    for name, count in expected.items():
        # The vector store holds sentences, in which some of the facts cannot be counted.
        loaded = "".join(
            f"{r.counts[name]:>10,}" if name in r.counts else f"{'-':>10}"
            for r in results.values()
        )
        print(f"{name:<30}{loaded}{count:>10,}")
    print(f"{'load time (seconds)':<30}" + "".join(f"{r.seconds:>10.1f}" for r in results.values()))
    print(
        f"{'storage (MB)':<30}"
        + "".join(f"{r.storage_bytes / 1e6:>10.1f}" for r in results.values())
    )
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

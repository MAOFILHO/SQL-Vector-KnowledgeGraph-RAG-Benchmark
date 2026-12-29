"""Run docker compose with the values from config.yaml, e.g. `python -m src.containers up -d`."""

import os
import subprocess
import sys

from src.config import ROOT, Neo4jConfig, load_config


class ContainerError(Exception):
    pass


def compose(args: list[str], neo4j: Neo4jConfig, neo4j_read_only: bool = True) -> None:
    postgres = load_config().postgres
    values = {
        "POSTGRES_DB": postgres.database,
        "POSTGRES_USER": postgres.admin_user,
        "POSTGRES_PASSWORD": postgres.admin_password,
        "POSTGRES_PORT": str(postgres.port),
        "NEO4J_USER": neo4j.user,
        "NEO4J_PASSWORD": neo4j.password,
        "NEO4J_HTTP_PORT": str(neo4j.http_port),
        "NEO4J_BOLT_PORT": str(neo4j.bolt_port),
        # Community reads both settings only at startup. Loading needs neither limit.
        "NEO4J_READ_ONLY_DATABASES": "neo4j" if neo4j_read_only else "",
        "NEO4J_TIMEOUT": f"{neo4j.arms_timeout_seconds if neo4j_read_only else 0}s",
    }
    command = ["docker", "compose", "--project-name", neo4j.project, *args]
    done = subprocess.run(command, cwd=ROOT, env=os.environ | values, check=False)
    if done.returncode:
        raise ContainerError(f"`docker compose {' '.join(args)}` failed. Is Docker running?")


def start_neo4j(config: Neo4jConfig, read_only: bool) -> None:
    """Start Neo4j in this mode and wait until it is ready. Restarts it if the mode changes."""
    compose(["up", "--detach", "--wait", "neo4j"], config, neo4j_read_only=read_only)


def _has_neo4j_data(config: Neo4jConfig) -> bool:
    volume = f"{config.project}_neo4j"
    found = subprocess.run(
        ["docker", "volume", "inspect", volume], capture_output=True, check=False
    )
    return found.returncode == 0


def main() -> None:
    neo4j = load_config().neo4j
    # Neo4j cannot create its database while read-only, so the very first start is writable.
    compose(sys.argv[1:], neo4j, neo4j_read_only=_has_neo4j_data(neo4j))


if __name__ == "__main__":
    try:
        main()
    except ContainerError as error:
        sys.exit(str(error))

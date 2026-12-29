"""Run docker compose with the values from config.yaml, e.g. `python -m src.containers up -d`."""

import os
import subprocess
import sys
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import replace

from src.config import ROOT, Neo4jConfig, PostgresConfig, load_config


Restart = Callable[[], None]


class ContainerError(Exception):
    pass


def compose(
    args: list[str],
    neo4j: Neo4jConfig,
    neo4j_read_only: bool = True,
    postgres: PostgresConfig | None = None,
) -> None:
    postgres = postgres or load_config().postgres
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


@contextmanager
def temporary_neo4j(config: Neo4jConfig, name: str, port_offset: int) -> Iterator[Neo4jConfig]:
    """Settings for an empty Neo4j beside the benchmark one. Removed with its data at the end."""
    temporary = replace(
        config,
        project=f"{config.project}-{name}",
        http_port=config.http_port + port_offset,
        bolt_port=config.bolt_port + port_offset,
    )
    remove = ["down", "--volumes", "--timeout", "0"]
    compose(remove, temporary)
    try:
        yield temporary
    finally:
        compose(remove, temporary)


@contextmanager
def temporary_postgres(name: str, port_offset: int) -> Iterator[tuple[PostgresConfig, Restart]]:
    """An empty Postgres beside the benchmark one, and a way to restart it for new settings.

    Removed with its data at the end.
    """
    config = load_config()
    postgres = replace(config.postgres, port=config.postgres.port + port_offset)
    project = replace(config.neo4j, project=f"{config.neo4j.project}-{name}")
    remove = ["down", "--volumes", "--timeout", "0"]

    def start() -> None:
        compose(["up", "--detach", "--wait", "postgres"], project, postgres=postgres)

    def restart() -> None:
        compose(["stop", "postgres"], project, postgres=postgres)
        start()

    compose(remove, project, postgres=postgres)
    try:
        start()
        yield postgres, restart
    finally:
        compose(remove, project, postgres=postgres)


def neo4j_storage_bytes(config: Neo4jConfig) -> int:
    """The size of the data and index files, without the transaction logs."""
    container = f"{config.project}-neo4j-1"
    return int(_docker("exec", container, "du", "-sk", "/data/databases/neo4j").split()[0]) * 1024


def other_containers(project: str) -> list[str]:
    """Running containers of other projects."""
    names = _docker("ps", "--format", "{{.Names}}").split()
    return sorted(name for name in names if not name.startswith(project))


@contextmanager
def stopped(names: list[str]) -> Iterator[None]:
    """Stop these containers, and start the same ones again at the end, even after a failure."""
    try:
        _docker("stop", *names)
        yield
    finally:
        _docker("start", *names)


def docker_resources() -> tuple[int, int]:
    """The processors and the bytes of memory that Docker may use."""
    cpus, memory = _docker("info", "--format", "{{.NCPU}} {{.MemTotal}}").split()
    return int(cpus), int(memory)


def _docker(*args: str) -> str:
    done = subprocess.run(["docker", *args], capture_output=True, text=True, check=False)
    if done.returncode:
        raise ContainerError(f"`docker {' '.join(args)}` failed: {done.stderr.strip()}")
    return done.stdout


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

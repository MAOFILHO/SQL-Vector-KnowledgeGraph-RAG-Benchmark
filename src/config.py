"""Read config.yaml. This is the only place that knows its layout."""

from dataclasses import dataclass, replace
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = ROOT / "config.yaml"
RESERVED_PORTS = {5432, 5433}  # used by another project on the owner's machine


def _check_port(engine: str, port: int) -> None:
    if port in RESERVED_PORTS:
        raise ValueError(
            f"config.yaml sets {engine} to port {port}, "
            "which belongs to another project. Use another free port."
        )


@dataclass(frozen=True)
class PostgresConfig:
    port: int
    database: str
    vector_database: str
    admin_user: str
    admin_password: str
    arms_user: str
    arms_password: str
    arms_timeout_seconds: int

    def __post_init__(self) -> None:
        _check_port("Postgres", self.port)

    @property
    def vector_store(self) -> "PostgresConfig":
        """The vector arm's database. A query in one database cannot read the other."""
        return replace(self, database=self.vector_database)


@dataclass(frozen=True)
class Neo4jConfig:
    http_port: int
    bolt_port: int
    user: str
    password: str
    arms_timeout_seconds: int
    idle_wait_seconds: int  # after a cut-off, before the run stops
    project: str = "sql-vector-kg-benchmark"  # Docker Compose project; tests use their own

    def __post_init__(self) -> None:
        _check_port("Neo4j", self.http_port)
        _check_port("Neo4j", self.bolt_port)


@dataclass(frozen=True)
class DatasetConfig:
    url: str
    commit: str
    path: Path
    expected_counts: dict[str, int]

    @property
    def staging_path(self) -> Path:
        return self.path / "data/staging"

    @property
    def model_path(self) -> Path:
        """The embedding model that comes with the dataset."""
        return self.path / "data/models/all-MiniLM-L6-v2"


@dataclass(frozen=True)
class LLMConfig:
    """The same for every arm, so that the engine is the only difference."""

    arm_model: str
    effort: str
    max_output_tokens: int  # per reply, thinking included
    max_tool_calls: int  # per question
    max_result_characters: int  # per tool call
    max_measured_characters: int  # per tool call
    answer_prompt: str


@dataclass(frozen=True)
class Config:
    postgres: PostgresConfig
    neo4j: Neo4jConfig
    dataset: DatasetConfig
    llm: LLMConfig


def load_config(path: Path = CONFIG_PATH) -> Config:
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    dataset = raw["dataset"]
    return Config(
        postgres=PostgresConfig(**raw["postgres"]),
        neo4j=Neo4jConfig(**raw["neo4j"]),
        dataset=DatasetConfig(**{**dataset, "path": ROOT / dataset["path"]}),
        llm=LLMConfig(**raw["llm"]),
    )

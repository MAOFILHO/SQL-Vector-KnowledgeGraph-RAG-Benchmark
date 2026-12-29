"""Read config.yaml. This is the only place that knows its layout."""

from dataclasses import dataclass
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = ROOT / "config.yaml"
RESERVED_PORTS = {5432, 5433}  # used by another project on the owner's machine


@dataclass(frozen=True)
class PostgresConfig:
    port: int
    database: str
    admin_user: str
    admin_password: str
    arms_user: str
    arms_password: str
    arms_timeout_seconds: int

    def __post_init__(self) -> None:
        if self.port in RESERVED_PORTS:
            raise ValueError(
                f"config.yaml sets Postgres to port {self.port}, "
                "which belongs to another project. Use 5434 or another free port."
            )


@dataclass(frozen=True)
class DatasetConfig:
    url: str
    commit: str
    path: Path
    expected_counts: dict[str, int]


@dataclass(frozen=True)
class Config:
    postgres: PostgresConfig
    dataset: DatasetConfig


def load_config(path: Path = CONFIG_PATH) -> Config:
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    dataset = raw["dataset"]
    return Config(
        postgres=PostgresConfig(**raw["postgres"]),
        dataset=DatasetConfig(**{**dataset, "path": ROOT / dataset["path"]}),
    )

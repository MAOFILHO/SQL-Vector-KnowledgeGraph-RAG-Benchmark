"""Read config.yaml. This is the only place that knows its layout."""

from dataclasses import dataclass, replace
from decimal import Decimal
from pathlib import Path
from typing import Any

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

    @property
    def for_templates(self) -> "PostgresConfig":
        """The user that runs the query templates. The LLM's own SQL runs as `arms_user`."""
        return replace(self, arms_user=f"{self.arms_user}_templates")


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
class JudgeConfig:
    """The model is `judge_model`."""

    effort: str
    max_output_tokens: int  # per answer to judge, thinking included
    most_in_a_batch: int
    most_passages: int  # cited by one answer
    prompt: str


@dataclass(frozen=True)
class Price:
    """In dollars per million tokens."""

    input: Decimal
    output: Decimal
    long_prompt_over: int | None = None  # tokens. A longer prompt costs more, and so does its reply
    long_prompt_times: Decimal = Decimal(1)


@dataclass(frozen=True)
class ExpectedTokens:
    input: int
    output: int


@dataclass(frozen=True)
class PlanConfig:
    """What is still to be paid for. Counts only, so that nobody needs to open the questions."""

    arms: int
    test_questions: int
    judged_test_questions: int
    test_runs: int
    arms_without_templates: int  # sql and kg, in the extra multi-hop test
    questions_without_templates: int
    development_questions: int
    judged_development_questions: int
    answers_written_to_check_the_judge: int  # wrong on purpose. The most that can be needed
    tuning_passes: int
    development_judge_rounds: int
    tokens_per_answer: ExpectedTokens
    tokens_per_judge_call: ExpectedTokens


@dataclass(frozen=True)
class SpendingConfig:
    max_spend_usd: Decimal  # for the whole project, not per run
    max_tuning_usd: Decimal  # of `max_spend_usd`
    batch_price_times: Decimal
    prices: dict[str, Price]  # by model
    plan: PlanConfig


@dataclass(frozen=True)
class Config:
    postgres: PostgresConfig
    neo4j: Neo4jConfig
    dataset: DatasetConfig
    llm: LLMConfig
    judge_model: str
    judge: JudgeConfig
    spending: SpendingConfig


def load_config(path: Path = CONFIG_PATH) -> Config:
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    dataset = raw["dataset"]
    return Config(
        postgres=PostgresConfig(**raw["postgres"]),
        neo4j=Neo4jConfig(**raw["neo4j"]),
        dataset=DatasetConfig(**{**dataset, "path": ROOT / dataset["path"]}),
        llm=LLMConfig(**raw["llm"]),
        judge_model=raw["judge_model"],
        judge=JudgeConfig(**raw["judge"]),
        spending=_spending(raw["spending"]),
    )


def _spending(raw: dict[str, Any]) -> SpendingConfig:
    plan = raw["plan"]
    tokens = {
        key: ExpectedTokens(**plan[key]) for key in ("tokens_per_answer", "tokens_per_judge_call")
    }
    return SpendingConfig(
        max_spend_usd=_exact(raw["max_spend_usd"]),
        max_tuning_usd=_exact(raw["max_tuning_usd"]),
        batch_price_times=_exact(raw["batch_price_times"]),
        prices={model: _price(price) for model, price in raw["prices"].items()},
        plan=PlanConfig(**{**plan, **tokens}),
    )


def _price(raw: dict[str, Any]) -> Price:
    exact = {key: _exact(value) for key, value in raw.items() if key != "long_prompt_over"}
    return Price(**exact, long_prompt_over=raw.get("long_prompt_over"))


def _exact(number: float) -> Decimal:
    """The number as it is written in config.yaml: 0.1, not 0.1000000000000000055."""
    return Decimal(str(number))

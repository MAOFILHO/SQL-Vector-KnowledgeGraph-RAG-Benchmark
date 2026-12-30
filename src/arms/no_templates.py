"""The sql and kg arms without the query templates, for the extra test in SPEC section 4.

They are made from the normal arms, so everything except the three removed tools is the same.
"""

from collections.abc import Iterator
from contextlib import contextmanager

from src.arms.arm import Arm
from src.arms.kg import kg_arm
from src.arms.llm import LLM
from src.arms.sql import sql_arm
from src.config import Config

REMOVED = ("find_company", "shortest_path", "within_hops")


@contextmanager
def arms_without_templates(config: Config, llm: LLM) -> Iterator[list[Arm]]:
    """`sql-no-templates` and `kg-no-templates`. The names keep their answers apart."""
    with sql_arm(config, llm) as sql, kg_arm(config, llm) as kg:
        yield [
            Arm(
                f"{arm.name}-no-templates",
                arm.schema,
                [tool for tool in arm.tools if tool.name not in REMOVED],
                llm,
                config.llm,
            )
            for arm in (sql, kg)
        ]

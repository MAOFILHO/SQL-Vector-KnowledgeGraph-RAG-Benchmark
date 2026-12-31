"""`make report`: write REPORT.md and its charts from the saved results. No LLM and no database.

The text is in template.md. Every {{name}} in it is a value from values.py.
"""

import re
import sys
from collections.abc import Mapping
from pathlib import Path

from src.config import ROOT, load_config
from src.held_out import NotReady, read_questions
from src.report.charts import solved_chart, speed_chart
from src.report.values import NAMES, Loaded, all_values, load, solved_counts
from src.score.__main__ import load_facts
from src.score.correct import MEANING, Scorer
from src.score.results import Marked
from src.speed.__main__ import RUN_3
from src.speed.tables import load_run

TEMPLATE = Path(__file__).with_name("template.md")
REPORT = ROOT / "REPORT.md"
CHARTS = ROOT / "results/report"
PLACE = re.compile(r"\{\{(\w+)\}\}")


def fill(template: str, values: Mapping[str, str]) -> str:
    asked = set(PLACE.findall(template))
    if unknown := asked - values.keys():
        raise ValueError(f"The template asks for values that do not exist: {sorted(unknown)}")
    if unused := values.keys() - asked:
        raise ValueError(f"The template never uses these values: {sorted(unused)}")
    return PLACE.sub(lambda match: values[match.group(1)], template)


def draw_charts(loaded: Loaded, folder: Path) -> None:
    marked = Marked(
        loaded.held.questions, loaded.main, Scorer(loaded.network), loaded.judged.verdicts
    )
    unreliable = None if loaded.judged.check.reliable else MEANING
    solved_chart(solved_counts(marked), NAMES, unreliable, folder / "solved.svg")
    for result in load_run(RUN_3):
        network = result["network"]
        if network["nodes"] == 20_000 and (links := network["links_per_node"]) in (10, 100):
            speed_chart(result, folder / f"speed-{links}-links.svg")


def main() -> None:
    config = load_config()
    loaded = load(config, read_questions(), load_facts(config))
    REPORT.write_text(
        fill(TEMPLATE.read_text(encoding="utf-8"), all_values(loaded)), encoding="utf-8"
    )
    draw_charts(loaded, CHARTS)
    print(f"Written: {REPORT.relative_to(ROOT)}, and the charts in {CHARTS.relative_to(ROOT)}/")


if __name__ == "__main__":
    try:
        main()
    except (NotReady, ValueError) as error:
        sys.exit(str(error))

"""Every number in the report, worked out from the saved results. It calls no LLM and no database."""

import json
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from statistics import mean, median
from typing import Any, NamedTuple

from src.arms.no_templates import REMOVED
from src.attempts import Attempt, Attempts, Question
from src.config import ROOT, Config
from src.freeze import SAVED
from src.gold.network import Network
from src.gold.records import Records
from src.held_out import FILE, REAL, HeldOut
from src.judge import files as judge_files
from src.judge import load_items
from src.load.normalise import Facts
from src.score.__main__ import BUILD_EFFORT, judged_items
from src.score.correct import (
    MEANING,
    MULTI_HOP,
    NO_ANSWER,
    TEXT_LINKS,
    TYPES,
    Outcome,
    Scorer,
    count_companies,
)
from src.score.judge import Verdicts
from src.score.judge_check import SHEET_SIZE, WRITTEN_SIZE, Check, check_judge, read_sheet
from src.score.results import (
    ARMS,
    COMPARISONS,
    EXTRA_ARMS,
    NO_DIFFERENCE,
    NOT_RELIABLE,
    Judged,
    Marked,
    bare_id_answers,
    compare,
    conclusions,
    verdicts_if_ids_counted,
)
from src.score.second_check import LEAST_AGREED, SIZE, SecondCheck, agreement
from src.score.statistics import interval, mcnemar
from src.score.tool_use import Reason, ToolUse
from src.speed.__main__ import RUN_3
from src.speed.tables import (
    HOPS,
    RUN_1,
    RUN_2,
    crossover,
    crossover_table,
    fastest_postgres,
    hops_table,
    in_ms,
    load_run,
    medians,
    network_name,
)

NAMES = {"sql": "SQL", "vector": "Vector", "kg": "Graph", "router": "Router"}
EXTRA_NAMES = {
    "sql": "SQL",
    "sql-no-templates": "SQL, no ready-made tools",
    "kg": "Graph",
    "kg-no-templates": "Graph, no ready-made tools",
}
ASKS = {
    "lookup": "find one fact",
    "totals": "count or rank",
    MULTI_HOP: "find a chain of shared directors",
    MEANING: "say what a text says",
    TEXT_LINKS: "find linked companies whose text names a topic",
    NO_ANSWER: "notice that the data does not say",
}
EXPECTED = {  # SPEC section 5, written before the test run
    "lookup": "SQL or Graph",
    "totals": "SQL",
    MULTI_HOP: "Graph",
    MEANING: "Vector",
    TEXT_LINKS: "Router",
    NO_ANSWER: "none",
}
UNRELIABLE = f" ({NOT_RELIABLE})"
FINAL_TUNING_ROUND = 3
EARLIER = {"earlier_sparse_hops": "4", "earlier_dense_3": "13", "earlier_dense_5": "56"}  # SPEC 7
SMALLEST_LIMIT = 0.05 / len(COMPARISONS)  # Holm, for the smallest of the six p-values


@dataclass(frozen=True)
class Loaded:
    config: Config
    held: HeldOut
    network: Network
    records: Records
    main: list[Attempt]
    extra: list[Attempt]
    judged: Judged
    first_check: Check
    judged_only: int  # real development answers that are not on the sheet of the first check
    candidates: dict[str, set[int]]
    text_companies: set[int]
    effort: dict[str, dict[str, float]]


def load(config: Config, held: HeldOut, facts: Facts) -> Loaded:
    records = Records(facts)
    items, verdicts = judged_items(config, REAL, held, facts), Verdicts(REAL.verdicts)
    found = {
        (i.question_id, i.arm, i.run): verdict for i in items if (verdict := verdicts.find(i))
    }
    judged = Judged(found, agreement(SecondCheck(REAL.second_check), items, verdicts))

    paths = judge_files(FINAL_TUNING_ROUND)
    scores, first_items = read_sheet(paths.sheet), load_items(config, paths, facts)
    rows = [json.loads(line) for line in FILE.read_text(encoding="utf-8").splitlines()]
    return Loaded(
        config=config,
        held=held,
        network=Network(records),
        records=records,
        main=Attempts(REAL.attempts).all(),
        extra=Attempts(REAL.without_templates).all(),
        judged=judged,
        first_check=check_judge(scores, first_items, Verdicts(paths.verdicts)),
        judged_only=sum(
            not i.written_to_check and i.answer_id not in scores for i in first_items
        ),
        candidates={
            row["question_id"]: {c["company"] for c in row["candidates"]}
            for row in rows
            if row["type"] == TEXT_LINKS
        },
        text_companies={chunk.company_cik for chunk in facts.chunks},
        effort=json.loads(BUILD_EFFORT.read_text(encoding="utf-8")),
    )


def check(claim: str, true: bool) -> None:
    """For what the text says in words. New results must not leave a wrong sentence behind."""
    if not true:
        raise ValueError(f"No longer true: {claim}. Rewrite the text of the report.")


def table(header: Sequence[str], rows: Sequence[Sequence[str]]) -> str:
    lines = [header, ["---"] * len(header), *rows]
    return "\n".join(f"| {' | '.join(line)} |" for line in lines)


def count_of(pair: tuple[int, int]) -> str:
    return f"{pair[0]} of {pair[1]}"


def with_interval(right: int, asked: int) -> str:
    low, high = interval([(right, asked)])
    return f"{right} of {asked} ({low * 100:.0f}–{high:.0%})"


def all_values(loaded: Loaded) -> dict[str, str]:
    marked = Marked(
        loaded.held.questions, loaded.main, Scorer(loaded.network), loaded.judged.verdicts
    )
    parts = [
        _plan(loaded),
        _accuracy(marked, loaded),
        _meaning(marked, loaded),
        _without_tools(loaded),
        _time_and_cost(marked, loaded),
        _limits(loaded),
        _speed(),
    ]
    values: dict[str, str] = {}
    for part in parts:
        if twice := values.keys() & part.keys():
            raise ValueError(f"These values exist twice: {sorted(twice)}")
        values |= part
    return values


def solved_counts(marked: Marked) -> dict[str, dict[str, tuple[int, int]]]:
    return {
        type_: {arm: (len(marked.solved(arm, type_)), len(marked.asked(type_))) for arm in ARMS}
        for type_ in TYPES
    }


def averages(marked: Marked) -> list[str]:
    """For each arm, with every question type at the same weight."""
    found = []
    for arm in ARMS:
        pairs = [(len(marked.solved(arm, t)), len(marked.asked(t))) for t in TYPES]
        low, high = interval(pairs)
        found.append(f"{mean(k / n for k, n in pairs):.0%} ({low * 100:.0f}–{high:.0%})")
    return found


def _plan(loaded: Loaded) -> dict[str, str]:
    llm, plan, counts = loaded.config.llm, loaded.config.spending.plan, loaded.config.dataset
    frozen = json.loads((ROOT / SAVED).read_text(encoding="utf-8"))
    expected = counts.expected_counts
    needed = next(n for n in range(1, 100) if mcnemar(n, 0) <= SMALLEST_LIMIT)
    return {
        "questions": str(len(loaded.held.questions)),
        "main_answers": f"{len(loaded.main):,}",
        "extra_answers": f"{len(loaded.extra):,}",
        "answers_each": str(len(loaded.held.questions) * plan.test_runs),
        "development_questions": str(plan.development_questions),
        "arm_model": llm.arm_model,
        "judge_model": loaded.config.judge_model,
        "most_calls": str(llm.max_tool_calls),
        "most_characters": f"{llm.max_result_characters:,}",
        "fingerprint": frozen["fingerprint"][:12],
        "companies": f"{expected['companies in companies.jsonl']:,}",
        "insider_rows": f"{expected['insider link rows']:,}",
        "text_companies": str(expected["companies with 10-K text"]),
        "smallest_split": f"{needed} to 0",
        "total_paid": f"${_total_paid():.2f}",
        "limit_usd": f"${loaded.config.spending.max_spend_usd:.0f}",
    }


def _total_paid(folder: Path = ROOT / "results") -> Decimal:
    """Every saved answer and verdict holds what it cost."""
    total = Decimal(0)
    for path in sorted(folder.glob("*/*.jsonl")):
        for line in path.read_text(encoding="utf-8").splitlines():
            total += Decimal(json.loads(line).get("paid_usd", "0"))
    return total


def _accuracy(marked: Marked, loaded: Loaded) -> dict[str, str]:
    solved = solved_counts(marked)
    found = [compare(marked, type_) for type_ in COMPARISONS]
    results = dict(zip(COMPARISONS, conclusions(found), strict=True))
    check("no planned comparison has a winner", set(results.values()) == {NO_DIFFERENCE})
    check("the meaning scores are not reliable", not loaded.judged.check.reliable)
    for type_ in ("lookup", "totals"):
        perfect = all(k == n for k, n in (solved[type_][a] for a in ("sql", "kg", "router")))
        check(f"SQL, Graph and Router solved all {type_} questions", perfect)

    def mark(type_: str) -> str:
        return UNRELIABLE if type_ == MEANING else ""

    def by_type(cell: Any) -> str:
        return table(
            ["Question type", *NAMES.values()],
            [[type_ + mark(type_), *(str(cell(arm, type_)) for arm in ARMS)] for type_ in TYPES],
        )

    outcomes = {arm: marked.outcomes(arm) for arm in ARMS}
    check("no reply was cut off", not any(o[Outcome.CUT_OFF] for o in outcomes.values()))
    labels = [
        ("Correct", [outcomes[a][Outcome.CORRECT] for a in ARMS]),
        ("Wrong but confident", [outcomes[a][Outcome.WRONG] for a in ARMS]),
        ("– of these, a format error only", [marked.format_errors(a) for a in ARMS]),
        ("Abstained, although the data has the answer", [outcomes[a][Outcome.ABSTAINED] for a in ARMS]),
        ("Reply cut off at the output token limit", [outcomes[a][Outcome.CUT_OFF] for a in ARMS]),
        ("No final answer for another reason", [outcomes[a][Outcome.NO_ANSWER] for a in ARMS]),
    ]
    hops = loaded.held.hops
    depth_rows = []
    for depth in sorted(set(hops.values())):
        ids = {id_ for id_, count in hops.items() if count == depth}
        right = [len(marked.solved(arm, MULTI_HOP) & ids) for arm in ARMS]
        depth_rows.append([str(depth), *(f"{n} of {len(ids)}" for n in right)])

    wrong_abstentions = [
        a for arm in ARMS for a in marked.of(arm, NO_ANSWER) if not a.answer.abstained
    ]
    all_format = marked.format_errors("sql") == marked.outcomes("sql", MULTI_HOP)[Outcome.WRONG]
    check("all wrong SQL multi-hop answers are format errors", all_format)
    gold = {q.question_id: q.gold for q in marked.questions}
    named = [
        [count_companies(gold[a.question_id], a.answer) for a in marked.of(arm, TEXT_LINKS)]
        for arm in ARMS
    ]

    def cut(arm: str, type_: str) -> str:
        calls = [call for a in marked.of(arm, type_) for call in a.answer.calls]
        return f"{sum(call.result_cut for call in calls)} of {len(calls)}"

    sql_missed = set(marked.asked(MULTI_HOP)) - marked.solved("sql", MULTI_HOP)
    return {
        "decision_table": table(
            ["Question type", "Planned comparison", "Which one is better?", *(
                f"{name} solved" for name in NAMES.values()
            )],
            [
                [
                    f"**{c.type}**{mark(c.type)}: {ASKS[c.type]}",
                    f"{NAMES[c.first]} vs {NAMES[c.second]}",
                    f"**{results[c.type]}**{mark(c.type)}",
                    *(count_of(solved[c.type][arm]) for arm in ARMS),
                ]
                for c in found
            ],
        ),
        "comparisons_table": table(
            ["Question type", "Compared", "Solved only by the first", "Solved only by the second", "p-value", "Result"],
            [
                [c.type, f"{NAMES[c.first]} vs {NAMES[c.second]}", str(c.only_first),
                 str(c.only_second), f"{c.p:.3f}", results[c.type] + mark(c.type)]
                for c in found
            ],
        ),  # fmt: skip
        "solved_table": table(
            ["Question type", *NAMES.values()],
            [
                *(
                    [type_ + mark(type_), *(with_interval(*solved[type_][arm]) for arm in ARMS)]
                    for type_ in TYPES
                ),
                ["Average of the types (holds the meaning scores, which are not reliable)", *averages(marked)],
            ],
        ),
        "expected_table": table(
            ["Question type", "Expected winner", "Solved by the expected one", "What the planned test says"],
            [
                [
                    type_ + mark(type_),
                    EXPECTED[type_],
                    ", ".join(
                        f"{name} {count_of(solved[type_][arm])}"
                        for arm, name in NAMES.items()
                        if name in EXPECTED[type_]
                    ) or "–",
                    results[type_] + mark(type_),
                ]
                for type_ in TYPES
            ],
        ),
        "outcomes_table": table(
            ["What happened", *NAMES.values()],
            [[label, *map(str, cells)] for label, cells in labels],
        ),
        "wrong_table": by_type(lambda arm, t: marked.outcomes(arm, t)[Outcome.WRONG]),
        "abstained_table": by_type(lambda arm, t: marked.outcomes(arm, t)[Outcome.ABSTAINED]),
        "depth_table": table(["Board hops", *NAMES.values()], depth_rows),
        "companies_table": table(
            ["Companies in the answers", *NAMES.values()],
            [
                ["Right", *(str(sum(c.right for c in mine)) for mine in named)],
                ["Missed", *(str(sum(c.missed for c in mine)) for mine in named)],
                ["Wrongly added", *(str(sum(c.added for c in mine)) for mine in named)],
            ],
        ),
        "cuts_table": by_type(cut).replace(UNRELIABLE, ""),
        "vector_abstained": str(outcomes["vector"][Outcome.ABSTAINED]),
        "vector_wrong_totals": str(marked.outcomes("vector", "totals")[Outcome.WRONG]),
        "solved_vector_lookup": count_of(solved["lookup"]["vector"]),
        "solved_vector_totals": count_of(solved["totals"]["vector"]),
        "solved_vector_multi_hop": count_of(solved[MULTI_HOP]["vector"]),
        "solved_sql_multi_hop": count_of(solved[MULTI_HOP]["sql"]),
        "solved_kg_multi_hop": count_of(solved[MULTI_HOP]["kg"]),
        **{f"solved_{arm}_text_links": count_of(solved[TEXT_LINKS][arm]) for arm in ARMS},
        "sql_format_errors": str(marked.format_errors("sql")),
        "sql_multi_hop_missed": str(len(sql_missed)),
        "no_answer_wrong": str(len(wrong_abstentions)),
        "no_answer_wrong_questions": str(len({a.question_id for a in wrong_abstentions})),
        "failed_calls": ", ".join(
            f"{name} {sum(c.failed for a in marked.of(arm) for c in a.answer.calls)}"
            f" of {sum(len(a.answer.calls) for a in marked.of(arm)):,}"
            for arm, name in NAMES.items()
        ),
    }  # fmt: skip


def _meaning(marked: Marked, loaded: Loaded) -> dict[str, str]:
    asked = [q for q in loaded.held.questions if q.type == MEANING]
    verdicts, second = loaded.judged.verdicts, loaded.judged.check
    bare = bare_id_answers(asked, loaded.main)
    counted = Marked(
        asked, loaded.main, Scorer(loaded.network), verdicts_if_ids_counted(bare, verdicts)
    )
    bare_keys = {(a.question_id, a.arm, a.run) for a in bare}
    about_ids = sum(
        (item.question_id, item.arm, item.run) in bare_keys for item, _, _ in second.disagreements
    )
    still_low = second.agreed + about_ids < LEAST_AGREED
    check("without the bare IDs, the second check fails too", still_low)
    for arm in ARMS:
        same = marked.solved(arm, MEANING) == marked.solved(arm, MEANING, with_proof=True)
        check("correct and correct with proof are the same", same)
        gained = len(counted.solved(arm, MEANING)) - len(marked.solved(arm, MEANING))
        check("each setup would solve one more question if the ID counted", gained == 1)

    def answers(arm: str, proven: bool) -> str:
        mine = [v for (_, a, _), v in verdicts.items() if a == arm]
        return f"{sum(v.supported is True if proven else v.correct is True for v in mine)} of {len(mine)}"

    def solved(source: Marked, proven: bool = False) -> list[str]:
        return [with_interval(len(source.solved(a, MEANING, proven)), len(asked)) for a in ARMS]

    first = loaded.first_check
    return {
        "meaning_table": table(
            ["Not reliable", *NAMES.values()],
            [
                ["Questions solved: correct (the main score)", *solved(marked)],
                ["Questions solved: correct with proof", *solved(marked, proven=True)],
                ["Single answers: correct", *(answers(a, False) for a in ARMS)],
                ["Single answers: correct with proof", *(answers(a, True) for a in ARMS)],
            ],
        ),
        "bare_id_table": table(
            ["Not reliable", *NAMES.values()],
            [["Main score", *solved(marked)], ["If the right ID counted as the name", *solved(counted)]],
        ),
        "bare_ids": str(len(bare)),
        "bare_id_questions": str(len({a.question_id for a in bare})),
        "bare_ids_accepted": str(sum(verdicts[key].correct is True for key in bare_keys)),
        "bare_ids_rejected": str(sum(verdicts[key].correct is not True for key in bare_keys)),
        "bare_id_disagreements": str(about_ids),
        "agreed_without_bare_ids": str(second.agreed + about_ids),
        "second_agreed": str(second.agreed),
        "second_size": str(SIZE),
        "second_least": str(LEAST_AGREED),
        "second_differ": str(len(second.disagreements)),
        "second_right_rejected": str(sum(owner.right for _, owner, _ in second.disagreements)),
        "second_wrong_accepted": str(sum(not owner.right for _, owner, _ in second.disagreements)),
        "judged_answers": str(len(verdicts)),
        "first_agreed": str(first.agreed),
        "first_size": str(SHEET_SIZE),
        "first_written": str(WRITTEN_SIZE),
        "first_real": str(SHEET_SIZE - WRITTEN_SIZE),
        "first_judged_only": str(loaded.judged_only),
        "first_wrong_accepted": f"{first.wrong_accepted} of {first.owner_wrong}",
        "first_right_rejected": f"{first.right_rejected} of {first.owner_right}",
    }  # fmt: skip


def _without_tools(loaded: Loaded) -> dict[str, str]:
    questions = [q for q in loaded.held.questions if q.type in (MULTI_HOP, TEXT_LINKS)]
    everything = [*loaded.main, *loaded.extra]
    marked = Marked(questions, everything, Scorer(loaded.network), {})
    text_links = [q for q in questions if q.type == TEXT_LINKS]
    most_calls = loaded.config.llm.max_tool_calls
    use = ToolUse(text_links, loaded.candidates, everything, most_calls)
    reasons = {arm: use.reasons(arm) for arm in EXTRA_ARMS}

    def beside(type_: str) -> str:
        asked = len(marked.asked(type_))
        outcomes = [marked.outcomes(arm, type_) for arm in EXTRA_ARMS]
        return table(
            ["Description only", *EXTRA_NAMES.values()],
            [
                ["Questions solved", *(with_interval(len(marked.solved(a, type_)), asked) for a in EXTRA_ARMS)],
                ["Wrong but confident", *(str(o[Outcome.WRONG]) for o in outcomes)],
                ["– of these, a format error only", *(str(marked.format_errors(a, type_)) for a in EXTRA_ARMS)],
                ["Abstained", *(str(o[Outcome.ABSTAINED]) for o in outcomes)],
            ],
        )  # fmt: skip

    def incorrect(arm: str) -> int:
        right, all_ = use.answers(arm)
        return all_ - right

    asked = len(text_links)
    values = {
        "extra_multi_hop_table": beside(MULTI_HOP),
        "extra_text_links_table": beside(TEXT_LINKS),
        "reasons_table": table(
            ["Why an answer was not correct (the first reason that fits)", *EXTRA_NAMES.values()],
            [
                *([reason, *(str(reasons[a][reason]) for a in EXTRA_ARMS)] for reason in Reason),
                ["**All answers that were not correct**", *(
                    f"**{incorrect(a)} of {use.answers(a)[1]}**" for a in EXTRA_ARMS
                )],
            ],
        ),
        "what_if_table": table(
            ["Questions solved", *EXTRA_NAMES.values()],
            [
                ["As scored", *(f"{use.solved(a)} of {asked}" for a in EXTRA_ARMS)],
                ["If no company outside the three steps had been named", *(
                    f"{use.solved(a, drop_outside=True)} of {asked}" for a in EXTRA_ARMS
                )],
            ],
        ),
        "ready_made_tools": ", ".join(f"`{name}`" for name in REMOVED),
        "router_what_if": f"{use.solved('router')} to {use.solved('router', drop_outside=True)}",
        "calls_left": str(most_calls - 2),
    }  # fmt: skip
    for arm in (*EXTRA_ARMS, "router"):
        filtered, own = use.own_link_queries(arm)
        values[f"{arm.replace('-no-templates', '_alone')}_filtered"] = f"{filtered} of {own}"
        if arm in ("sql", "kg"):
            alone = f"{arm}-no-templates"
            values[f"solved_{arm}_alone_text_links"] = f"{use.solved(alone)} of {asked}"
            check(f"with the tools, {arm} never checked for directors", filtered == 0)
            check(f"{arm} solved more without the tools", use.solved(alone) > use.solved(arm))
    for arm in ("sql", "kg"):
        both_right, both = use.used_both_tools(arm)
        values |= {
            f"{arm}_both_tools": str(both),
            f"{arm}_both_tools_right": str(both_right),
            f"{arm}_incorrect": str(incorrect(arm)),
            f"{arm}_outside": str(reasons[arm][Reason.OUTSIDE]),
            f"{arm}_out_of_calls": str(reasons[arm][Reason.OUT_OF_CALLS_WITH_TOOLS]),
            f"{arm}_both_problems": str(use.both_problems(arm)),
        }
    return values


def _time_and_cost(marked: Marked, loaded: Loaded) -> dict[str, str]:
    def seconds(attempts: Sequence[Attempt]) -> str:
        return f"{median(a.answer.total_ms for a in attempts) / 1000:.1f} s"

    def usd(attempts: Sequence[Attempt]) -> Decimal:
        return sum((Decimal(a.paid_usd) for a in attempts), Decimal(0)) / len(attempts) * 1000

    def tokens(attempts: Sequence[Attempt]) -> str:
        used = [a.answer.tokens for a in attempts]
        return f"{mean(t.input for t in used):,.0f} / {mean(t.output for t in used):,.0f}"

    mine = {arm: marked.of(arm) for arm in ARMS}
    outcomes = {arm: marked.outcomes(arm) for arm in ARMS}
    effort = loaded.effort
    all_seconds = sum(e["load_seconds"] for e in effort.values())
    all_bytes = sum(e["storage_bytes"] for e in effort.values())
    loads = [f"{e['load_seconds']:.0f} s" for e in effort.values()]
    stores = [f"{e['storage_bytes'] / 1_000_000:.0f} MB" for e in effort.values()]
    return {
        "arms_table": table(
            ["Measure", *NAMES.values()],
            [
                ["Questions solved, average of the six types*", *averages(marked)],
                ["Wrong but confident answers*", *(str(outcomes[a][Outcome.WRONG]) for a in ARMS)],
                ["Abstained, although the data has the answer*", *(str(outcomes[a][Outcome.ABSTAINED]) for a in ARMS)],
                ["Time for one answer, median", *(seconds(mine[a]) for a in ARMS)],
                ["– of this, in the database", *(
                    f"{median(x.answer.db_ms for x in mine[a]) / 1000:.2f} s" for a in ARMS
                )],
                ["LLM cost of 1,000 answers", *(f"${usd(mine[a]):.2f}" for a in ARMS)],
                ["Build effort: time to load", *loads, f"{all_seconds:.0f} s (all three)"],
                ["Build effort: storage", *stores, f"{all_bytes / 1_000_000:.0f} MB (all three)"],
            ],
        ),
        "tokens_table": table(
            ["Question type", *NAMES.values()],
            [[t, *(tokens(marked.of(a, t)) for a in ARMS)] for t in TYPES],
        ),
        "time_table": table(
            ["Question type", *NAMES.values()],
            [[t, *(seconds(marked.of(a, t)) for a in ARMS)] for t in TYPES],
        ),
        "cost_table": table(
            ["Question type", *NAMES.values()],
            [[t, *(f"${usd(marked.of(a, t)):.2f}" for a in ARMS)] for t in TYPES],
        ),
    }  # fmt: skip


def _limits(loaded: Loaded) -> dict[str, str]:
    used = Counter(c for group in loaded.candidates.values() for c in group)
    return {
        "text_links_questions": str(len(loaded.candidates)),
        "text_companies_linked": str(len(_with_neighbours(loaded))),
        "text_links_companies": str(len(used)),
        "text_links_most_used": str(max(used.values())),
    }


def _with_neighbours(loaded: Loaded) -> set[int]:
    """Companies with 10-K text that share a director with another company."""
    records = loaded.records
    return {
        company
        for company in loaded.text_companies
        if any(records.boards[d] - {company} for d in records.directors.get(company, ()))
    }


class Gap(NamedTuple):
    ratio: float  # Postgres time / Neo4j time
    network: str
    hops: int
    style: str
    postgres: float
    neo4j: float


def _speed() -> dict[str, str]:
    before, second, now = load_run(RUN_1), load_run(RUN_2), load_run(RUN_3)
    sparse, dense = (_with_links(now, links) for links in (10, 100))

    ratios = [
        new / old
        for one, two in zip(before, second, strict=True)
        for old, new in zip(medians(one, "postgres"), medians(two, "postgres"), strict=True)
    ]

    def gaps(
        run: list[dict[str, Any]], postgres: Callable[[dict[str, Any]], list[tuple[float, str]]]
    ) -> list[Gap]:
        return [
            Gap(p / n, network_name(result), hops, style, p, n)
            for result in run
            for hops, (p, style), n in zip(
                HOPS, postgres(result), medians(result, "neo4j"), strict=True
            )
        ]

    def recursive(result: dict[str, Any]) -> list[tuple[float, str]]:
        return [(time, "recursive") for time in medians(result, "postgres")]

    smallest = min(gaps(now, fastest_postgres))
    largest = max(gaps(now, fastest_postgres))
    by_run = [max(gaps(run, recursive)) for run in (before, second, now)]
    check("Neo4j's largest lead is always at 100 links and 6 hops", all(
        (gap.network, gap.hops) == (network_name(dense), 6) for gap in (largest, *by_run)
    ))
    check("the largest lead over the fastest style is over the traversal", largest.style == "traversal")
    check("the leads over the recursive query are about the same in all runs",
          max(by_run).ratio - min(by_run).ratio < 1.5)
    failed = [
        f"{'Postgres' if c['engine'] == 'postgres' else 'DuckDB'} with "
        f"{r['network']['links_per_node']} links at {c['hops']} hops"
        for r in now
        for c in r["cells"]
        if c["status"] not in ("finished", "skipped")
    ]
    stopped = [c for r in now for c in r["cells"] if c["status"] != "finished"]
    only_sql = all(c["style"] == "simple" and c["engine"] != "neo4j" for c in stopped)
    check("only simple SQL queries did not finish", only_sql)
    check("no query timed out", all(c["status"] != "timeout" for c in stopped))
    check("run 2 did not make Postgres faster", median(ratios) >= 1)
    first_hop = all(
        fastest_postgres(r)[0][0] < min(medians(r, "duckdb")[0], medians(r, "neo4j")[0]) for r in now
    )
    check("Postgres was fastest at 1 hop in every network", first_hop)
    check("at 10 links, Postgres beats Neo4j through 4 hops", crossover(
        [time for time, _ in fastest_postgres(sparse)], medians(sparse, "neo4j")
    ) == 5)
    check("the traversal changed no crossover point", all(
        crossover([time for time, _ in fastest_postgres(r)], medians(r, "neo4j"))
        == crossover(medians(r, "postgres"), medians(r, "neo4j"))
        for r in now
    ))
    small = zip(medians(sparse, "duckdb")[4:], medians(sparse, "neo4j")[4:], strict=True)
    check("DuckDB beats Neo4j at 5 and 6 hops at 10 links", all(d < n for d, n in small))
    dense_neo = medians(dense, "neo4j")
    check("Neo4j is the fastest from 2 hops at 100 links", all(
        neo < min(duck, postgres)
        for neo, duck, (postgres, _) in list(
            zip(dense_neo, medians(dense, "duckdb"), fastest_postgres(dense), strict=True)
        )[1:]
    ))
    [big] = [r for r in now if r["network"]["nodes"] == 200_000]
    duck_big, neo_big = medians(big, "duckdb"), medians(big, "neo4j")
    check("Neo4j beats DuckDB at 5 hops in the large network", neo_big[4] < duck_big[4])
    odd = [medians(_with_links(run, 25), "postgres")[2] for run in (before, second, now)]
    check("the slow result of run 2 did not come back", odd[2] < 1.1 * odd[0])

    def ahead(times: Sequence[float], hops: int) -> str:
        return f"{times[hops - 1] / dense_neo[hops - 1]:.1f}"

    dense_fastest = [time for time, _ in fastest_postgres(dense)]
    dense_recursive = medians(dense, "postgres")
    settings = {engine: now[0]["engine_settings"][engine] for engine in ("postgres", "duckdb", "neo4j")}
    machine = now[0]["machine"]
    return {
        **EARLIER,
        "speed_sparse_table": hops_table(sparse, slowest=True),
        "speed_dense_table": hops_table(dense, slowest=True),
        "crossings_table": crossover_table(now),
        "gap": f"{largest.ratio:.1f}",
        "gap_times": f"{in_ms(largest.postgres)} vs {in_ms(largest.neo4j)}",
        **{f"gap_run_{run}": f"{gap.ratio:.1f}" for run, gap in enumerate(by_run, start=1)},
        "gap_run_3_times": f"{in_ms(by_run[2].postgres)} vs {in_ms(by_run[2].neo4j)}",
        "postgres_gap": f"{1 / smallest.ratio:.1f}",
        "postgres_gap_where": f"{smallest.hops} hop ({in_ms(smallest.postgres)} vs {in_ms(smallest.neo4j)})",
        "dense_postgres_3": ahead(dense_fastest, 3),
        "dense_postgres_5": ahead(dense_fastest, 5),
        "dense_recursive_3": ahead(dense_recursive, 3),
        "dense_recursive_5": ahead(dense_recursive, 5),
        "dense_duckdb_6": ahead(medians(dense, "duckdb"), 6),
        "big_5": f"{in_ms(neo_big[4])} vs {in_ms(duck_big[4])}",
        "big_6": f"{in_ms(neo_big[5])} vs {in_ms(duck_big[5])}",
        "disk_limit": now[0]["engine_settings"]["postgres"]["temp_file_limit"].replace("GB", " GB"),
        "sparse_4": f"{in_ms(fastest_postgres(sparse)[3][0])} vs {in_ms(medians(sparse, 'neo4j')[3])}",
        "run_change": f"{median(ratios) - 1:+.0%}",
        "run_within": f"{sum(abs(r - 1) <= 0.15 for r in ratios)} of {len(ratios)}",
        **{f"odd_run_{run}": in_ms(time) for run, time in enumerate(odd, start=1)},
        "did_not_finish": "; ".join(failed),
        "settings_table": table(
            ["Engine", "Version", "Memory and other limits (runs 2 and 3)"],
            [
                [name, now[0]["engines"][engine].split(" ")[0],
                 ", ".join(f"`{key}` {value}" for key, value in settings[engine].items())]
                for engine, name in (("postgres", "Postgres"), ("duckdb", "DuckDB"), ("neo4j", "Neo4j"))
            ],
        ),
        "machine": f"{machine['processor']}, {machine['memory_gb']:.0f} GB",
        "speed_date": now[0]["date"],
    }  # fmt: skip


def _with_links(results: Sequence[Mapping[str, Any]], links: int) -> dict[str, Any]:
    [found] = [
        dict(r) for r in results
        if r["network"]["links_per_node"] == links and r["network"]["nodes"] == 20_000
    ]  # fmt: skip
    return found

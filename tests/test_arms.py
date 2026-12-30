"""The arms side by side, the router arm on real engines, and the kg arm, with fake LLMs. Needs `make up`.

Postgres and Neo4j hold all the facts here. The vector store holds a small part of them.
"""

import json
from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager
from dataclasses import replace
from itertools import batched
from pathlib import Path
from typing import Any

import psycopg
import pytest
from neo4j import Query

from src.arms.arm import Answer, Arm, EngineNotIdle, ToolCall
from src.arms.kg import kg_arm
from src.arms.llm import LLM, FakeLLM, Request, Step, call_tool
from src.arms.no_templates import arms_without_templates
from src.arms.router import ROUTING_PROMPT, router_arm
from src.arms.sql import sql_arm
from src.arms.vector import vector_arm
from src.ask import CYPHER, EXAMPLE, ask, ask_router
from src.attempts import Attempts, Question, run_attempts
from src.config import ROOT, Config, load_config
from src.development import development_questions
from src.gold.network import Network
from src.gold.records import Records
from src.load.neo4j import admin_session
from src.load.normalise import Facts
from src.load.postgres import connect_admin, connect_arms, load_postgres
from src.load.vector import Embedder, load_vector
from src.show_templates import NoSuchCompany, TemplateFailed, show
from src.tune import PretendLLM, run
from tests.hidden_files import hidden_files_closed
from tests.neo4j_container import loaded_container
from tests.small_facts import small_counts, small_facts

PROJECT = load_config()
NAME = "benchmark_arms_test"
VECTOR_NAME = "benchmark_arms_vector_test"
DONE = call_tool("answer", {"answer": ["1"], "evidence_ids": [], "abstained": False})

OpenArm = Callable[[Config, LLM], AbstractContextManager[Arm]]
# Each arm, its tool, and a call that fails.
ARMS: dict[str, tuple[OpenArm, Step]] = {
    "sql": (sql_arm, call_tool("run_sql", {"query": "SELECT nme FROM companies"})),
    "vector": (vector_arm, call_tool("search", {"query": "a", "limit": -1})),
    "kg": (kg_arm, call_tool("run_cypher", {"query": "MATCH (c:Company RETURN c"})),
}


@pytest.fixture(scope="module")
def loaded(facts: Facts) -> Iterator[Config]:
    def remove() -> None:
        with connect_admin(PROJECT.postgres, autocommit=True) as admin:
            for name in (NAME, VECTOR_NAME):
                admin.execute(f"DROP DATABASE IF EXISTS {name} WITH (FORCE)")
            admin.execute(f"DROP ROLE IF EXISTS {NAME}, {NAME}_templates")

    remove()
    postgres = replace(
        PROJECT.postgres, database=NAME, vector_database=VECTOR_NAME, arms_user=NAME
    )
    with connect_admin(PROJECT.postgres, autocommit=True) as admin:
        admin.execute(f"CREATE DATABASE {NAME}")
    load_postgres(facts, postgres, PROJECT.dataset.expected_counts)
    small = small_facts(facts)
    embed = Embedder(PROJECT.dataset.model_path)
    load_vector(small, embed, postgres.vector_store, small_counts(small))
    with loaded_container(facts, "test-arms", port_offset=9) as neo4j:
        # The first query after a start is slow, and could reach the short limit of the tests.
        with admin_session(neo4j) as session:
            session.run(Query(CYPHER, timeout=60)).consume()
        yield replace(PROJECT, postgres=postgres, neo4j=neo4j)
    remove()


# --- side by side ---


def test_the_example_command_shows_and_saves_four_answers(
    loaded: Config, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = tmp_path / "example.jsonl"
    ask(loaded, path)
    shown = [line.split() for line in capsys.readouterr().out.splitlines()]
    attempts = Attempts(path).all()
    assert [c.result for a in attempts for c in a.answer.calls if c.failed] == []
    assert ["Arm", "sql", "vector", "kg", "router"] in shown
    assert ["Engines", "sql", "vector", "kg", "chose", "sql"] in shown
    assert ["Correct", "yes", "yes", "yes", "yes"] in shown
    assert ["LLM", "fake", "fake", "fake", "fake"] in shown
    assert [a.arm for a in attempts] == ["sql", "vector", "kg", "router"]
    for attempt in attempts:
        answer = attempt.answer
        assert attempt.correct and 0 < answer.db_ms <= answer.total_ms
        assert answer.tokens.input > 0 and answer.tokens.output > 0
        # Every arm cites the same rows in the same form.
        assert {e.split(":")[-1] for e in answer.evidence_ids} == set(EXAMPLE.gold)
        assert all(e.startswith("insider_link:") for e in answer.evidence_ids)
    saved = path.read_text()
    ask(loaded, path)
    assert "not asked again: 4" in capsys.readouterr().out
    assert path.read_text() == saved


def failed_calls(config: Config, name: str) -> tuple[list[Request], Answer]:
    open_arm, wrong = ARMS[name]
    llm = FakeLLM([wrong] * 4)
    with open_arm(config, llm) as arm:
        return llm.requests, arm.answer("Which one?")


def test_all_arms_send_the_same_prompt_and_model_settings(loaded: Config) -> None:
    requests = [failed_calls(loaded, name)[0][0] for name in ARMS]
    first = requests[0]
    for request in requests:
        assert request.system.startswith(loaded.llm.answer_prompt)
        assert "LAST FIRST MIDDLE" in loaded.llm.answer_prompt  # how names are stored
        assert request.system.count("LAST FIRST MIDDLE") == 1
        assert request.messages == first.messages
        assert request.tools[-1] == first.tools[-1]  # the answer tool
        assert len(request.tools) == (2 if request is requests[1] else 5)  # vector has no templates
        for setting in ("model", "effort", "max_output_tokens"):
            assert getattr(request, setting) == getattr(first, setting)


@pytest.mark.parametrize("name", ARMS)
def test_a_failed_query_returns_its_error_and_three_calls_are_the_limit(
    loaded: Config, name: str
) -> None:
    requests, answer = failed_calls(loaded, name)
    assert [call.failed for call in answer.calls] == [True] * 3
    for call, request in zip(answer.calls, requests[1:], strict=True):
        [sent] = request.messages[-1]["content"]
        assert call.result and call.result in sent["content"] and sent["is_error"]


def test_the_arms_get_descriptions_of_similar_length(loaded: Config) -> None:
    schemas, own_tools = [], []
    for name in ARMS:
        request = failed_calls(loaded, name)[0][0]
        schema = len(request.system) - len(loaded.llm.answer_prompt)
        schemas.append(schema)
        # The templates have the same descriptions in both arms that have them.
        own = [tool for tool in request.tools if tool["name"] not in TEMPLATES]
        own_tools.append(schema + len(json.dumps(own)))
    for lengths in (schemas, own_tools):
        assert max(lengths) <= 1.2 * min(lengths), lengths


# --- the tuning command ---


def test_tuning_on_real_engines_never_opens_the_test_questions(
    loaded: Config, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = tmp_path / "tuning.jsonl"
    with hidden_files_closed():
        run(loaded, path, PretendLLM(development_questions()))
    attempts = Attempts(path).all()
    assert len(attempts) == 4 * 28
    assert [call.result for a in attempts for call in a.answer.calls if call.failed] == []
    assert "Average of the types      55%           55%           55%           55%" in capsys.readouterr().out


# --- the router arm ---


def test_the_router_combines_links_and_text_in_one_answer(
    loaded: Config, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A development question: links from the graph, then a word search in Postgres."""
    path = tmp_path / "example.jsonl"
    ask_router(loaded, path)
    shown = [line.split() for line in capsys.readouterr().out.splitlines()]
    assert ["Engines", "chose", "sql,", "kg"] in shown
    [attempt] = Attempts(path).all()
    answer = attempt.answer
    assert attempt.correct and attempt.question_id == "dev-text-links-01"
    assert answer.routing and answer.routing.engines == ["sql", "kg"]
    assert [call.name for call in answer.calls] == ["kg_find_company", "kg_within_hops", "run_sql"]
    with connect_arms(loaded.postgres) as database:
        cited = database.execute(
            "SELECT DISTINCT company_cik::text FROM chunks WHERE chunk_id = ANY(%s)",
            [answer.evidence_ids],
        ).fetchall()
    assert sorted(cik for [cik] in cited) == sorted(answer.answer)


def test_the_router_can_use_all_three_engines_for_one_question(loaded: Config) -> None:
    llm = FakeLLM(
        [
            call_tool("choose_engines", {"engines": ["sql", "vector", "kg"]}),
            call_tool("run_sql", {"query": "SELECT 1 AS n"}),
            call_tool("search", {"query": "MCDONALDS CORP", "limit": 1}),
            call_tool("run_cypher", {"query": "RETURN 1 AS n"}),
            DONE,
        ]
    )
    with router_arm(loaded, llm) as router:
        answer = router.answer("Which one?")
    assert [call.failed for call in answer.calls] == [False] * 3
    # Every tool of the three arms is there, and no two have the same name.
    names = [tool["name"] for tool in llm.requests[1].tools]
    both = [f"{engine}_{name}" for engine in WITH_TEMPLATES for name in TEMPLATES]
    assert sorted(names) == sorted(["run_sql", "search", "run_cypher", *both, "answer"])


def test_the_own_sql_of_the_router_cannot_use_a_template_or_write(loaded: Config) -> None:
    queries = ["SELECT * FROM templates.within_hops(936468, 3)", "DELETE FROM filings RETURNING *"]
    steps = [call_tool("run_sql", {"query": query}) for query in queries]
    choice = call_tool("choose_engines", {"engines": ["sql"]})
    with router_arm(loaded, FakeLLM([choice, *steps, DONE])) as router:
        calls = router.answer("Which one?").calls
    assert [call.failed for call in calls] == [True, True]
    assert "permission denied" in calls[0].result


def test_the_choice_is_made_with_a_prompt_that_names_every_engine() -> None:
    assert all(f"\n{name}: " in ROUTING_PROMPT for name in ARMS)


# --- the query templates of the sql and kg arms ---

TEMPLATES = ("find_company", "shortest_path", "within_hops")
WITH_TEMPLATES: dict[str, OpenArm] = {"sql": sql_arm, "kg": kg_arm}
LOCKHEED, CHENIERE = 936468, 3570
# A template, its wrong inputs, and what the error must name.
FAILING: list[tuple[str, dict[str, Any], str]] = [
    ("find_company", {}, "`name`"),
    ("find_company", {"name": " .,"}, "`name`"),
    ("shortest_path", {"from_cik": LOCKHEED}, "`to_cik`"),
    ("shortest_path", {"from_cik": LOCKHEED, "to_cik": "3570"}, "`to_cik`"),
    ("shortest_path", {"from_cik": LOCKHEED, "to_cik": 10**30}, "`to_cik`"),
    ("shortest_path", {"from_cik": LOCKHEED, "to_cik": LOCKHEED}, "two different companies"),
    ("within_hops", {"cik": LOCKHEED, "hops": 0}, "`hops`"),
    ("within_hops", {"cik": LOCKHEED, "hops": 11}, "`hops`"),
    ("within_hops", {"cik": LOCKHEED, "hops": True}, "`hops`"),
]


@pytest.fixture(scope="module")
def network(facts: Facts) -> Network:
    return Network(Records(facts))


def template(config: Config, arm: str, name: str, *arguments: dict[str, Any]) -> list[ToolCall]:
    """Any number of calls, three for each question."""
    calls: list[ToolCall] = []
    for three in batched(arguments, 3):
        llm = FakeLLM([*(call_tool(name, given) for given in three), DONE])
        with WITH_TEMPLATES[arm](config, llm) as opened:
            calls += opened.answer("Which one?").calls
    return calls


def rows(call: ToolCall) -> list[dict[str, Any]]:
    assert not call.failed, call.result
    columns, *found = [json.loads(x) for x in call.result.splitlines() if x.startswith("[")]
    return [dict(zip(columns, row, strict=True)) for row in found]


def development_paths() -> list[tuple[int, int]]:
    """The two ends of each development question about a path."""
    lines = (ROOT / "questions/dev.jsonl").read_text("utf-8").splitlines()
    found = [json.loads(line) for line in lines]
    return [(int(q["gold"][0]), int(q["gold"][-1])) for q in found if q["type"] == "multi-hop"]


def test_both_arms_offer_the_same_templates(loaded: Config) -> None:
    sql, kg = (
        [tool for tool in failed_calls(loaded, arm)[0][0].tools if tool["name"] in TEMPLATES]
        for arm in WITH_TEMPLATES
    )
    assert sql == kg and [tool["name"] for tool in sql] == list(TEMPLATES)


@pytest.mark.parametrize(
    ("name", "cik"),
    [
        ("Lockheed Martin", 936468),
        ("lockheed martin corporation", 936468),
        ("Skyworks Solutions, Inc.", 4127),
        ("Salesforce", 1108524),
        ("Williams-Sonoma", 719955),
        ("Huntington Bancshares", 49196),
        ("Cabot", 16040),
        ("Uber Technologies", 1543151),
    ],
)
def test_find_company_takes_everyday_names(loaded: Config, name: str, cik: int) -> None:
    [sql], [kg] = (template(loaded, arm, "find_company", {"name": name}) for arm in WITH_TEMPLATES)
    assert rows(sql)[0]["cik"] == cik
    assert sql.result == kg.result


def test_find_company_can_find_several_or_none(loaded: Config) -> None:
    for arm in WITH_TEMPLATES:
        several, none = template(
            loaded, arm, "find_company", {"name": "Cheniere"}, {"name": "No Such Firm"}
        )
        assert [row["cik"] for row in rows(several)] == [3570, 1383650]
        assert rows(none) == []


@pytest.mark.parametrize("arm", WITH_TEMPLATES)
def test_shortest_path_agrees_with_the_gold_code(
    loaded: Config, facts: Facts, network: Network, arm: str
) -> None:
    pairs = [(LOCKHEED, CHENIERE), (CHENIERE, LOCKHEED), *development_paths()]
    links = {
        f"insider_link:{x.accession_number}:{x.owner_cik}:{x.issuer_cik}": x
        for x in facts.insider_links
    }
    arguments = [{"from_cik": a, "to_cik": b} for a, b in pairs]
    for (start, end), call in zip(
        pairs, template(loaded, arm, "shortest_path", *arguments), strict=True
    ):
        path = rows(call)
        assert network.is_shortest_path([str(row["cik"]) for row in path], start, end)
        assert [row["step"] for row in path] == list(range(len(path)))
        assert [row["kind"] for row in path[:3]] == ["company", "insider", "company"]
        assert path[0]["evidence_id"] is None
        for before, row in zip(path, path[1:]):
            link = links[row["evidence_id"]]
            assert link.is_director and {link.owner_cik, link.issuer_cik} == {
                before["cik"],
                row["cik"],
            }


@pytest.mark.parametrize("arm", WITH_TEMPLATES)
def test_shortest_path_uses_directors_only_and_can_find_nothing(
    loaded: Config, facts: Facts, network: Network, arm: str
) -> None:
    companies = Records(facts).linked.values()
    shared = next(
        (a, b)
        for a, b in (sorted(boards)[:2] for boards in companies if len(boards) > 1)
        if network.board_hops(a, b) is None
    )
    calls = template(
        loaded,
        arm,
        "shortest_path",
        {"from_cik": shared[0], "to_cik": shared[1]},
        {"from_cik": LOCKHEED, "to_cik": 1},
    )
    assert [rows(call) for call in calls] == [[], []]


@pytest.mark.parametrize("arm", WITH_TEMPLATES)
def test_within_hops_agrees_with_the_gold_code(
    loaded: Config, network: Network, arm: str
) -> None:
    starts = [LOCKHEED, *(start for start, _ in development_paths())]
    wanted = [(start, hops) for start in starts for hops in (1, 2, 3)] + [(LOCKHEED, 10), (1, 3)]
    # Room for every row, so that the longest lists can be compared too.
    roomy = replace(loaded, llm=replace(loaded.llm, max_result_characters=1_000_000))
    calls = template(roomy, arm, "within_hops", *({"cik": s, "hops": h} for s, h in wanted))
    for (start, hops), call in zip(wanted, calls, strict=True):
        gold = [
            (depth, cik)
            for depth in range(1, hops + 1)
            for cik in (network.at_board_hops(start, depth) if start != 1 else [])
        ]
        assert [(row["board_hops"], row["cik"]) for row in rows(call)] == gold
    assert [len(rows(call)) for call in calls[:3]] == [3, 19, 72]  # SPEC section 3


def test_both_arms_give_the_same_text_for_the_same_companies(loaded: Config) -> None:
    sql, kg = (
        template(loaded, arm, "within_hops", {"cik": LOCKHEED, "hops": 3}, {"cik": LOCKHEED, "hops": 9})
        for arm in WITH_TEMPLATES
    )
    assert [call.result for call in sql] == [call.result for call in kg]
    assert [call.result_cut for call in sql] == [False, True]


@pytest.mark.parametrize("arm", WITH_TEMPLATES)
def test_a_template_with_a_wrong_input_is_a_failed_call(loaded: Config, arm: str) -> None:
    for name, arguments, message in FAILING:
        [call] = template(loaded, arm, name, arguments)
        assert call.failed and message in call.result


@pytest.mark.parametrize("arm", WITH_TEMPLATES)
def test_templates_count_toward_the_three_calls(loaded: Config, arm: str) -> None:
    find = call_tool("find_company", {"name": "Lockheed Martin"})
    own = call_tool("run_sql" if arm == "sql" else "run_cypher", {"query": "RETURN 1"})
    llm = FakeLLM([find, find, own, find])
    with WITH_TEMPLATES[arm](loaded, llm) as opened:
        answer = opened.answer("Which one?")
    assert [call.name for call in answer.calls][:2] == ["find_company"] * 2
    assert len(answer.calls) == 3
    [last] = llm.requests[3].messages[-1]["content"]
    assert "Calls left: 0" in last["content"]


def test_the_time_limit_stops_a_template(loaded: Config) -> None:
    """A lock makes the template wait, because on this data it is always fast."""
    short = replace(loaded, postgres=replace(loaded.postgres, arms_timeout_seconds=1))
    with connect_admin(loaded.postgres) as admin:
        admin.execute("LOCK TABLE insider_links IN ACCESS EXCLUSIVE MODE")
        [sql] = template(short, "sql", "within_hops", {"cik": LOCKHEED, "hops": 3})
        admin.rollback()
    assert sql.failed and "statement timeout" in sql.result and sql.ms < 5_000
    # No time at all is left for this one.
    none = replace(loaded, neo4j=replace(loaded.neo4j, arms_timeout_seconds=0))
    [kg] = template(none, "kg", "within_hops", {"cik": LOCKHEED, "hops": 3})
    assert kg.failed and "stopped at the limit" in kg.result


@pytest.mark.parametrize(
    ("query", "error"),
    [
        ("SELECT * FROM within_hops(936468, 3)", "does not exist"),
        ("SELECT * FROM templates.find_company(ARRAY['ecolab'])", "permission denied"),
        ("SELECT * FROM templates.shortest_path(936468, 3570)", "permission denied"),
        ("SELECT * FROM templates.within_hops(936468, 3)", "permission denied"),
        ("SELECT * FROM templates.companies_by_hops(936468, 3)", "permission denied"),
        (f"SET ROLE {NAME}_templates", "permission denied"),
    ],
)
def test_the_llms_own_sql_cannot_use_a_template(loaded: Config, query: str, error: str) -> None:
    """The LLM of the kg arm cannot use one inside its own query either."""
    steps = [
        call_tool("find_company", {"name": "Ecolab"}),
        call_tool("run_sql", {"query": query}),
        call_tool("find_company", {"name": "Ecolab"}),
    ]
    with sql_arm(loaded, FakeLLM([*steps, DONE])) as arm:
        before, own, after = arm.answer("Which one?").calls
    assert own.failed and error in own.result
    assert rows(before) == rows(after) != []


def test_the_user_of_the_templates_cannot_write_and_has_the_same_limit(loaded: Config) -> None:
    with connect_arms(loaded.postgres.for_templates) as templates:
        assert templates.execute("SHOW statement_timeout").fetchone() == ("30s",)
        templates.execute("SET TRANSACTION READ WRITE")
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            templates.execute("DELETE FROM filings")


def test_the_templates_command_shows_both_arms(
    loaded: Config, capsys: pytest.CaptureFixture[str]
) -> None:
    show(loaded, "Lockheed Martin", "Cheniere Energy", 1)
    shown = capsys.readouterr().out
    names = ["find_company", "find_company", "shortest_path", "within_hops"]
    assert [x.split()[1] for x in shown.splitlines() if x.startswith("===")] == names
    assert "OCCIDENTAL PETROLEUM" in shown and shown.count("Same result: yes") >= 3
    with pytest.raises(NoSuchCompany, match="No Such Firm"):
        show(loaded, "No Such Firm", "Cheniere Energy", 1)
    with pytest.raises(TemplateFailed, match="`name`"):
        show(loaded, "...", "Cheniere Energy", 1)


# --- the kg arm ---


def cypher(config: Config, *queries: str) -> list[ToolCall]:
    steps = [call_tool("run_cypher", {"query": query}) for query in queries]
    with kg_arm(config, FakeLLM([*steps, DONE])) as arm:
        return arm.answer("Which one?").calls


def test_a_failed_cypher_query_gives_the_database_error(loaded: Config) -> None:
    calls = cypher(loaded, "MATCH (c:Company RETURN c", "RETURN 40 + 2 AS n")
    assert [c.failed for c in calls] == [True, False]
    assert "Invalid input" in calls[0].result
    assert calls[1].result == '["n"]\n[42]\n(Rows: 1)'


def test_nodes_links_and_paths_are_readable(loaded: Config) -> None:
    [call] = cypher(
        loaded,
        """MATCH p = (i:Insider {owner_cik: 938885})-[l:INSIDER_OF]->(c:Company {cik: 63908})
           RETURN p, [c] AS companies LIMIT 1""",
    )
    [[insider, link, company], companies] = json.loads(call.result.splitlines()[1])
    assert (insider["node"], insider["owner_cik"]) == ("Insider", 938885)
    assert (link["link"], link["is_director"]) == ("INSIDER_OF", True)
    assert link["filing_date"].startswith("2022-") and link["accession_number"]
    assert companies == [company] and company["cik"] == 63908


def test_a_long_cypher_result_is_cut_and_measured(loaded: Config) -> None:
    long, huge, after = cypher(
        loaded,
        "MATCH (c:Company) RETURN c.cik, c.name",
        "MATCH (a:Insider), (b:Insider) RETURN a.name, b.name",
        "RETURN 7 AS n",
    )
    limit = loaded.llm.max_result_characters
    for call in (long, huge):
        assert not call.failed and call.result_cut and "more rows" in call.result
        assert limit * 0.9 < len(call.result) < limit + 500
    assert limit < long.original_length < 1_000_000 and not long.original_length_at_least
    assert huge.original_length > limit and huge.original_length_at_least
    assert "7" in after.result


def test_the_server_time_limit_is_a_failed_call(loaded: Config) -> None:
    # The arm waits longer than the server here, so the server must stop it.
    patient = replace(loaded, neo4j=replace(loaded.neo4j, arms_timeout_seconds=30))
    calls = cypher(patient, SLOW, "RETURN 7 AS n")
    assert calls[0].failed and calls[0].ms < 15_000
    assert "7" in calls[1].result


RUNAWAY = """MATCH (a:Company), (b:Company)
    WHERE a.name STARTS WITH 'LOCKHEED' AND toLower(b.name) CONTAINS 'cheniere'
    MATCH p = SHORTEST 1 (a)(()-[r:INSIDER_OF WHERE r.is_director]-())+(b)
    RETURN length(p)"""
SLOW = "UNWIND range(1, 1000000000) AS a UNWIND range(1, 1000) AS b RETURN count(*)"


def with_limits(config: Config, seconds: int, idle_wait: int = 120) -> Config:
    neo4j = replace(config.neo4j, arms_timeout_seconds=seconds, idle_wait_seconds=idle_wait)
    return replace(config, neo4j=neo4j)


def test_no_query_starts_until_a_search_that_ignores_the_limit_has_ended(loaded: Config) -> None:
    still_running: list[Any] = []

    def next_query(request: Request) -> list[dict[str, Any]]:
        with admin_session(loaded.neo4j) as session:
            found = session.run("SHOW TRANSACTIONS YIELD currentQuery RETURN currentQuery")
            still_running.extend(text for [text] in found.values() if "SHORTEST" in text)
        return call_tool("run_cypher", {"query": "RETURN 7 AS n"})(request)

    cypher(loaded, f"EXPLAIN {RUNAWAY}")
    # The search first has to reach the part that cannot be stopped. That takes about 2 seconds,
    # and longer on a busy computer. Cut off before that, it ends at once and shows nothing
    # about waiting, so try again with a later cut-off.
    for limit in (3, 6, 12, 20):
        llm = FakeLLM([call_tool("run_cypher", {"query": RUNAWAY}), next_query, DONE])
        with kg_arm(with_limits(loaded, limit, idle_wait=600), llm) as arm:
            answer = arm.answer("Which one?")
        first, second = answer.calls
        assert first.failed
        assert still_running == []  # also after a search that ended at once
        assert not second.failed and second.waiting_ms == 0
        if first.waiting_ms > 10_000:
            break
    # The search went on for a long time after the cut-off, and the arm waited for it.
    assert first.waiting_ms > 10_000
    # That wait counts in no time measure: with it, each of these would be over its limit.
    most = limit * 1000 + 9_000
    assert first.ms < most and answer.db_ms < most and answer.total_ms < most


def test_a_run_stops_if_neo4j_stays_busy_and_keeps_the_saved_answers(
    loaded: Config, tmp_path: Path
) -> None:
    path = tmp_path / "attempts.jsonl"
    questions = [Question("q1", "One?", ["1"]), Question("q2", "Two?", ["1"])]
    with admin_session(loaded.neo4j) as session:

        def cut_off_while_busy(request: Request) -> list[dict[str, Any]]:
            session.begin_transaction().run("RETURN 'somebody else'").consume()
            return call_tool("run_cypher", {"query": SLOW})(request)

        llm = FakeLLM([DONE, cut_off_while_busy])
        with kg_arm(with_limits(loaded, 1, idle_wait=1), llm) as arm:
            with pytest.raises(EngineNotIdle, match="busy after 1 seconds"):
                run_attempts(questions, [arm], 1, Attempts(path))
    assert [a.question_id for a in Attempts(path).all()] == ["q1"]


@pytest.mark.parametrize(
    ("query", "name"),
    [
        ("MATCH (x:Insidr) RETURN x", "Insidr"),
        ("MATCH (:Insider)-[:SITS_ON]->(c) RETURN c", "SITS_ON"),
        ("MATCH (c:Company) RETURN c.nam LIMIT 1", "nam"),
        ("MATCH (a:Insider), (b:Insider) RETURN a.name, b.nam", "nam"),  # a cut result
    ],
)
def test_a_misspelled_name_gives_a_warning_with_the_result(
    loaded: Config, query: str, name: str
) -> None:
    llm = FakeLLM([call_tool("run_cypher", {"query": query}), DONE])
    with kg_arm(loaded, llm) as arm:
        [call] = arm.answer("Which one?").calls
    assert not call.failed
    [sent] = llm.requests[1].messages[-1]["content"]
    assert f"`{name}` does not exist" in sent["content"] and "Calls left: 2" in sent["content"]


def test_a_misspelled_name_in_a_query_that_is_cut_off_gives_its_warning(loaded: Config) -> None:
    [call] = cypher(with_limits(loaded, 1), f"MATCH (x:Insider) WITH max(x.nam) AS y {SLOW}")
    assert call.failed and "`nam` does not exist" in call.result


def test_a_right_query_gets_no_warning(loaded: Config) -> None:
    [call] = cypher(loaded, "MATCH (c:Company) RETURN c.fiscal_year_end LIMIT 1")
    assert "does not exist" not in call.result


def test_rows_that_came_before_the_time_limit_still_count(loaded: Config) -> None:
    short = replace(loaded, neo4j=replace(loaded.neo4j, arms_timeout_seconds=1))
    few = replace(short, llm=replace(short.llm, max_result_characters=100))
    endless = "UNWIND range(1, 1000000000) AS a RETURN a"
    never_measured = replace(few, llm=replace(few.llm, max_measured_characters=10**12))
    [call] = cypher(never_measured, endless)
    assert not call.failed and call.result_cut and call.original_length_at_least


@pytest.mark.parametrize(
    "query",
    [
        "CREATE (:Insider {owner_cik: -1})",
        "MATCH (f:Filing) DETACH DELETE f",
        "CREATE USER extra SET PASSWORD 'extra-extra'",
    ],
)
def test_the_kg_arm_cannot_write(loaded: Config, query: str) -> None:
    calls = cypher(loaded, query, "MATCH (f:Filing) RETURN count(f)")
    assert calls[0].failed
    assert "[5732]" in calls[1].result


def test_text_that_cannot_be_encoded_is_only_a_failed_call(loaded: Config) -> None:
    calls = cypher(loaded, "RETURN \ud800", "RETURN 7 AS n")
    assert [c.failed for c in calls] == [True, False]


# --- the extra test: sql and kg without the templates ---


def test_without_templates_only_the_three_tools_are_gone(loaded: Config) -> None:
    llm = FakeLLM([DONE] * 2)
    with arms_without_templates(loaded, llm) as arms:
        for arm in arms:
            arm.answer("Which one?")
    assert [arm.name for arm in arms] == ["sql-no-templates", "kg-no-templates"]
    for name, request in zip(WITH_TEMPLATES, llm.requests, strict=True):
        normal = failed_calls(loaded, name)[0][0]
        kept = [tool for tool in normal.tools if tool["name"] not in TEMPLATES]
        assert len(normal.tools) == len(kept) + 3
        # Same prompt, schema, question, model, effort and limits.
        assert request == replace(normal, tools=kept)


def test_without_templates_own_queries_work_and_template_calls_fail(
    loaded: Config, tmp_path: Path
) -> None:
    question = Question("example", "Which one?", ["1"], "lookup")
    path = tmp_path / "attempts.jsonl"
    own = {"sql": ("run_sql", "SELECT 1 AS n"), "kg": ("run_cypher", "RETURN 1 AS n")}
    steps = [
        step
        for tool, query in own.values()
        for step in (
            call_tool("find_company", {"name": "Ecolab"}),
            call_tool(tool, {"query": query}),
            DONE,
        )
    ]
    with arms_without_templates(loaded, FakeLLM(steps)) as arms:
        run_attempts([question], arms, 1, Attempts(path))
    saved = Attempts(path).all()
    assert [attempt.arm for attempt in saved] == ["sql-no-templates", "kg-no-templates"]
    for attempt in saved:
        assert [call.failed for call in attempt.answer.calls] == [True, False]
        assert "no tool named find_company" in attempt.answer.calls[0].result
        assert attempt.correct

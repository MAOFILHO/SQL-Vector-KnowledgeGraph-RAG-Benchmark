"""Scoring saved answers with code: the verdict on each answer, and the score of each arm."""

import pytest

from src.arms.arm import Answer, Tokens
from src.gold.network import Network
from src.gold.records import Records
from src.load.normalise import Facts
from src.score.correct import Companies, Outcome, Scorer, count_companies

# The worked example of SPEC section 5: Lockheed Martin -> Vicki Hollub -> Occidental Petroleum
# -> Vicky Bailey -> Cheniere Energy.
LOCKHEED, CHENIERE = "936468", "3570"


def answer(*given: str, abstained: bool = False, cut_off: bool = False) -> Answer:
    return Answer(list(given), [], abstained, Tokens(1, 1), 1, 1, "fake", cut_off, [])


@pytest.fixture(scope="module")
def network(facts: Facts) -> Network:
    return Network(Records(facts))


@pytest.fixture(scope="module")
def scorer(network: Network) -> Scorer:
    return Scorer(network)


@pytest.mark.parametrize("type_", ["lookup", "totals", "text + links"])
def test_ids_numbers_and_sets_need_an_exact_match(scorer: Scorer, type_: str) -> None:
    gold = ["12", "34"]
    assert scorer.outcome(type_, gold, answer("34", "0000000012")) == Outcome.CORRECT
    for wrong in (answer("12"), answer("12", "34", "56"), answer("about 12", "34")):
        assert scorer.outcome(type_, gold, wrong) == Outcome.WRONG


def test_any_shortest_path_passes_if_every_link_is_in_the_data(
    scorer: Scorer, network: Network, facts: Facts
) -> None:
    ids = {i.name: str(i.owner_cik) for i in facts.insiders if i.name}
    [hollub] = [cik for name, cik in ids.items() if name.lower().startswith("hollub vicki")]
    [bailey] = [cik for name, cik in ids.items() if name.lower().startswith("bailey vicky")]
    path = [LOCKHEED, hollub, "797468", bailey, CHENIERE]
    # The gold path goes another way. Only its two ends and the data count.
    gold = [LOCKHEED, "1", "2", "3", CHENIERE]
    assert scorer.outcome("multi-hop", gold, answer(*path)) == Outcome.CORRECT
    for wrong in (path[::-1], path[:3], [*path[:3], hollub, CHENIERE], gold, ["Lockheed Martin"]):
        assert scorer.outcome("multi-hop", gold, answer(*wrong)) == Outcome.WRONG


@pytest.mark.parametrize("type_", ["lookup", "totals", "multi-hop", "text + links"])
def test_an_answer_that_is_not_right_has_one_of_four_other_outcomes(
    scorer: Scorer, type_: str
) -> None:
    gold = [LOCKHEED, "1", CHENIERE]
    assert scorer.outcome(type_, gold, answer("5")) == Outcome.WRONG
    assert scorer.outcome(type_, gold, answer(abstained=True)) == Outcome.ABSTAINED
    assert scorer.outcome(type_, gold, answer(cut_off=True)) == Outcome.CUT_OFF
    assert scorer.outcome(type_, gold, answer()) == Outcome.NO_ANSWER
    assert scorer.outcome(type_, gold, answer(" ")) == Outcome.NO_ANSWER


def test_names_beside_the_right_ids_are_a_format_error_but_still_wrong(
    scorer: Scorer, facts: Facts
) -> None:
    names = {c.cik: c.name or "" for c in facts.companies}
    lockheed, cheniere = names[int(LOCKHEED)], names[int(CHENIERE)]
    gold = [LOCKHEED, CHENIERE]
    for given in (
        [f"{LOCKHEED} {lockheed}", f"{cheniere} (CIK {CHENIERE})"],
        [LOCKHEED, lockheed, CHENIERE, cheniere],
        [lockheed, cheniere],
        [f"CIK {LOCKHEED}", CHENIERE],
    ):
        assert scorer.outcome("lookup", gold, answer(*given)) == Outcome.WRONG
        assert scorer.is_format_error("lookup", gold, answer(*given))
    for given in (
        [f"{LOCKHEED} {lockheed}"],  # one is missing
        [LOCKHEED, CHENIERE, "320193 Apple"],  # one too many
        [LOCKHEED, CHENIERE, "Another company"],  # points to no record
        [LOCKHEED, "5"],
    ):
        assert not scorer.is_format_error("lookup", gold, answer(*given))
    assert not scorer.is_format_error("lookup", gold, answer(*gold))  # it is right
    assert not scorer.is_format_error("lookup", gold, answer(abstained=True))


def test_format_errors_in_paths_and_numbers(scorer: Scorer) -> None:
    # The first multi-hop development question.
    path = ["1108524", "1225922", "719955"]
    named = ["1108524", "SALESFORCE.COM, INC.", "1225922 ALBER LAURA", "719955"]
    assert scorer.is_format_error("multi-hop", path, answer(*named))
    assert not scorer.is_format_error("multi-hop", path, answer(*named[::-1]))
    assert scorer.is_format_error("totals", ["1231"], answer("1,231 companies"))
    assert not scorer.is_format_error("totals", ["1231"], answer("1,230 companies"))
    assert not scorer.is_format_error("no-answer", [], answer("7"))


def test_only_abstaining_is_right_when_the_data_has_no_answer(scorer: Scorer) -> None:
    assert scorer.outcome("no-answer", [], answer(abstained=True)) == Outcome.CORRECT
    assert scorer.outcome("no-answer", [], answer("7")) == Outcome.WRONG
    assert scorer.outcome("no-answer", [], answer()) == Outcome.NO_ANSWER
    assert scorer.outcome("no-answer", [], answer(cut_off=True)) == Outcome.CUT_OFF


def test_code_never_scores_a_meaning_answer(scorer: Scorer) -> None:
    for given in (answer("Because of quotas."), answer(abstained=True), answer(cut_off=True)):
        assert scorer.outcome("meaning", [], given) == Outcome.NOT_SCORED


def test_a_question_without_its_right_answer_is_an_error(scorer: Scorer) -> None:
    """Otherwise abstaining would count as right."""
    with pytest.raises(ValueError, match="lookup"):
        scorer.outcome("lookup", [], answer(abstained=True))
    with pytest.raises(ValueError, match="riddle"):
        scorer.outcome("riddle", ["1"], answer("1"))


def test_companies_right_missed_and_wrongly_added_are_counted() -> None:
    gold = ["1", "2", "3"]
    assert count_companies(gold, answer("0002", "3", "3", "9")) == Companies(2, 1, 1)
    assert count_companies(gold, answer("1", "2", "3")) == Companies(3, 0, 0)
    assert count_companies(gold, answer(abstained=True)) == Companies(0, 3, 0)

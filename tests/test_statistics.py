"""The statistics of SPEC section 6, against numbers worked out by hand or given in the SPEC."""

import pytest

from src.score.statistics import holm, interval, mcnemar


def test_the_exact_mcnemar_test_gives_the_values_of_the_spec() -> None:
    assert mcnemar(8, 0) == mcnemar(0, 8) == 2 / 2**8  # 0.0078
    assert mcnemar(6, 0) == 2 / 2**6  # 0.03125
    assert mcnemar(7, 1) == 2 * (1 + 8) / 2**8
    assert mcnemar(0, 0) == mcnemar(3, 3) == 1


def test_an_8_0_split_can_pass_alone_and_a_6_0_split_cannot() -> None:
    nothing = [1.0] * 5
    assert holm([mcnemar(8, 0), *nothing]) == [True, *[False] * 5]
    assert holm([mcnemar(6, 0), *nothing]) == [False] * 6
    assert holm([mcnemar(7, 0), *nothing]) == [False] * 6


def test_a_6_0_split_passes_only_after_the_five_others() -> None:
    assert holm([mcnemar(6, 0), *[mcnemar(12, 0)] * 5]) == [True] * 6
    assert holm([mcnemar(6, 0), *[mcnemar(12, 0)] * 4, 1.0]) == [False, *[True] * 4, False]


def test_holm_stops_at_the_first_test_that_fails() -> None:
    # 0.011 is above 0.05 / 5, so 0.012 fails too, although it is below 0.05 / 4.
    assert holm([0.012, 0.001, 0.011, 1, 1, 1]) == [False, True, False, False, False, False]


def test_the_interval_is_the_same_each_time_and_holds_the_score() -> None:
    low, high = interval([(14, 20)])
    assert (low, high) == interval([(14, 20)])
    assert low == pytest.approx(0.5, abs=0.051) and high == pytest.approx(0.9, abs=0.051)
    assert interval([(20, 20)]) == (1, 1) and interval([(0, 20)]) == (0, 0)


def test_the_interval_of_an_average_gives_every_type_the_same_weight() -> None:
    low, high = interval([(20, 20), (0, 40)])
    assert (low, high) == (0.5, 0.5)
    alone, together = interval([(10, 20)]), interval([(10, 20)] * 6)
    assert together[1] - together[0] < alone[1] - alone[0]

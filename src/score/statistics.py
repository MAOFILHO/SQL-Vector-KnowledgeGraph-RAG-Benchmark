"""The statistics fixed in SPEC section 6 before the test run."""

from collections.abc import Sequence
from math import comb

import numpy as np

SIGNIFICANCE = 0.05  # for the six main comparisons together
SEED = 17
RESAMPLES = 10_000


def mcnemar(only_first: int, only_second: int) -> float:
    """The exact two-sided p-value, from the questions that only one of the two arms solved."""
    split = only_first + only_second
    smaller = sum(comb(split, k) for k in range(min(only_first, only_second) + 1))
    return min(1.0, 2 * smaller / 2**split)


def holm(p_values: Sequence[float]) -> list[bool]:
    """Which tests pass. The smallest p-value has the strictest limit, and the first failure
    stops all larger ones."""
    passed = [False] * len(p_values)
    order = sorted(range(len(p_values)), key=lambda number: p_values[number])
    for place, number in enumerate(order):
        if p_values[number] > SIGNIFICANCE / (len(p_values) - place):
            break
        passed[number] = True
    return passed


def interval(solved: Sequence[tuple[int, int]]) -> tuple[float, float]:
    """A 95% bootstrap interval for a score: (solved, asked) for each question type in it.

    Questions are drawn again within each type, and every type has the same weight. Drawing n
    questions with replacement, of which k are solved, gives a binomial count of solved ones, so
    the count is drawn directly. The seed is fixed, so the same answers give the same interval.
    """
    chance = np.random.default_rng(SEED)
    shares = [chance.binomial(asked, right / asked, RESAMPLES) / asked for right, asked in solved]
    low, high = np.percentile(np.mean(shares, axis=0), [2.5, 97.5])
    return float(low), float(high)

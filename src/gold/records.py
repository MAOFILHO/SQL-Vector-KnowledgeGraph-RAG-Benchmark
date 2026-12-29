"""Look up and count the facts with plain Python, for the gold answers.

No database and no arm may be used here (SPEC section 10). The facts come from the source files,
with the corrected roles of src/load/normalise.py.
"""

import re
from collections import defaultdict
from collections.abc import Collection, Iterable, Mapping

from src.load.normalise import Facts, InsiderLink

# Words that do not tell two names apart.
GENERIC = {"the", "inc", "incorporated", "corp", "corporation", "co", "company", "companies"}
GENERIC |= {"ltd", "limited", "llc", "lp", "plc", "nv", "sa", "ag", "holdings", "holding", "group"}

Ids = Mapping[int, Collection[int]]


class Records:
    def __init__(self, facts: Facts) -> None:
        self.companies = {c.cik: c for c in facts.companies}
        self.insiders = {i.owner_cik: i.name for i in facts.insiders}
        self.filings = facts.filings
        self.subsidiaries = facts.subsidiaries
        self.links_of: dict[int, list[InsiderLink]] = defaultdict(list)
        # Sets, because amended forms repeat facts.
        self.directors: dict[int, set[int]] = defaultdict(set)  # of each company
        self.officers: dict[int, set[int]] = defaultdict(set)  # of each company
        self.boards: dict[int, set[int]] = defaultdict(set)  # of each director
        self.linked: dict[int, set[int]] = defaultdict(set)  # companies of each insider, any role
        for x in facts.insider_links:
            self.links_of[x.issuer_cik].append(x)
            self.linked[x.owner_cik].add(x.issuer_cik)
            if x.is_director:
                self.directors[x.issuer_cik].add(x.owner_cik)
                self.boards[x.owner_cik].add(x.issuer_cik)
            if x.is_officer:
                self.officers[x.issuer_cik].add(x.owner_cik)

    def in_industry(self, industry: str) -> set[int]:
        return {cik for cik, c in self.companies.items() if c.sic_description == industry}

    @staticmethod
    def with_most(members: Ids, among: Iterable[int]) -> int | None:
        """The company with the most members, or None if two or more share the first place."""
        sizes = {cik: len(members.get(cik, ())) for cik in among}
        most = max(sizes.values(), default=0)
        first = [cik for cik, size in sizes.items() if size == most]
        return first[0] if most and len(first) == 1 else None


def words(name: str) -> tuple[str, ...]:
    return tuple(re.findall(r"\w+", name.lower().replace("'", "").replace(".", "")))


def telling_words(name: str) -> tuple[str, ...]:
    return tuple(word for word in words(name) if word not in GENERIC)


def clear_names(names: Mapping[int, str | None]) -> dict[int, str]:
    """The names that point to one ID only, even for a reader who ignores "Inc." and the like.

    "Ares" is not clear if there is also an "Ares Capital Corp". Names with a slash are left
    out: SEC adds "/DE/" and the like to tell companies apart.
    """
    telling = {key: telling_words(name) for key, name in names.items() if name}
    starts: dict[tuple[str, ...], int] = defaultdict(int)
    for found in telling.values():
        for length in range(1, len(found) + 1):
            starts[found[:length]] += 1
    return {
        key: name
        for key, name in names.items()
        if name and "/" not in name and starts[telling[key]] == 1
    }

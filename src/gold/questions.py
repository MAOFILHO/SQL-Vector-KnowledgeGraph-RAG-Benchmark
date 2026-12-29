"""Write the lookup, totals and multi-hop questions with their gold answers.

Every question has one correct set of IDs, one number, or a rule that code can check. The
choice is random but fixed by a seed. No company or person is used in two questions, neither in
the text nor in the answer, so that a few well-connected ones do not dominate.
"""

import random
import re
from calendar import month_name
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, field

from src.gold.names import FirmNames, IndustryNames, InsiderNames
from src.gold.network import Network
from src.gold.records import Records, clear_names, telling_words, words

SEED = 2022
TYPES = ("lookup", "totals", "multi-hop")

# In the worked examples of the spec or the example of `make ask`: Lockheed Martin,
# Cheniere Energy, nCino, Exelon, and the insider John W. Rogers Jr.
NEVER_USE = {936468, 3570, 1902733, 1109357, 938885}
WORKED_INDUSTRY = "PHARMACEUTICAL PREPARATIONS"

SAME_SET = "exactly these IDs, in any order"
SAME_NUMBER = "exactly this number"
ANY_SHORTEST_PATH = "any path with this number of board hops, if every link exists in the data"


@dataclass(frozen=True)
class GoldQuestion:
    question_id: str
    type: str
    text: str
    gold: list[str]  # for a path, one of the correct ones
    rule: str
    gold_in_words: str
    board_hops: int | None = None


@dataclass(frozen=True)
class Draft:
    text: str | None  # None: the everyday name could mean two records, so do not ask this
    gold: list[int]
    rule: str
    gold_in_words: str
    uses: frozenset[int | str]  # companies, insiders, and the industry or date asked about
    board_hops: int | None = None


@dataclass(frozen=True)
class Kind:
    """One way to ask. `drafts` offers more than are needed, in random order."""

    type: str
    test: int
    development: int
    drafts: Callable[["Source"], Iterator[Draft]]


@dataclass
class Source:
    records: Records
    network: Network
    choose: random.Random
    companies: dict[int, str] = field(init=False)  # with a clear name
    insiders: dict[int, str] = field(init=False)  # with a clear name
    everyday_company: Callable[[int], str | None] = field(init=False)
    everyday_insider: Callable[[int], str | None] = field(init=False)
    everyday_industry: Callable[[str], str | None] = field(init=False)

    def __post_init__(self) -> None:
        company_names = {k: c.name for k, c in self.records.companies.items()}
        self.companies = clear_names(company_names)
        self.everyday_company = FirmNames(company_names).of
        self.everyday_insider = InsiderNames(self.records.insiders).of
        self.everyday_industry = IndustryNames(
            {c.sic_description for c in self.records.companies.values() if c.sic_description}
        ).of
        same_start = Counter(words(name)[:2] for name in self.records.insiders.values() if name)
        self.insiders = {
            cik: name
            for cik, name in self.records.insiders.items()
            if name and len(words(name)) > 1 and same_start[words(name)[:2]] == 1
        }

    def shuffled[T: (int, str)](self, items: Iterable[T]) -> list[T]:
        """Sorted first, so that the same seed always gives the same order."""
        found = sorted(items)
        self.choose.shuffle(found)
        return found

    def company(self, cik: int) -> str:
        return f"{self.records.companies[cik].name} ({cik})"

    def insider(self, cik: int) -> str:
        return f"{self.records.insiders[cik]} ({cik})"

    def named(self, *ciks: Iterable[int]) -> bool:
        """Some IDs have no name in any file. They could not be shown to a reviewer."""
        known = self.records
        return all(
            (known.companies[c].name if c in known.companies else known.insiders[c])
            for some in ciks
            for c in some
        )


def _text(template: str, *names: str | None) -> str | None:
    """Fill each {} with an everyday name. None if one of the names is not clear."""
    known = [name for name in names if name]
    return template.format(*known) if len(known) == len(names) else None


# --- Lookup ---


def boards_of_a_director(s: Source) -> Iterator[Draft]:
    for cik in s.shuffled(s.insiders):
        boards = sorted(s.records.boards.get(cik, ()))
        if 2 <= len(boards) <= 5 and s.named(boards):
            yield Draft(
                _text(
                    "In this dataset, which companies list {} as a director?",
                    s.everyday_insider(cik),
                ),
                boards,
                SAME_SET,
                "; ".join(map(s.company, boards)),
                frozenset([cik, *boards]),
            )


def companies_of_a_shared_name(s: Source) -> Iterator[Draft]:
    """Two insiders have this name. The answer needs the companies of both.

    The only questions with the exact stored name, because the name itself is the point.
    """
    by_name: dict[str, list[int]] = defaultdict(list)
    starts: Counter[tuple[str, ...]] = Counter()
    for cik, name in sorted(s.records.insiders.items()):
        if name:
            by_name[name.lower()].append(cik)
            starts[words(name)[:2]] += 1
    for lower in s.shuffled(by_name):
        ciks = by_name[lower]
        # Leave out names that also look like the name of a third insider.
        if len(ciks) < 2 or starts[words(lower)[:2]] > len(ciks):
            continue
        companies = sorted(set().union(*(s.records.linked[cik] for cik in ciks)))
        if len(companies) == sum(len(s.records.linked[cik]) for cik in ciks) <= 6:
            yield Draft(
                f'In this dataset, which companies have an insider named "{s.records.insiders[ciks[0]]}"? '
                "If several insiders have this name, give the companies of all of them.",
                companies,
                SAME_SET,
                "; ".join(
                    f"{s.insider(cik)}: {', '.join(map(s.company, sorted(s.records.linked[cik])))}"
                    for cik in ciks
                ),
                frozenset([*ciks, *companies]),
            )


def directors_of_a_company(s: Source) -> Iterator[Draft]:
    for cik in s.shuffled(s.companies):
        directors = sorted(s.records.directors.get(cik, ()))
        if 3 <= len(directors) <= 7 and s.named(directors):
            yield Draft(
                _text(
                    "In this dataset, which people or firms are listed as a director of {}?",
                    s.everyday_company(cik),
                ),
                directors,
                SAME_SET,
                "; ".join(map(s.insider, directors)),
                frozenset([cik, *directors]),
            )


# The title to ask for, and any title that could mean the same job.
JOBS = {
    "Chief Financial Officer": re.compile(r"financ|cfo", re.I),
    "Chief Operating Officer": re.compile(r"operati|coo\b", re.I),
    "General Counsel": re.compile(r"counsel|legal|clo\b", re.I),
}


def holder_of_a_job(s: Source) -> Iterator[Draft]:
    jobs = list(JOBS)
    for turn, cik in enumerate(s.shuffled(s.companies)):
        job = jobs[turn % len(jobs)]
        links = [
            x for x in s.records.links_of.get(cik, ()) if JOBS[job].search(x.officer_title or "")
        ]
        holders = sorted({x.owner_cik for x in links})
        if len(holders) == 1 and {x.officer_title for x in links} == {job} and s.named(holders):
            yield Draft(
                _text(
                    f'In this dataset, who has the officer title "{job}" at {{}}?',
                    s.everyday_company(cik),
                ),
                holders,
                SAME_SET,
                s.insider(holders[0]),
                frozenset([cik, *holders]),
            )


# The subsidiary lists also hold page headers and the like. These endings are real firms.
FIRM = re.compile(r"[A-Z][\w&' .,-]+ (LLC|Inc|Ltd|Limited|Corp|Corporation|GmbH|B\.V)\.?")


def parent_of_a_subsidiary(s: Source) -> Iterator[Draft]:
    names = {x.subsidiary_id: x.subsidiary_name for x in s.records.subsidiaries}
    parents = {x.subsidiary_id: x.parent_cik for x in s.records.subsidiaries}
    clear = clear_names(names)
    everyday = FirmNames(names).of
    by_parent: dict[int, list[int]] = defaultdict(list)
    for number, name in sorted(clear.items()):
        parent = s.records.companies[parents[number]].name or ""
        # Leave out names that give the parent away.
        if (
            FIRM.fullmatch(name)
            and len(telling_words(name)) > 1
            and not {*telling_words(name)} & {*telling_words(parent)}
        ):
            by_parent[parents[number]].append(number)
    for cik in s.shuffled(by_parent):
        if s.named([cik]):
            subsidiary = everyday(s.choose.choice(by_parent[cik]))
            yield Draft(
                _text(
                    "In this dataset, which company lists {} as one of its subsidiaries?",
                    subsidiary,
                ),
                [cik],
                SAME_SET,
                s.company(cik),
                frozenset([cik]),
            )


# --- Totals ---


def _industries(s: Source) -> list[str]:
    """In random order. Leaves out names that are the start of another industry's name."""
    names = {c.sic_description for c in s.records.companies.values() if c.sic_description}
    return [
        name
        for name in s.shuffled(names - {WORKED_INDUSTRY})
        if not any(other != name and other.startswith(name) for other in names)
    ]


def companies_in_an_industry(s: Source) -> Iterator[Draft]:
    for industry in _industries(s):
        count = len(s.records.in_industry(industry))
        if count >= 8:
            yield _number(
                _text(
                    'In this dataset, how many companies are in the industry "{}"?',
                    s.everyday_industry(industry),
                ),
                count,
                "companies",
                industry,
            )


ROLES = ("director", "officer")


def _members(s: Source, role: str) -> dict[int, set[int]]:
    return s.records.directors if role == "director" else s.records.officers


def people_at_a_company(s: Source) -> Iterator[Draft]:
    for turn, cik in enumerate(s.shuffled(s.companies)):
        role = ROLES[turn % 2]
        count = len(_members(s, role).get(cik, ()))
        if count >= 8:
            yield _number(
                _text(
                    "In this dataset, how many different people or firms are listed as "
                    f"{_a(role)} of {{}}?",
                    s.everyday_company(cik),
                ),
                count,
                f"{role}s",
                cik,
            )


def largest_in_an_industry(s: Source) -> Iterator[Draft]:
    for turn, industry in enumerate(_industries(s)):
        role = ROLES[turn % 2]
        among = s.records.in_industry(industry)
        members = _members(s, role)
        winner = s.records.with_most(members, among)
        # Enough companies to compare, or it would be a lookup.
        if winner is None or sum(bool(members.get(cik)) for cik in among) < 5:
            continue
        if s.named([winner]):
            yield Draft(
                _text(
                    'In this dataset, which company in the industry "{}" has the most '
                    f"different people or firms listed as {_a(role)}?",
                    s.everyday_industry(industry),
                ),
                [winner],
                SAME_SET,
                f"{s.company(winner)}, with {len(members[winner])} {role}s",
                frozenset([winner, industry]),
            )


def companies_that_filed_on_a_day(s: Source) -> Iterator[Draft]:
    companies: dict[str, set[int]] = defaultdict(set)
    unclear = set()
    for f in s.records.filings:
        day = f"{f.filing_date:%B} {f.filing_date.day}, {f.filing_date.year}"
        if f.form_type == "8-K":
            companies[day].add(f.company_cik)
        elif f.form_type.startswith("8-K") and not f.form_type.endswith("/A"):
            unclear.add(day)  # 8-K12B is a variant that a reader may or may not count
    for day in s.shuffled(companies.keys() - unclear):
        yield _number(
            f"In this dataset, how many different companies filed a Form 8-K on {day}? "
            "Do not count amended forms (8-K/A).",
            len(companies[day]),
            "companies",
            day,
        )


def companies_with_a_year_end(s: Source) -> Iterator[Draft]:
    ends = Counter(c.fiscal_year_end for c in s.records.companies.values() if c.fiscal_year_end)
    for end in s.shuffled(ends):
        if ends[end] >= 20:
            day = f"{month_name[int(end[:2])]} {int(end[2:])}"
            yield _number(
                f"In this dataset, how many companies have a fiscal year that ends on {day}?",
                ends[end],
                "companies",
                f"year end {day}",
            )


def _a(role: str) -> str:
    return f"an {role}" if role == "officer" else f"a {role}"


def _number(text: str | None, count: int, unit: str, about: int | str) -> Draft:
    return Draft(text, [count], SAME_NUMBER, f"{count} {unit}", frozenset([about]))


# --- Multi-hop ---


def paths(hops: int) -> Callable[[Source], Iterator[Draft]]:
    def drafts(s: Source) -> Iterator[Draft]:
        for start in s.shuffled(set(s.network.companies()) & s.companies.keys()):
            ends = [
                end
                for end in s.network.at_board_hops(start, hops)
                if end in s.companies
                # Two funds of one family would be an easy guess.
                and not {*telling_words(s.companies[start])} & {*telling_words(s.companies[end])}
            ]
            if not ends:
                continue
            end = s.choose.choice(ends)
            path = s.network.a_shortest_path(start, end, s.choose)
            if s.named(path[::2]) and all(s.records.insiders[cik] for cik in path[1::2]):
                yield Draft(
                    _text(
                        "In this dataset, what is a shortest chain from {} to {}? Each step goes "
                        "from a company to one of its directors, and from that director to "
                        "another company with the same director. List every company and director "
                        "on the chain, in order, with both ends.",
                        s.everyday_company(start),
                        s.everyday_company(end),
                    ),
                    path,
                    ANY_SHORTEST_PATH,
                    " -> ".join(
                        s.insider(cik) if position % 2 else s.company(cik)
                        for position, cik in enumerate(path)
                    ),
                    frozenset(path),
                    hops,
                )

    return drafts


# In the order in which they choose. The ones with the fewest possible questions come first.
KINDS = [
    Kind("lookup", 4, 1, companies_of_a_shared_name),
    Kind("lookup", 3, 1, parent_of_a_subsidiary),
    *(Kind("multi-hop", 10, 1, paths(hops)) for hops in (4, 3, 2, 1)),
    Kind("lookup", 6, 1, boards_of_a_director),
    Kind("lookup", 4, 1, directors_of_a_company),
    Kind("lookup", 3, 0, holder_of_a_job),
    Kind("totals", 5, 1, largest_in_an_industry),
    Kind("totals", 5, 1, companies_in_an_industry),
    Kind("totals", 4, 1, people_at_a_company),
    Kind("totals", 3, 1, companies_that_filed_on_a_day),
    Kind("totals", 3, 0, companies_with_a_year_end),
]


def write_questions(
    records: Records, seed: int = SEED
) -> tuple[list[GoldQuestion], list[GoldQuestion]]:
    """The development questions and the test questions."""
    source = Source(records, Network(records), random.Random(seed))
    used: set[int | str] = set(NEVER_USE)
    chosen: dict[str, list[Draft]] = {"dev": [], "test": []}
    types: dict[str, list[str]] = {"dev": [], "test": []}
    # First choose for all kinds, unclear names included. Replacing those afterwards, with other
    # random numbers, leaves every other question as it was.
    first = [_take(kind.drafts(source), kind.development + kind.test, used) for kind in KINDS]
    source.choose = random.Random(f"{seed} replacements")
    for kind, found in zip(KINDS, first, strict=True):
        unclear = [place for place, draft in enumerate(found) if not draft.text]
        clear = (draft for draft in kind.drafts(source) if draft.text)
        for place, draft in zip(unclear, _take(clear, len(unclear), used), strict=True):
            found[place] = draft
        for split, drafts in (
            ("dev", found[: kind.development]),
            ("test", found[kind.development :]),
        ):
            chosen[split] += drafts
            types[split] += [kind.type] * len(drafts)
    return (
        _numbered("dev", chosen["dev"], types["dev"]),
        _numbered("test", chosen["test"], types["test"]),
    )


def _take(drafts: Iterable[Draft], count: int, used: set[int | str]) -> list[Draft]:
    """The next drafts about companies and people that are not in `used` yet."""
    found: list[Draft] = []
    for draft in drafts:
        # Checked here and not earlier: looking at one more draft uses random numbers, and the
        # approved questions depend on that.
        if len(found) == count:
            break
        if not draft.uses & used:
            used |= draft.uses
            found.append(draft)
    if len(found) < count:
        raise ValueError(f"The data offers only {len(found)} of {count} questions of one kind.")
    return found


def _numbered(split: str, drafts: list[Draft], types: list[str]) -> list[GoldQuestion]:
    questions = []
    for type_ in TYPES:
        mine = [draft for draft, found in zip(drafts, types, strict=True) if found == type_]
        mine.sort(key=lambda draft: draft.board_hops or 0)
        questions += [
            GoldQuestion(
                question_id=f"{split}-{type_}-{number:02}",
                type=type_,
                text=draft.text or "",
                gold=[str(item) for item in draft.gold],
                rule=draft.rule,
                gold_in_words=draft.gold_in_words,
                board_hops=draft.board_hops,
            )
            for number, draft in enumerate(mine, start=1)
        ]
    return questions

"""Check the questions that are written by hand: meaning, no-answer and text + links.

A person writes the question, and the answer with its passages or the search words. For text +
links, code finds the candidate companies and a person decides yes or no for each. They are kept
in questions/dev.jsonl and questions/test.jsonl. This code finds the passages in the 10-K text and
searches the facts, so that nobody has to trust the writer. Messages give question IDs only,
because the test questions must stay hidden during tuning.
"""

import re
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping, Sequence
from functools import cached_property
from typing import Any

from src.gold.names import FirmNames, InsiderNames
from src.gold.network import Network
from src.gold.records import Records
from src.load.normalise import Chunk, Facts
from src.load.sentences import sentences

Row = dict[str, Any]

WAITING = "waiting for owner review"
SAME_LIST = "the list of companies must match exactly"
MUST_INCLUDE = (
    "an LLM judge accepts an answer that has every 'must include' point and nothing that "
    "contradicts the passage; a missing optional detail never makes it wrong"
)
NO_ANSWER = "only 'not in the data' is correct"
COUNTS = {
    ("dev", "meaning"): 8,  # so that the owner can check the judge on 30 answers
    ("dev", "no-answer"): 4,
    ("dev", "text + links"): 4,
    ("test", "meaning"): 20,
    ("test", "no-answer"): 20,
    ("test", "text + links"): 20,
}
TYPES = {type_ for _, type_ in COUNTS}
BANNED = re.compile(
    r"\b(sql|postgres|neo4j|cypher|vector|graph|table|column|node|edge|database|auditor|"
    r"jurisdiction|url|board hop)s?\b|\w_\w",
    re.I,
)
OPENING = "In this dataset, "
CLOSEST_SAVED = 3
COPIED_WORDS = 4  # this many words in a row, the same as in the company's text, is a copy
# What a person or src/gold/closest.py wrote about a candidate. The rest is found again each time.
WRITTEN = {"yes": ("passages",), "no": ("why_no", "closest_topic", "closest_passages")}
MOST_BOARD_HOPS = 3  # from the start company to a candidate
TOPIC_COMPANIES = range(4, 14)  # how many of the possible candidates should mention a topic
AROUND_MATCH = 120  # characters shown on each side


class Place:
    """One table row or chunk."""

    def __init__(self, where: str, text: str) -> None:
        self.where = where
        self.text = text
        self._lower = text.lower()

    def names(self, name: str) -> bool:
        # The first check is much faster than the pattern, and rules out nearly every place.
        return name.lower() in self._lower and bool(
            re.search(rf"(?<!\w){re.escape(name)}(?!\w)", self.text, re.I)
        )


class Sources:
    """The facts, ready to be searched. Each table row is searched as one plain sentence."""

    def __init__(self, facts: Facts) -> None:
        self.rows = [Place(s.passage_id, s.text) for s in sentences(facts)]
        self.chunks = [Place(c.chunk_id, body(c)) for c in facts.chunks]
        self._text_of = {chunk.where: chunk.text for chunk in self.chunks}
        self.chunks_of: dict[int, list[Chunk]] = defaultdict(list)
        for chunk in facts.chunks:
            self.chunks_of[chunk.company_cik].append(chunk)
        self.names = {c.cik: c.name for c in facts.companies}
        self._firms = FirmNames(self.names)
        self._network = Network(Records(facts))
        self._with_director = set(self._network.companies())
        self._insiders = InsiderNames({i.owner_cik: i.name for i in facts.insiders})

    def holds(self, chunk_id: str, passage: str) -> bool:
        return self._text_of.get(chunk_id) == passage

    def candidates(self, start: int) -> dict[int, int]:
        """The companies with 10-K text near the start company, with their board hops."""
        if start not in self._with_director:
            return {}
        return {
            cik: hops
            for hops in range(1, MOST_BOARD_HOPS + 1)
            for cik in self._network.at_board_hops(start, hops)
            if self.chunks_of.get(cik)  # a plain look-up of a missing company adds an empty list
        }

    @cached_property
    def possible_candidates(self) -> set[int]:
        """Every company that is in a group of two or more candidates."""
        groups = [self.candidates(start) for start in self._with_director]
        return {cik for group in groups if len(group) > 1 for cik in group}

    def is_clear(self, row: Row) -> bool:
        """The name in the question means this one company or insider only."""
        if "insider" in row:
            return bool(self._insiders.of(row["insider"]) == row["called"])
        return self._firms.is_clear(row["company"], row["called"])


def complete(row: Row, sources: Sources) -> Row:
    """Add what code can find: the chunk of each passage, or every match of the search words."""
    if row["type"] == "meaning":
        found: Row = {"evidence": [_find(p, row, sources) for p in row["passages"]]}
        rule = MUST_INCLUDE
    elif row["type"] == "no-answer":
        found = _search(row, sources) | {"gold_in_words": "Not in the data"}
        rule = NO_ANSWER
    elif row["type"] == "text + links":
        found = _judged_candidates(row, sources)
        rule = SAME_LIST
    else:
        return row
    # For the first two types `gold` stays empty: the IDs of the evidence are not the answer.
    fixed: Row = {"gold": [], "rule": rule, "board_hops": None}
    return {"owner_review": WAITING} | row | fixed | found


def _judged_candidates(row: Row, sources: Sources) -> Row:
    """The passage of each yes, and every match of the search words for each no."""
    near = sources.candidates(row["company"])
    candidates = []
    for candidate in row["candidates"]:
        cik = candidate["company"]
        own = [_on_one_line(c) for c in sources.chunks_of.get(cik, [])]
        found: Row = {"name": sources.names[cik], "board_hops": near.get(cik)}
        if candidate["verdict"] == "yes":
            about = {"question_id": row["question_id"], "company": cik}
            found["evidence"] = [_find(p, about, sources) for p in candidate["passages"]]
        else:
            found["searched"] = len(own)
            found["matches"] = list(_matches(row["keywords"], own))
        written = ("company", "verdict", *WRITTEN.get(candidate["verdict"], ()))
        candidates.append({key: candidate[key] for key in written if key in candidate} | found)
    yes = [c for c in candidates if c["verdict"] == "yes"]
    mention = [
        cik
        for cik in sources.possible_candidates
        if any(_matches(row["topic_words"], map(_on_one_line, sources.chunks_of[cik])))
    ]
    return {
        "candidates": candidates,
        "topic_companies": len(mention),
        "gold": [str(c["company"]) for c in yes],
        "gold_in_words": "; ".join(f"{c['name']} ({c['company']})" for c in yes),
    }


def _on_one_line(chunk: Chunk) -> Place:
    """So that a line break inside a phrase does not hide it from the word search."""
    return Place(chunk.chunk_id, " ".join(body(chunk).split()))


def body(chunk: Chunk) -> str:
    """Without the line that says where the chunk is from."""
    return chunk.text.split("\n", 1)[1]


def _find(passage: str, row: Row, sources: Sources) -> Row:
    pattern = re.compile(r"\s+".join(map(re.escape, passage.split())))
    found = [
        (chunk.chunk_id, match[0])
        for chunk in sources.chunks_of[row["company"]]
        if (match := pattern.search(body(chunk)))
    ]
    if not found or not passage.strip():
        raise ValueError(f"{row['question_id']}: a passage is not in one chunk of the 10-K text.")
    return {"chunk_ids": [chunk_id for chunk_id, _ in found], "passage": found[0][1]}


def _search(row: Row, sources: Sources) -> Row:
    """In the rows and text about the company or insider, and in all others that name it."""
    called = row["called"]
    if "insider" in row:
        own_id, own_chunks = f"(owner CIK {row['insider']})", []
    else:
        own_id, own_chunks = f"(CIK {row['company']})", sources.chunks_of[row["company"]]
    own_ids = {chunk.chunk_id for chunk in own_chunks}
    rows = [row for row in sources.rows if own_id in row.text or row.names(called)]
    own = [chunk for chunk in sources.chunks if chunk.where in own_ids]
    others = [
        chunk
        for chunk in sources.chunks
        if chunk.where not in own_ids and chunk.names(called)
    ]
    return {
        "searched": {
            "table_rows": len(rows),
            "own_chunks": len(own),
            "other_chunks_naming_it": len(others),
        },
        "matches": list(_matches(row["keywords"], [*rows, *own, *others])),
    }


def _matches(keywords: Sequence[str], places: Iterable[Place]) -> Iterable[Row]:
    """At the start of a word, so "recall" also finds "recalled"."""
    if not keywords:
        return
    pattern = re.compile(rf"(?<!\w)({'|'.join(map(re.escape, keywords))})\w*", re.I)
    for place in places:
        text = place.text
        for match in pattern.finditer(text):
            start, end = max(0, match.start() - AROUND_MATCH), match.end() + AROUND_MATCH
            around = " ".join(text[start:end].split())
            yield {"where": place.where, "found": match[0], "text": around}


def problems(
    splits: Mapping[str, Sequence[Row]],
    sources: Sources,
    counts: Mapping[tuple[str, str], int] = COUNTS,
) -> list[str]:
    """Every broken rule of SPEC section 5, without the text of the question."""
    found = []
    have = Counter((split, row["type"]) for split, rows in splits.items() for row in rows)
    for (split, type_), count in counts.items():
        if have[split, type_] != count:
            found.append(f"{split}: needs {count} {type_} questions, has {have[split, type_]}")
    written = [row for rows in splits.values() for row in rows if row["type"] in TYPES]
    for key in ("question_id", "text"):
        if len({row[key] for row in written}) < len(written):
            found.append(f"two questions have the same {key}")
    linked = [row for row in written if row["type"] == "text + links"]
    for what, keys in (
        ("candidate group", [frozenset(c["company"] for c in r["candidates"]) for r in linked]),
        ("topic", [r["topic"] for r in linked]),
    ):
        if len(set(keys)) < len(keys):
            found.append(f"two questions have the same {what}")
    about = Counter(_about(row) for row in written)
    for row in written:
        found += [f"{row['question_id']}: {problem}" for problem in _broken(row, sources)]
        if about[_about(row)] > 1:
            found.append(f"{row['question_id']}: its company or insider is asked about twice")
    return found


def _about(row: Row) -> tuple[str, int]:
    return ("insider", row["insider"]) if "insider" in row else ("company", row["company"])


def _broken(row: Row, sources: Sources) -> Iterable[str]:
    text = row["text"]
    if not (text.startswith(OPENING) and text.endswith("?")):
        yield "must start with 'In this dataset, ' and end with a question mark"
    if BANNED.search(text):
        yield "has a banned word"
    if row["called"] not in text:
        yield "does not hold the name it is about"
    if not sources.is_clear(row):
        yield "the name does not point to one record"
    companies = [row["company"]] if "company" in row else []
    companies += [c["company"] for c in row.get("candidates", [])]
    if any(_copies(row, cik, sources) for cik in companies):
        yield f"copies {COPIED_WORDS} or more words in a row from the company's text"
    if row["type"] == "meaning":
        if not row["gold_in_words"].strip():
            yield "has no answer"
        if not row["passages"]:
            yield "has no passage"
        points = row.get("must_include", [])
        if not points or not all(point.strip() for point in points):
            yield "does not say what an answer must include"
        if "optional" not in row:
            yield "does not say which details are optional"
    elif row["type"] == "text + links":
        yield from _candidate_problems(row, sources)
    else:
        if not row["keywords"]:
            yield "has no keyword"
        if not row["why_no_answer"].strip():
            yield "does not say why there is no answer"
        yield from _closest_problems(row, row.get("closest_question") == row["text"], sources)
        if not row.get("closest_verdict", "").strip():
            yield "has no verdict on its closest passages"


def _candidate_problems(row: Row, sources: Sources) -> Iterable[str]:
    candidates = row["candidates"]
    ciks = [c["company"] for c in candidates]
    if sorted(ciks) != sorted(sources.candidates(row["company"])) or len(ciks) < 2:
        yield f"its candidates are not the companies with text within {MOST_BOARD_HOPS} board hops"
    if {c["verdict"] for c in candidates} != {"yes", "no"}:
        yield "needs both a yes and a no, and each verdict must be yes or no"
    if row["topic"] not in row["text"]:
        yield "does not hold its topic"
    if re.search("cyber", row["text"], re.I):
        yield "is about cyber attacks, which nearly every company mentions"
    if row["topic_companies"] not in TOPIC_COMPANIES:
        yield f"its topic is in the text of {row['topic_companies']} of the possible companies"
    if not row["keywords"]:
        yield "has no keyword"
    # By place, not by name or verdict, because those are part of the answer.
    for place, c in enumerate(candidates, 1):
        if not c.get("passages" if c["verdict"] == "yes" else "why_no"):
            yield f"candidate {place} needs a passage or a reason for its verdict"
        if c["verdict"] == "no":
            for problem in _closest_problems(c, c.get("closest_topic") == row["topic"], sources):
                yield f"candidate {place}: {problem}"


def _closest_problems(row: Row, is_current: bool, sources: Sources) -> Iterable[str]:
    """The passages were found by src/gold/closest.py for the present wording."""
    passages = row.get("closest_passages", [])
    if len(passages) != CLOSEST_SAVED or not is_current:
        yield "its closest passages must be found again with src.gold.closest"
    elif not all(sources.holds(p["chunk_ids"][0], p["passage"]) for p in passages):
        yield "a closest passage is not in the 10-K text"


def _copies(row: Row, company: int, sources: Sources) -> bool:
    # The name is not a copied phrase, so the question is checked on each side of it.
    parts = row["text"].removeprefix(OPENING).split(row["called"])
    phrases = set().union(*(_runs(part) for part in parts))
    return any(phrases & _runs(body(c)) for c in sources.chunks_of.get(company, []))


def _runs(text: str) -> set[tuple[str, ...]]:
    words = re.findall(r"\w+", text.lower())
    return {tuple(words[i : i + COPIED_WORDS]) for i in range(len(words) - COPIED_WORDS + 1)}

"""Check the questions that are written by hand: meaning and no-answer.

A person writes the question, and the answer with its passages or the search words. They are kept
in questions/dev.jsonl and questions/test.jsonl. This code finds the passages in the 10-K text and
searches the facts, so that nobody has to trust the writer. Messages give question IDs only,
because the test questions must stay hidden during tuning.
"""

import re
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping, Sequence
from typing import Any

from src.gold.names import FirmNames, InsiderNames
from src.load.normalise import Chunk, Facts
from src.load.sentences import sentences

Row = dict[str, Any]

WAITING = "waiting for owner review"
JUDGED = "an LLM judge compares it with the answer that the owner approved"
NO_ANSWER = "only 'not in the data' is correct"
COUNTS = {
    ("dev", "meaning"): 4,
    ("dev", "no-answer"): 4,
    ("test", "meaning"): 20,
    ("test", "no-answer"): 20,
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
        self._firms = FirmNames({c.cik: c.name for c in facts.companies})
        self._insiders = InsiderNames({i.owner_cik: i.name for i in facts.insiders})

    def holds(self, chunk_id: str, passage: str) -> bool:
        return self._text_of.get(chunk_id) == passage

    def is_clear(self, row: Row) -> bool:
        """The name in the question means this one company or insider only."""
        if "insider" in row:
            return bool(self._insiders.of(row["insider"]) == row["called"])
        return self._firms.is_clear(row["company"], row["called"])


def complete(row: Row, sources: Sources) -> Row:
    """Add what code can find: the chunk of each passage, or every match of the search words."""
    if row["type"] == "meaning":
        found: Row = {"evidence": [_find(p, row, sources) for p in row["passages"]]}
        rule = JUDGED
    elif row["type"] == "no-answer":
        found = _search(row, sources) | {"gold_in_words": "Not in the data"}
        rule = NO_ANSWER
    else:
        return row
    # The IDs of the evidence are not the answer, so `gold` stays empty.
    fixed: Row = {"gold": [], "rule": rule, "board_hops": None}
    return {"owner_review": WAITING} | row | fixed | found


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
    if "company" in row and _copies(row, sources):
        yield f"copies {COPIED_WORDS} or more words in a row from the company's text"
    if row["type"] == "meaning":
        if not row["gold_in_words"].strip():
            yield "has no answer"
        if not row["passages"]:
            yield "has no passage"
    else:
        if not row["keywords"]:
            yield "has no keyword"
        if not row["why_no_answer"].strip():
            yield "does not say why there is no answer"
        yield from _closest_problems(row, sources)


def _closest_problems(row: Row, sources: Sources) -> Iterable[str]:
    """The passages were found by src/gold/closest.py, and a person decided about them."""
    passages = row.get("closest_passages", [])
    if len(passages) != CLOSEST_SAVED or row.get("closest_question") != row["text"]:
        yield "its closest passages must be found again with src.gold.closest"
    elif not all(sources.holds(p["chunk_ids"][0], p["passage"]) for p in passages):
        yield "a closest passage is not in the 10-K text"
    if not row.get("closest_verdict", "").strip():
        yield "has no verdict on its closest passages"


def _copies(row: Row, sources: Sources) -> bool:
    # The name is not a copied phrase, so the question is checked on each side of it.
    parts = row["text"].removeprefix(OPENING).split(row["called"])
    phrases = set().union(*(_runs(part) for part in parts))
    return any(phrases & _runs(body(c)) for c in sources.chunks_of[row["company"]])


def _runs(text: str) -> set[tuple[str, ...]]:
    words = re.findall(r"\w+", text.lower())
    return {tuple(words[i : i + COPIED_WORDS]) for i in range(len(words) - COPIED_WORDS + 1)}

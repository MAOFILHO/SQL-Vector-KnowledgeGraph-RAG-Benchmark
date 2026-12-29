"""Write stored names the way a person would, and check that they still point to one record.

"STEINOUR STEPHEN D" becomes "Stephen Steinour", "SKYWORKS SOLUTIONS, INC." becomes "Skyworks
Solutions". A name that could mean two records gives None, and its question is not asked.
"""

import re
from collections import defaultdict
from collections.abc import Iterable, Mapping

ENDING = re.compile(
    r"(,? (& )?(inc|incorporated|corp|corporation|co|company|companies|ltd|limited|llc|lp|plc|pty|"
    r"n\.?v|b\.?v|gmbh)\.?|,| ?/\w+/?)$",
    re.I,
)
# All-capital names say nothing about these words.
SPELLING = {
    "salesforce.com": "Salesforce",
    "papa johns": "Papa John's",
    "williams sonoma": "Williams-Sonoma",
    "mid america": "Mid-America",
    "patterson uti": "Patterson-UTI",
    "metlife": "MetLife",
    "neuroone": "NeuroOne",
    "kempharm": "KemPharm",
    "ziprecruiter": "ZipRecruiter",
    "tetra technologies": "TETRA Technologies",
}
# Other short words without a vowel need no entry.
INITIALS = {"OGE", "LCI", "UTI", "USA", "AGL", "EQT", "UFP"}
SMALL_WORDS = {"of", "and", "the", "for", "in"}
NAME_SUFFIXES = {"jr", "sr", "ii", "iii", "iv", "v", "md", "phd", "et", "al"}
FIRM_WORDS = set(
    "inc corp corporation co company ltd limited llc llp lp plc nv sa ag gmbh trust fund funds "
    "partners partnership capital management holdings group foundation family bank gp investment "
    "investments investors ventures associates advisors international american".split()
)
INDUSTRY_WORDS = {
    "navagation": "navigation",
    "sys": "systems",
    "pipe lines": "pipelines",
    "guidance, aeronautical": "guidance and aeronautical",
}


def _words(name: str) -> list[str]:
    name = name.lower().replace(".com", " com").replace("&", " and ")
    return re.findall(r"\w+", re.sub(r"['’.]", "", name))


class _Phrases:
    """Finds the records whose name holds a phrase, wherever it is and however it is spaced."""

    def __init__(self, names: Iterable[tuple[int | str, str]]) -> None:
        self._found: dict[str, set[int | str]] = defaultdict(set)
        for key, name in names:
            words = _words(name)
            for start in range(len(words)):
                for end in range(start + 1, len(words) + 1):
                    self._found["".join(words[start:end])].add(key)

    def only(self, key: int | str, phrase: str) -> bool:
        return self._found["".join(_words(phrase))] == {key}


class FirmNames:
    """Everyday names of companies or subsidiaries."""

    def __init__(self, names: Mapping[int, str | None]) -> None:
        self._names = names
        self._phrases = _Phrases((key, name) for key, name in names.items() if name)

    def of(self, key: int) -> str | None:
        name = everyday_firm(self._names[key] or "")
        return name if name and self.is_clear(key, name) else None

    def is_clear(self, key: int, name: str) -> bool:
        """True if this name, as a person would write it, is part of this one stored name only."""
        return self._phrases.only(key, name)


def everyday_firm(stored: str) -> str:
    name = stored.strip()
    while (shorter := ENDING.sub("", name)) != name and shorter:
        name = shorter
    rest = name.removesuffix(" Holdings").removesuffix(" HOLDINGS").rstrip(",")
    if len(rest) > 4:  # "QCR Holdings" is what people say, and "CrowdStrike"
        name = rest
    if not name.isupper():
        return name
    text = " ".join(_capital(word, first=i == 0) for i, word in enumerate(name.split()))
    for plain, spelling in SPELLING.items():
        text = re.sub(rf"\b{re.escape(plain)}(?!\w)", spelling, text, flags=re.I)
    return text


def _capital(word: str, first: bool) -> str:
    if word.lower() in SMALL_WORDS and not first:
        return word.lower()
    letters = re.sub(r"[^A-Z]", "", word)
    if letters in INITIALS or (len(letters) <= 3 and not re.search("[AEIOUY]", letters)):
        return word
    return re.sub(r"[A-Z][A-Z'’]*", lambda part: part[0].capitalize(), word)


class InsiderNames:
    """Everyday names of people. The stored form is LAST FIRST MIDDLE."""

    def __init__(self, names: Mapping[int, str | None]) -> None:
        self._names = names
        self._with_word: dict[str, set[int]] = defaultdict(set)
        self._words = {cik: _words(name) for cik, name in names.items() if name}
        for cik, words in self._words.items():
            for word in words:
                self._with_word[word].add(cik)

    def of(self, cik: int) -> str | None:
        """First and last name, with the middle initial if another insider needs it."""
        stored = re.sub(r"[.,]", "", self._names[cik] or "").split()
        words = self._words.get(cik, [])
        # A firm has no first and last name to turn round.
        if len(stored) < 2 or FIRM_WORDS & {*words} or re.search(r"[\d&/]", " ".join(stored)):
            return None
        last, first, *middle = (_person(word) for word in stored)
        middle = [word for word in middle if word.lower() not in NAME_SUFFIXES]
        if len(first) == 1:  # "M. Kevin McEvoy"
            if not middle:
                return None
            first, middle = f"{first}. {middle[0]}", middle[1:]
        alike = self._alike(cik, last, first)
        if not alike:
            return f"{first} {last}"
        if middle and all(self._other_middle(other, last, first, middle[0]) for other in alike):
            return f"{first} {middle[0][0]}. {last}"
        return None

    def _alike(self, cik: int, last: str, first: str) -> set[int]:
        """The others who could be meant: same last name, and same first name or its initial.

        In any order, because some names are stored as FIRST LAST.
        """
        *_, given = _words(first)
        family = _words(last)  # two words if it has a hyphen
        return {
            other
            for other in self._with_word[family[0]] - {cik}
            if {*family} <= {*self._words[other]}
            and (given in self._words[other] or self._words[other][len(family) :][:1] == [given[0]])
        }

    def _other_middle(self, cik: int, last: str, first: str, middle: str) -> bool:
        """True only if this insider surely has another middle initial."""
        rest = [
            word
            for word in self._words[cik]
            if word not in {*_words(last), *_words(first)} | NAME_SUFFIXES
        ]
        return bool(rest) and all(word[0] != middle[0].lower() for word in rest)


def _person(word: str) -> str:
    if not word.isupper():
        return word
    word = "-".join(part.capitalize() for part in word.split("-"))
    return re.sub(r"^(Mc|O')(\w)", lambda m: m[1] + m[2].upper(), word)


class IndustryNames:
    def __init__(self, names: Iterable[str]) -> None:
        # Both forms, so that the everyday name is checked against the stored ones too.
        self._names = {name: everyday_industry(name) for name in names}
        self._phrases = _Phrases(
            (name, form) for name, everyday in self._names.items() for form in (name, everyday)
        )

    def of(self, stored: str) -> str | None:
        return self._names[stored] if self._phrases.only(stored, self._names[stored]) else None


def everyday_industry(stored: str) -> str:
    name = stored.lower().replace(" & ", " and ").removesuffix(", nec")
    name = name.removeprefix("services-").replace("(no ", "(not ")
    name = re.sub(r"^(retail|wholesale)-(\1 )?", r"\1 ", name)
    for word, better in INDUSTRY_WORDS.items():
        name = re.sub(rf"(?<!\w){re.escape(word)}(?!\w)", better, name)
    return name

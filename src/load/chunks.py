"""Split 10-K text into chunks that the embedding model can read in full."""

import json
import re
from bisect import bisect_left
from pathlib import Path

from tokenizers import Tokenizer

SENTENCE_END = re.compile(r"[.!?][\"”’)]*\s+")
LINE_END = re.compile(r"\n")
SPACE = re.compile(r"\s+")


class Splitter:
    """Counts length with the embedding model's own tokenizer, so no chunk is cut off later."""

    def __init__(self, model_path: Path) -> None:
        settings = json.loads((model_path / "sentence_bert_config.json").read_text())
        self._limit = settings["max_seq_length"] - 2  # the model adds a start and an end token
        self._tokenizer = Tokenizer.from_file(str(model_path / "tokenizer.json"))
        self._tokenizer.no_truncation()
        self._tokenizer.no_padding()

    def split(self, header: str, body: str) -> list[str]:
        """Pieces of the body, without overlap, each below a copy of the header line."""
        size = self._limit - len(self._token_starts(header))
        starts = self._token_starts(body)
        chunks = []
        first = 0
        while first < len(starts):
            after = first + size
            if after < len(starts):
                cut = _best_cut(body, starts[first], starts[after])
                after = bisect_left(starts, cut)
            else:
                cut = len(body)
            chunks.append(f"{header}\n{body[starts[first] : cut].strip()}")
            first = after
        return chunks

    def _token_starts(self, text: str) -> list[int]:
        return [start for start, _ in self._tokenizer.encode(text, add_special_tokens=False).offsets]


def _best_cut(text: str, start: int, end: int) -> int:
    """The last sentence end in the second half, or else the last line end, or else a space."""
    for boundary in (SENTENCE_END, LINE_END, SPACE):
        cuts = [m.end() for m in boundary.finditer(text, (start + end) // 2, end)]
        if cuts:
            return cuts[-1]
    return end

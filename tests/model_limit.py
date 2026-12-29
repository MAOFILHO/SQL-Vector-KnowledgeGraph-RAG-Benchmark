"""Measure texts with the embedding model itself, not with the code that splits them."""

from pathlib import Path

from sentence_transformers import SentenceTransformer


def longest(model_path: Path, texts: list[str]) -> int:
    """The most tokens in any text, counted before the model would cut it off."""
    model = SentenceTransformer(str(model_path), device="cpu", local_files_only=True)
    assert model.max_seq_length == 256
    tokenizer = model.tokenizer.backend_tokenizer
    tokenizer.no_truncation()
    tokenizer.no_padding()
    return max(len(encoded.ids) for encoded in tokenizer.encode_batch(texts))

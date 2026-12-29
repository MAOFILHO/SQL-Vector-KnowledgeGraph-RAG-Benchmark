"""What one load reports: the counts, and the build effort of the arm (SPEC section 6)."""

import json
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class LoadResult:
    counts: dict[str, int]
    seconds: float  # for the vector arm, this includes making the embeddings
    storage_bytes: int  # data and indexes, without transaction logs


def save_build_effort(path: Path, results: dict[str, LoadResult]) -> None:
    """Replace the file with the figures of this load, one entry per arm."""
    effort = {
        arm: {"load_seconds": round(r.seconds, 1), "storage_bytes": r.storage_bytes}
        for arm, r in results.items()
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(effort, indent=2) + "\n", encoding="utf-8")

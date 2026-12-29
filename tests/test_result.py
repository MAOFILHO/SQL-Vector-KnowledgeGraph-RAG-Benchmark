import json
from pathlib import Path

from src.load.result import LoadResult, save_build_effort


def test_build_effort_is_saved_per_arm(tmp_path: Path) -> None:
    path = tmp_path / "results/build_effort.json"
    save_build_effort(path, {"sql": LoadResult({"filings": 1}, 1.234, 2048)})
    save_build_effort(path, {"kg": LoadResult({"filings": 1}, 5.0, 4096)})
    assert json.loads(path.read_text()) == {"kg": {"load_seconds": 5.0, "storage_bytes": 4096}}

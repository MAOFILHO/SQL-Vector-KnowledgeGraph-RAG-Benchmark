import pytest

from src.config import ROOT, load_config
from src.load.chunks import Splitter
from src.load.normalise import Facts, normalise


@pytest.fixture(autouse=True)
def no_freeze_check(monkeypatch: pytest.MonkeyPatch) -> None:
    """The real check opens the test questions. tests/test_freeze.py tests it on made-up files."""
    monkeypatch.setattr("src.spending.check_frozen", lambda: "")


@pytest.fixture(scope="session")
def facts() -> Facts:
    dataset = load_config().dataset
    staging = dataset.staging_path
    if not staging.exists():
        pytest.fail(f"No dataset in {staging.relative_to(ROOT)}. Run `make load` first.")
    return normalise(staging, Splitter(dataset.model_path).split)

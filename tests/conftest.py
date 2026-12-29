import pytest

from src.config import ROOT, load_config
from src.load.normalise import Facts, normalise


@pytest.fixture(scope="session")
def facts() -> Facts:
    staging = load_config().dataset.path / "data/staging"
    if not staging.exists():
        pytest.fail(f"No dataset in {staging.relative_to(ROOT)}. Run `make load` first.")
    return normalise(staging)

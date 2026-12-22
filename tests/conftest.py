from pathlib import Path
from tempfile import TemporaryDirectory

import pytest


@pytest.fixture
def shared_dir():
    with TemporaryDirectory(prefix="httpdir-test-") as path:
        yield Path(path).resolve()

from pathlib import Path
from tempfile import TemporaryDirectory

import pytest


@pytest.fixture
def shared_dir():
    """Each server test gets a private share, removed immediately after use."""
    with TemporaryDirectory(prefix="httpdir-test-") as path:
        yield Path(path).resolve()

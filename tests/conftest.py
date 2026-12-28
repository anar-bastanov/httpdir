from pathlib import Path
from tempfile import TemporaryDirectory

import pytest


@pytest.fixture
def shared_dir():
    with TemporaryDirectory(prefix="httpdir-test-") as path:
        yield Path(path).resolve()


@pytest.fixture(
    params=[
        (),
        ("--no-download",),
        ("--no-upload",),
        ("--no-text",),
        ("--no-upload", "--no-download"),
        ("--no-upload", "--no-text"),
        ("--no-download", "--no-text"),
    ]
)
def transfer_flags(request):
    return request.param

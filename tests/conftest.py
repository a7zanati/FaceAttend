import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


@pytest.fixture
def ctx(tmp_path, monkeypatch):
    monkeypatch.setenv("FACEATTEND_DATA", str(tmp_path / "data"))
    from faceattend.config import data_dir
    from faceattend.core.context import AppContext
    c = AppContext(data_dir())
    yield c
    c.db.close()


SAMPLES = Path(os.environ.get("FA_SAMPLES", "/home/user/build/samples"))

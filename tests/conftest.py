import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


@pytest.fixture(autouse=True)
def isolated_env(tmp_path, monkeypatch):
    monkeypatch.setenv("FLIPPER_STUDIO_SD", str(tmp_path / "sd"))
    monkeypatch.setenv("FLIPPER_STUDIO_WORKSPACE", str(tmp_path / "apps"))
    monkeypatch.setenv("FLIPPER_STUDIO_MODE", "sandbox")
    monkeypatch.delenv("FLIPPER_BT_PORT", raising=False)
    import flipper_studio.actions as actions
    from flipper_studio.manager import FlipperManager, set_manager
    actions.WORKSPACE = tmp_path / "apps"
    m = FlipperManager("sandbox", sd_root=tmp_path / "sd")
    set_manager(m)
    yield m
    set_manager(None)

from __future__ import annotations

from typing import TYPE_CHECKING

from pymmcore_plus import _discovery

if TYPE_CHECKING:
    from pathlib import Path

    import pytest


def test_installed_mm_order(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    names = [
        "Micro-Manager-74.20250825",
        "Micro-Manager-nightly20261201",
        "Micro-Manager-2.0.3-20261205",
        "Micro-Manager-abc1234",
        "Micro-Manager_2.0.3_20261210",
        "Micro-Manager-nightly20261207",
        "Micro-Manager_2.0.3_20261207",
    ]
    for name in names:
        (tmp_path / name).mkdir()
    (tmp_path / "Micro-Manager-not-a-dir").touch()
    monkeypatch.setattr(_discovery, "USER_DATA_MM_PATH", tmp_path)

    found = [d.path.name for d in _discovery._mmcore_installed_mm()]

    assert found == [
        "Micro-Manager_2.0.3_20261210",
        "Micro-Manager_2.0.3_20261207",
        "Micro-Manager-nightly20261207",
        "Micro-Manager-2.0.3-20261205",
        "Micro-Manager-nightly20261201",
        "Micro-Manager-abc1234",
        "Micro-Manager-74.20250825",
    ]

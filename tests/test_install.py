"""Test the install module functions."""

from __future__ import annotations

import hashlib
import json
import subprocess
import zipfile
from typing import TYPE_CHECKING, Any
from unittest.mock import Mock, patch

import pytest
import typer

from pymmcore_plus import install as install_mod
from pymmcore_plus.install import MACH, PLATFORM, install

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator
    from pathlib import Path


@pytest.fixture(autouse=True)
def _clear_install_caches() -> Iterator[None]:
    install_mod._nightly_builds.cache_clear()
    install_mod.available_versions.cache_clear()
    yield
    install_mod._nightly_builds.cache_clear()
    install_mod.available_versions.cache_clear()


def _create_test_zip(zip_path: Path) -> None:
    """Create a test zip file with some dummy content."""
    with zipfile.ZipFile(zip_path, "w") as zf:
        # Add some dummy device adapter files
        zf.writestr("DCam.dll", "dummy content")
        zf.writestr("DStage.dll", "dummy content")
        zf.writestr("DWheel.dll", "dummy content")
        zf.writestr("libmmgr_dal_DCam.so", "dummy content")


def _mock_urlopen(url: str) -> Any:
    """Mock urlopen for GitHub API calls."""

    class MockResponse:
        def read(self) -> bytes:
            if "api.github.com" in url:
                # Mock GitHub API response
                releases_data = [
                    {"tag_name": "74.20250825"},
                    {"tag_name": "74.20250820"},
                    {"tag_name": "74.20250815"},
                    {"tag_name": "73.20250318"},
                    {"tag_name": "71.20221031"},
                ]
                return json.dumps(releases_data).encode()
            if url.endswith("/index.json"):
                return json.dumps({"builds": []}).encode()
            return b""

        def decode(self, encoding: str = "utf-8") -> str:
            return self.read().decode(encoding)

        def __enter__(self) -> MockResponse:
            return self

        def __exit__(self, *args: Any) -> None:
            pass

    return MockResponse()


def _mock_download_url(url: str, output_path: Path, show_progress: bool = True) -> None:
    """Mock download URL function that creates a test zip file."""
    _create_test_zip(output_path)


def _mock_subprocess_run(*args, **kwargs):
    """Mock subprocess.run to avoid actually running xattr."""
    return Mock(returncode=0)


def test_test_dev_install_basic(tmp_path: Path) -> None:
    """Test basic functionality of _test_dev_install."""
    dest = tmp_path / "test_install"

    # just to exercise the code path where apple silicon auto-downloads test adapters
    test_adapters = not (PLATFORM == "Darwin" and MACH == "arm64")
    with (
        patch("pymmcore_plus.install.urlopen", _mock_urlopen),
        patch("pymmcore_plus.install._download_url", _mock_download_url),
        patch("subprocess.run", _mock_subprocess_run),
    ):
        install(dest=dest, release="20250825", test_adapters=test_adapters)

    # Check that destination directory exists
    assert dest.exists()

    # Check that files were extracted (zip contains dummy device files)
    files = list(dest.rglob("*"))
    assert len(files) > 0


def test_test_dev_install_latest(tmp_path: Path) -> None:
    """Test _test_dev_install with 'latest' release."""
    dest = tmp_path / "test_install_latest"

    with (
        patch("pymmcore_plus.install.urlopen", _mock_urlopen),
        patch("pymmcore_plus.install._download_url", _mock_download_url),
        patch("subprocess.run", _mock_subprocess_run),
    ):
        install(dest=dest, release="latest", test_adapters=True)

    assert dest.exists()


def test_test_dev_install_latest_compatible(tmp_path: Path) -> None:
    """Test _test_dev_install with 'latest-compatible' release."""
    dest = tmp_path / "test_install_compatible"

    with (
        patch("pymmcore_plus.install.urlopen", _mock_urlopen),
        patch("pymmcore_plus.install._download_url", _mock_download_url),
        patch("subprocess.run", _mock_subprocess_run),
        patch("pymmcore_plus.install.PYMMCORE_DIV", 74),
    ):
        install(dest=dest, release="latest-compatible", test_adapters=True)

    assert dest.exists()


def test_test_dev_install_invalid_release(tmp_path: Path) -> None:
    """Test _test_dev_install with invalid release."""
    dest = tmp_path / "test_install_invalid"

    with (
        patch("pymmcore_plus.install.urlopen", _mock_urlopen),
        pytest.raises(ValueError, match="not found"),
    ):
        install(dest=dest, release="invalid_release", test_adapters=True)


def test_test_dev_install_no_compatible_releases(tmp_path: Path) -> None:
    """Test error when no compatible releases are found."""
    dest = tmp_path / "test_install_no_compat"

    def mock_empty_github_releases():
        """Mock GitHub API with no releases for old interface."""
        return {}

    with (
        patch("pymmcore_plus.install.urlopen", _mock_urlopen),
        patch("pymmcore_plus.install.PYMMCORE_DIV", 50),
        patch(
            "pymmcore_plus.install._available_test_adapter_releases",
            mock_empty_github_releases,
        ),
        pytest.raises(ValueError, match="No test device releases found"),
    ):
        install(dest=dest, release="latest-compatible", test_adapters=True)


def test_test_dev_install_creates_directory(tmp_path: Path) -> None:
    """Test that _test_dev_install creates the destination directory."""
    dest = tmp_path / "nested" / "test_install"

    # Ensure the directory doesn't exist initially
    assert not dest.exists()

    with (
        patch("pymmcore_plus.install.urlopen", _mock_urlopen),
        patch("pymmcore_plus.install._download_url", _mock_download_url),
        patch("subprocess.run", _mock_subprocess_run),
    ):
        install(dest=dest, release="20250825", test_adapters=True)

    # Check that the nested directory was created
    assert dest.exists()


def test_test_adapter_releases_git_fallback() -> None:
    """If the GitHub API is unavailable, fall back to `git ls-remote --tags`."""
    from urllib.error import HTTPError

    def _raise(url: str) -> Any:
        raise HTTPError(url, 403, "Forbidden", None, None)  # type: ignore[arg-type]

    stdout = (
        "aaaa\trefs/tags/74.20250820\n"
        "bbbb\trefs/tags/75.20261014\n"
        "cccc\trefs/tags/75.20261104\n"
    )
    install_mod._available_test_adapter_releases.cache_clear()
    try:
        with (
            patch("pymmcore_plus.install.urlopen", _raise),
            patch("subprocess.run", return_value=Mock(stdout=stdout)) as run,
        ):
            releases = install_mod._available_test_adapter_releases()
        assert "ls-remote" in run.call_args.args[0]
        assert releases == {
            "20250820": "74.20250820",
            "20261014": "75.20261014",
            "20261104": "75.20261104",
        }
    finally:
        install_mod._available_test_adapter_releases.cache_clear()


INSTALLER_BYTES = b"fake installer"
INSTALLER_MD5 = hashlib.md5(INSTALLER_BYTES).hexdigest()


def _index_entry(id: str, platform: str = "windows-x64", **kw: Any) -> dict:
    filename = (
        f"MMSetup-x64-nightly{id}.exe"
        if platform.startswith("windows")
        else f"Micro-Manager-x64-nightly{id}.dmg"
    )
    entry = {
        "id": id,
        "date": f"{id[:4]}-{id[4:6]}-{id[6:]}",
        "filename": filename,
        "url": f"https://download.micro-manager.org/micro-manager/nightly/{platform}/{filename}",
        "size": len(INSTALLER_BYTES),
        "md5": INSTALLER_MD5,
        "uploaded": f"{id[:4]}-{id[4:6]}-{id[6:]}T06:31:02Z",
    }
    entry.update(kw)
    return entry


def _index_urlopen(builds: list[dict], requested: list[str]) -> Callable[[str], Any]:
    def urlopen(url: str) -> Any:
        requested.append(url)
        resp = Mock()
        resp.read.return_value = json.dumps({"builds": builds}).encode()
        resp.__enter__ = Mock(return_value=resp)
        resp.__exit__ = Mock(return_value=None)
        return resp

    return urlopen


def _write_installer(url: str, output_path: Path, show_progress: bool = True) -> None:
    output_path.write_bytes(INSTALLER_BYTES)


@pytest.mark.parametrize(
    ("platform", "mach", "expected"),
    [
        ("Darwin", "arm64", "macos-arm64"),
        ("Darwin", "x86_64", "macos-x64"),
        ("Windows", "AMD64", "windows-x64"),
        ("Linux", "x86_64", None),
    ],
)
def test_nightly_platform(
    monkeypatch: pytest.MonkeyPatch, platform: str, mach: str, expected: str | None
) -> None:
    monkeypatch.setattr(install_mod, "PLATFORM", platform)
    monkeypatch.setattr(install_mod, "MACH", mach)
    assert install_mod._nightly_platform() == expected


@pytest.mark.parametrize(
    ("release", "expected_id"), [("latest", "20261207"), ("20261205", "20261205")]
)
def test_install_nightly_windows(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, release: str, expected_id: str
) -> None:
    monkeypatch.setattr(install_mod, "PLATFORM", "Windows")
    monkeypatch.setattr(install_mod, "MACH", "AMD64")
    builds = [_index_entry(i) for i in ("20261207", "20261206", "20261205")]
    requested: list[str] = []
    with (
        patch("pymmcore_plus.install.urlopen", _index_urlopen(builds, requested)),
        patch("pymmcore_plus.install._download_url", wraps=_write_installer) as dl,
        patch("pymmcore_plus.install._win_install") as win_install,
    ):
        install(dest=tmp_path, release=release, log_msg=Mock())

    assert requested == [
        "https://download.micro-manager.org/micro-manager/nightly/windows-x64/index.json"
    ]
    assert dl.call_args.kwargs["url"].endswith(f"MMSetup-x64-nightly{expected_id}.exe")
    installer, install_path, _ = win_install.call_args.args
    assert installer.name == f"MMSetup-x64-nightly{expected_id}.exe"
    assert install_path == tmp_path.resolve() / f"Micro-Manager-nightly{expected_id}"


def test_install_nightly_macos(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(install_mod, "PLATFORM", "Darwin")
    monkeypatch.setattr(install_mod, "MACH", "x86_64")
    builds = [_index_entry("20261207", "macos-x64")]
    requested: list[str] = []
    with (
        patch("pymmcore_plus.install.urlopen", _index_urlopen(builds, requested)),
        patch("pymmcore_plus.install._download_url", _write_installer),
        patch("pymmcore_plus.install._mac_install") as mac_install,
    ):
        install(dest=tmp_path, release="latest", log_msg=Mock())

    assert requested[0].endswith("/micro-manager/nightly/macos-x64/index.json")
    installer, install_path, _ = mac_install.call_args.args
    assert installer.name == "Micro-Manager-x64-nightly20261207.dmg"
    assert install_path == tmp_path.resolve() / "Micro-Manager-nightly20261207"


def test_install_unknown_release(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(install_mod, "PLATFORM", "Windows")
    builds = [_index_entry(i) for i in ("20261207", "20261206")]
    with (
        patch("pymmcore_plus.install.urlopen", _index_urlopen(builds, [])),
        pytest.raises(typer.BadParameter, match="20261207, 20261206"),
    ):
        install(dest=tmp_path, release="20200101", log_msg=Mock())


def test_install_no_builds_falls_back_to_test_adapters(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(install_mod, "PLATFORM", "Darwin")
    monkeypatch.setattr(install_mod, "MACH", "arm64")
    requested: list[str] = []
    with (
        patch("pymmcore_plus.install.urlopen", _index_urlopen([], requested)),
        patch("pymmcore_plus.install._test_dev_install") as test_dev_install,
    ):
        install(dest=tmp_path, release="latest", log_msg=Mock())

    assert requested[0].endswith("/micro-manager/nightly/macos-arm64/index.json")
    test_dev_install.assert_called_once_with(dest=tmp_path, release="latest")


def test_download_base_url_override(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(install_mod, "PLATFORM", "Windows")
    monkeypatch.setenv("PYMM_DOWNLOAD_BASE_URL", "https://test.example.org/")
    builds = [_index_entry("20261207")]
    requested: list[str] = []
    with (
        patch("pymmcore_plus.install.urlopen", _index_urlopen(builds, requested)),
        patch("pymmcore_plus.install._download_url", wraps=_write_installer) as dl,
        patch("pymmcore_plus.install._win_install"),
    ):
        install(dest=tmp_path, release="latest", log_msg=Mock())

    assert requested == [
        "https://test.example.org/micro-manager/nightly/windows-x64/index.json"
    ]
    assert dl.call_args.kwargs["url"] == (
        "https://test.example.org/micro-manager/nightly/windows-x64/"
        "MMSetup-x64-nightly20261207.exe"
    )


def test_available_versions(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(install_mod, "PLATFORM", "Windows")
    builds = [_index_entry(i) for i in ("20261207", "20261206")]
    with patch("pymmcore_plus.install.urlopen", _index_urlopen(builds, [])):
        versions = install_mod.available_versions()
    assert list(versions) == ["20261207", "20261206"]
    assert versions["20261206"] == builds[1]["url"]


@pytest.mark.parametrize(
    ("overrides", "error"),
    [
        ({}, None),
        ({"md5": None}, None),
        ({"md5": INSTALLER_MD5.upper()}, None),
        ({"md5": "0" * 32}, "MD5"),
        ({"size": len(INSTALLER_BYTES) + 1}, "size"),
    ],
)
def test_verify_download(tmp_path: Path, overrides: dict, error: str | None) -> None:
    path = tmp_path / "installer.exe"
    path.write_bytes(INSTALLER_BYTES)
    entry = _index_entry("20261207")
    build = install_mod._NightlyBuild(
        id=entry["id"],
        date=entry["date"],
        filename=entry["filename"],
        url=entry["url"],
        size=overrides.get("size", entry["size"]),
        md5=overrides.get("md5", entry["md5"]),
    )
    if error is None:
        install_mod._verify_download(path, build)
    else:
        with pytest.raises(RuntimeError, match=error):
            install_mod._verify_download(path, build)


def test_mac_install_renames_folder(tmp_path: Path) -> None:
    volume = tmp_path / "vol"
    install_path = tmp_path / "dest" / "Micro-Manager-nightly20261207"

    def run(cmd: list[str], *args: Any, **kwargs: Any) -> Any:
        if cmd[:2] == ["hdiutil", "attach"]:
            src = volume / "Micro-Manager-2.0.3-20261207"
            src.mkdir(parents=True)
            (src / "ImageJ.app").touch()
            last_line = f"/dev/disk9s1\tApple_HFS\t{volume}"
            return subprocess.CompletedProcess(cmd, 0, last_line.encode(), b"")
        return subprocess.CompletedProcess(cmd, 0, b"", b"")

    with patch("subprocess.run", run):
        install_mod._mac_install(tmp_path / "x.dmg", install_path, Mock())

    assert (install_path / "ImageJ.app").exists()
    assert [p.name for p in install_path.parent.iterdir()] == [install_path.name]

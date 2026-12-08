from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import zipfile
from contextlib import contextmanager, nullcontext
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from platform import machine, system
from typing import TYPE_CHECKING, Protocol
from urllib.error import HTTPError
from urllib.request import urlopen, urlretrieve

import typer

from pymmcore_plus import _pymmcore
from pymmcore_plus._discovery import NIGHTLY_INSTALL_PREFIX
from pymmcore_plus._util import USER_DATA_MM_PATH

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator
    from contextlib import AbstractContextManager

    class _MsgLogger(Protocol):
        def __call__(self, text: str, color: str = "", emoji: str = "") -> None: ...


try:
    from rich import print as rich_print
    from rich import progress

    def _pretty_print(text: str, color: str = "", emoji: str = "") -> None:
        if emoji and not emoji.endswith(" "):
            emoji += " "
        if color and not color.startswith("["):
            color = f"[{color}]"
        rich_print(f"{emoji}{color}{text}")

    @contextmanager
    def _spinner(text: str, color: str = "bold blue") -> Iterator[None]:
        with progress.Progress(
            progress.SpinnerColumn(), progress.TextColumn(f"[{color}]{text}")
        ) as pbar:
            pbar.add_task(description=text, total=None)
            yield None

except ImportError:  # pragma: no cover
    progress = None  # type: ignore

    def _pretty_print(text: str, color: str = "", emoji: str = "") -> None:
        print(text)

    @contextmanager
    def _spinner(text: str, color: str = "") -> Iterator[None]:
        print(text)
        yield


PLATFORM = system()
MACH = machine()
DEFAULT_BASE_URL = "https://download.micro-manager.org"
TEST_ADAPTERS_REPO = "micro-manager/mm-test-adapters"
PYMMCORE_DIV = _pymmcore.version_info.device_interface

# Dates of release for each interface version.
# generally running `mmcore install -r <some_date>` will bring in devices with
# the NEW interface, introduced that day.
INTERFACES: dict[int, str] = {
    74: "20250815",
    73: "20250318",
    72: "20250318",
    71: "20221031",
    70: "20210219",
    69: "20180712",
    68: "20171107",
    67: "20160609",
    66: "20160608",
    65: "20150528",
    64: "20150515",
    63: "20150505",
    62: "20150501",
    61: "20140801",
    60: "20140618",
    59: "20140515",
    58: "20140514",
    57: "20140125",
    56: "20140120",
}


@dataclass(frozen=True)
class _NightlyBuild:
    id: str
    date: str
    filename: str
    url: str
    size: int
    md5: str | None


def _base_url() -> str:
    """Return the download server URL (scheme and host), without trailing slash."""
    return os.environ.get("PYMM_DOWNLOAD_BASE_URL", DEFAULT_BASE_URL).rstrip("/")


def _nightly_platform() -> str | None:
    """Return the download server's platform name for this machine, if supported."""
    if PLATFORM == "Darwin":
        return "macos-arm64" if MACH == "arm64" else "macos-x64"
    if PLATFORM == "Windows":
        return "windows-x64"
    return None


def _nightly_index_url(platform: str) -> str:
    return f"{_base_url()}/micro-manager/nightly/{platform}/index.json"


@cache
def _nightly_builds(platform: str) -> tuple[_NightlyBuild, ...]:
    """Return the nightly builds available for `platform`, newest first."""
    with urlopen(_nightly_index_url(platform)) as resp:
        entries = json.loads(resp.read().decode("utf-8"))["builds"]

    default_prefix = f"{DEFAULT_BASE_URL}/"
    prefix = f"{_base_url()}/"
    builds = []
    for entry in entries:
        url: str = entry["url"]
        if url.startswith(default_prefix):
            url = prefix + url.removeprefix(default_prefix)
        builds.append(
            _NightlyBuild(
                id=entry["id"],
                date=entry["date"],
                filename=entry["filename"],
                url=url,
                size=entry["size"],
                md5=entry.get("md5"),
            )
        )
    return tuple(builds)


def _verify_download(path: Path, build: _NightlyBuild) -> None:
    """Raise RuntimeError if `path` doesn't match the size and md5 of `build`."""
    size = path.stat().st_size
    if size != build.size:
        raise RuntimeError(
            f"Downloaded {build.filename} has size {size} bytes; "
            f"expected {build.size} bytes"
        )
    if build.md5 is not None:
        md5 = hashlib.md5(usedforsecurity=False)
        with open(path, "rb") as f:
            while chunk := f.read(1 << 20):
                md5.update(chunk)
        if md5.hexdigest() != build.md5.lower():
            raise RuntimeError(
                f"Downloaded {build.filename} has MD5 {md5.hexdigest()}; "
                f"expected {build.md5}"
            )


def _get_spinner(log_msg: _MsgLogger) -> Callable[[str], AbstractContextManager]:
    if log_msg is _pretty_print:
        spinner = _spinner
    else:

        @contextmanager
        def spinner(text: str, color: str = "") -> Iterator[None]:
            log_msg(text)
            yield

    return spinner


def _win_install(exe: Path, dest: Path, log_msg: _MsgLogger) -> None:
    spinner = _get_spinner(log_msg)
    cmd = [str(exe), "/SILENT", "/SUPPRESSMSGBOXES", "/NORESTART", f"/DIR={dest}"]
    with spinner("Installing ..."):
        subprocess.run(cmd, check=True)


def _mac_install(dmg: Path, install_path: Path, log_msg: _MsgLogger) -> None:
    """Install the Micro-Manager folder in `dmg` as `install_path`."""
    # with progress bar, mount dmg
    spinner = _get_spinner(log_msg)
    with spinner(f"Mounting {dmg.name} ..."):
        proc = subprocess.run(
            ["hdiutil", "attach", "-nobrowse", str(dmg)],
            capture_output=True,
        )
        if proc.returncode != 0:  # pragma: no cover
            log_msg(
                f"\nError mounting {dmg.name}:\n{proc.stderr.decode()}",
                "bold red",
            )
            sys.exit(1)

    # get mount point
    disk_id, *_, volume = proc.stdout.splitlines()[-1].decode().split("\t")

    try:
        # with progress bar, mount dmg
        with spinner(f"Installing to {str(install_path)!r} ..."):
            try:
                src = next(Path(volume).glob("Micro-Manager*"))
            except StopIteration:  # pragma: no cover
                log_msg(
                    "\nError: Could not find Micro-Manager in dmg.\n"
                    "Please report this at https://github.com/pymmcore-plus/"
                    "pymmcore-plus/issues/new",
                    "bold red",
                )
                sys.exit(1)
            shutil.copytree(src, install_path, dirs_exist_ok=True)
    finally:
        subprocess.run(
            ["hdiutil", "detach", disk_id.strip()], check=True, capture_output=True
        )

    log_msg("Fixing macOS permissions ...", "bold blue")
    # fix gatekeeper ... may require password?  But better if sudo not needed.
    cmd = ["xattr", "-r", "-d", "com.apple.quarantine", str(install_path)]
    subprocess.run(cmd)

    # # fix path randomization by temporarily copying elsewhere and back
    with tempfile.TemporaryDirectory() as tmpdir:
        _tmp = Path(tmpdir)
        os.rename(install_path / "ImageJ.app", _tmp / "ImageJ.app")
        os.rename(_tmp / "ImageJ.app", install_path / "ImageJ.app")


@cache
def available_versions() -> dict[str, str]:
    """Return a map of version -> url available for download, newest first.

    Returns a dict like:
    {
        '20261207': 'https://download.micro-manager.org/micro-manager/nightly/macos-x64/Micro-Manager-x64-nightly20261207.dmg',
        '20261206': 'https://download.micro-manager.org/micro-manager/nightly/macos-x64/Micro-Manager-x64-nightly20261206.dmg',
        '20261205': 'https://download.micro-manager.org/micro-manager/nightly/macos-x64/Micro-Manager-x64-nightly20261205.dmg',
    }
    """
    if (platform := _nightly_platform()) is None:
        return {}
    return {b.id: b.url for b in _nightly_builds(platform)}


@cache
def _available_test_adapter_releases() -> dict[str, str]:
    """Get available releases from GitHub mm-test-adapters repository.

    Returns a dict like:
    {
        '20250825': '74.20250825',
        ...
    }
    """
    github_api_url = f"https://api.github.com/repos/{TEST_ADAPTERS_REPO}/releases"

    try:
        with urlopen(github_api_url) as resp:
            releases = json.loads(resp.read().decode("utf-8"))
        tag_names = [release["tag_name"] for release in releases]
    except OSError as e:
        # The GitHub API may be rate-limited or blocked (e.g. behind a proxy),
        # but the git protocol often still works: fall back to listing tags.
        try:
            tag_names = _git_ls_remote_tags(f"https://github.com/{TEST_ADAPTERS_REPO}")
        except (OSError, subprocess.CalledProcessError):
            raise e from None
        finally:
            # HTTPError wraps an open response body; close it so it isn't
            # left for the garbage collector (ResourceWarning).
            if isinstance(e, HTTPError):
                e.close()

    release_map: dict[str, str] = {}
    for tag_name in tag_names:  # e.g., "74.20250825"
        if "." in tag_name:
            _, date_part = tag_name.split(".", 1)  # Extract YYYYMMDD part
            if date_part not in release_map or tag_name > release_map[date_part]:
                release_map[date_part] = tag_name

    return release_map


def _git_ls_remote_tags(url: str) -> list[str]:
    """Return tag names of the remote git repository at `url`."""
    out = subprocess.run(
        ["git", "ls-remote", "--tags", "--refs", url],
        capture_output=True,
        text=True,
        check=True,
        timeout=60,
    ).stdout
    return [line.rsplit("refs/tags/", 1)[-1] for line in out.splitlines() if line]


def _get_platform_arch_string() -> str:
    """Get platform and architecture string for GitHub releases."""
    if PLATFORM == "Darwin":
        arch = "ARM64" if MACH == "arm64" else "X64"
        return f"macOS-{arch}"
    elif PLATFORM == "Windows":
        return "Windows-X64"
    elif PLATFORM == "Linux":
        return "Linux-X64"
    else:  # pragma: no cover
        raise ValueError(f"Unsupported platform: {PLATFORM}")


def _test_dev_install(
    dest: Path | str = USER_DATA_MM_PATH,
    release: str = "latest",
) -> None:
    """Install just the test devices into dest.

    From https://github.com/micro-manager/mm-test-adapters/releases/latest
    (Releases on github are versioned as: DIV.YYYYMMDD)

    If release is `latest-compatible`, it will install the latest compatible version
    of the test devices for the current device interface version.

    Parameters
    ----------
    dest : Path | str, optional
        Where to install Micro-Manager, by default will install to a pymmcore-plus
        folder in the user's data directory: `appdirs.user_data_dir()`.
    release : str, optional
        Which release to install, by default "latest-compatible". Should be a date
        in the form YYYYMMDD, "latest" to install the latest nightly release, or
        "latest-compatible" to install the latest nightly release that is
        compatible with the device interface version of the current pymmcore version.
    """
    dest = Path(dest).expanduser().resolve()
    dest.mkdir(parents=True, exist_ok=True)

    # Get available GitHub releases
    if not (github_releases := _available_test_adapter_releases()):  # pragma: no cover
        raise ValueError("No test device releases found on GitHub")

    # Build download URL
    filename = f"mm-test-adapters-{_get_platform_arch_string()}.zip"
    base_url = f"https://github.com/{TEST_ADAPTERS_REPO}/releases"
    if release == "latest-compatible":
        # Find the latest release compatible with the current device interface
        # this is easier with test devices because their version starts with the DIV
        available = sorted(github_releases.values(), reverse=True)
        for version in available:
            if version.startswith(f"{PYMMCORE_DIV}."):
                # Found a compatible version
                download_url = f"{base_url}/download/{version}/{filename}"
                tag_name = version
                break
        else:  # pragma: no cover
            raise ValueError(
                f"No compatible releases found for device interface {PYMMCORE_DIV}.  "
                f"Found: {available}"
            )
    elif release == "latest":
        download_url = f"{base_url}/latest/download/{filename}"
        tag_name = sorted(github_releases.values(), reverse=True)[0]
    else:
        if release not in github_releases:
            _available = ", ".join(sorted(github_releases.keys(), reverse=True))
            raise ValueError(
                f"Release {release!r} not found. Available releases: {_available}"
            )
        tag_name = github_releases[release]
        download_url = f"{base_url}/download/{tag_name}/{filename}"

    _dest = dest / f"Micro-Manager-{tag_name}"
    with tempfile.TemporaryDirectory() as tmpdir:
        # Download the zip file
        zip_path = Path(tmpdir) / filename
        _download_url(
            url=download_url, output_path=zip_path, show_progress=progress is not None
        )

        # Extract the zip file
        with zipfile.ZipFile(zip_path, "r") as zip_ref:
            zip_ref.extractall(_dest)

        # On macOS, remove quarantine attribute
        if PLATFORM == "Darwin":
            cmd = ["xattr", "-r", "-d", "com.apple.quarantine", str(_dest)]
            subprocess.run(cmd, check=False)  # Don't fail if xattr fails


def _download_url(url: str, output_path: Path, show_progress: bool = True) -> None:
    """Download `url` to `output_path` with a nice progress bar."""
    if show_progress and progress is not None:
        pbar = progress.Progress(
            progress.BarColumn(bar_width=None),
            "[progress.percentage]{task.percentage:>3.1f}%",
            "•",
            progress.DownloadColumn(),
        )
        task_id = pbar.add_task("Download..", filename=output_path.name, start=False)

        def hook(count: float, block_size: float, total_size: float) -> None:
            pbar.update(task_id, total=int(total_size))
            pbar.start_task(task_id)
            pbar.update(task_id, advance=block_size)

    else:
        pbar = nullcontext()  # type: ignore

        def hook(count: float, block_size: float, total_size: float) -> None: ...

    with pbar:
        urlretrieve(url=url, filename=output_path, reporthook=hook)


def install(
    dest: Path | str = USER_DATA_MM_PATH,
    release: str = "latest-compatible",
    log_msg: _MsgLogger = _pretty_print,
    test_adapters: bool = False,
) -> None:
    """Install Micro-Manager to `dest`.

    Parameters
    ----------
    dest : Path | str, optional
        Where to install Micro-Manager, by default will install to a pymmcore-plus
        folder in the user's data directory: `appdirs.user_data_dir()`.
    release : str, optional
        Which release to install, by default "latest-compatible". Should be a date
        in the form YYYYMMDD, "latest" to install the latest nightly release, or
        "latest-compatible" to install the latest nightly release that is
        compatible with the device interface version of the current pymmcore
        version.
    log_msg : _MsgLogger, optional
        Callback to log messages, must have signature:
        `def logger(text: str, color: str = "", emoji: str = ""): ...`
        May ignore color and emoji.
    test_adapters : bool, optional
        Whether to install test adapters, by default False.
    """
    if test_adapters:
        _test_dev_install(dest=dest, release=release)
        return

    if (platform := _nightly_platform()) is None:
        log_msg(
            f"Unsupported platform/architecture for nightly build: {PLATFORM}/{MACH}\n"
            "   (Downloading just test adapters) ...",
            "bold magenta",
            ":exclamation:",
        )
        _test_dev_install(dest=dest, release=release)
        return

    if not (builds := _nightly_builds(platform)):
        log_msg(
            f"No Micro-Manager nightly builds available for {platform}\n"
            "   (Downloading just test adapters) ...",
            "bold magenta",
            ":exclamation:",
        )
        _test_dev_install(dest=dest, release=release)
        return

    if release == "latest-compatible":
        # date when the device interface version FOLLOWING the version that this
        # pymmcore supports was released.
        next_div_date = INTERFACES.get(PYMMCORE_DIV + 1, None)

        # if div is equal to the greatest known interface version, use latest
        if PYMMCORE_DIV == max(INTERFACES.keys()) or next_div_date is None:
            release = "latest"
        else:  # pragma: no cover
            # otherwise, find the newest build dated before the next_div date.
            release = max(
                (b.id for b in builds if b.id < next_div_date),
                default="unavailable",
            )
            if release == "unavailable":
                # fallback to latest if no compatible versions found
                raise ValueError(
                    "Unable to find a compatible release for device interface"
                    f"{PYMMCORE_DIV} at {_nightly_index_url(platform)} "
                )

    if release == "latest":
        build = builds[0]
    else:
        try:
            build = next(b for b in builds if b.id == release)
        except StopIteration:
            n = 15
            avail = ", ".join(b.id for b in builds[:n]) + " ..."
            raise typer.BadParameter(
                f"Release {release!r} not found. Last {n} releases:\n{avail}"
            ) from None

    with tempfile.TemporaryDirectory() as tmpdir:
        installer = Path(tmpdir) / build.filename
        log_msg(f"Downloading {build.url} ...", "bold blue")
        show_progress = log_msg is _pretty_print
        _download_url(url=build.url, output_path=installer, show_progress=show_progress)
        _verify_download(installer, build)

        dest = Path(dest).expanduser().resolve()
        install_path = dest / f"{NIGHTLY_INSTALL_PREFIX}{build.id}"
        if PLATFORM == "Darwin":
            _mac_install(installer, install_path, log_msg)
        elif PLATFORM == "Windows":
            _win_install(installer, install_path, log_msg)

    log_msg(f"Installed to {str(install_path)!r}", "bold green", ":sparkles:")


if __name__ == "__main__":
    install()

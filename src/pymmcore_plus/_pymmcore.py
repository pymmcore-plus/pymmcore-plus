"""Internal module to choose between pymmcore and pymmcore-nano."""

import re
from importlib.util import find_spec
from typing import Literal, NamedTuple

BACKEND: Literal["pymmcore", "pymmcore-nano"]

# pymmcore >=12.5.1.75.1 is built with nanobind (it *is* pymmcore-nano), and
# declares that with `BINDING`.  Prefer it over `pymmcore_nano`, which is
# becoming a deprecated shim that re-exports pymmcore.
try:
    import pymmcore

    _NANOBIND_PYMMCORE = getattr(pymmcore, "BINDING", "swig") == "nanobind"
except ImportError:
    _NANOBIND_PYMMCORE = False

if not _NANOBIND_PYMMCORE and find_spec("pymmcore_nano") is not None:
    from pymmcore_nano import *  # noqa F403
    from pymmcore_nano import __version__ as __version__

    BACKEND = "pymmcore-nano"
else:
    from pymmcore import *  # noqa F403
    from pymmcore import __version__ as __version__

    BACKEND = "pymmcore"

# True if the bindings were built with nanobind
NANO = _NANOBIND_PYMMCORE or BACKEND == "pymmcore-nano"


class VersionInfo(NamedTuple):
    """Version info for the backend."""

    major: int
    minor: int
    micro: int
    device_interface: int
    build: int = 0


# pass no more than 5 parts to VersionInfo
numbers = re.findall(r"\d+", __version__)[:5]
version_info = VersionInfo(*(int(i) for i in numbers))

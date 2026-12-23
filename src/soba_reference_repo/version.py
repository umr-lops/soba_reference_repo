"""The version of this library recorded in the files and documents it writes."""

from __future__ import annotations

import functools
import subprocess
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

# Seconds given to ``git describe``. Its --dirty check reads the whole working tree, which can take
# several seconds on a loaded network file system.
GIT_TIMEOUT = 60


@functools.cache
def library_version() -> str:
    """Record a checkout revision or an installed distribution version.

    Computed once per process, so that every file and document of a run records the same value.
    """
    repository = Path(__file__).resolve().parents[2]
    try:
        described = subprocess.run(
            ["git", "-C", str(repository), "describe", "--tags", "--always", "--dirty"],
            capture_output=True, text=True, timeout=GIT_TIMEOUT, check=False,
        )
        if described.returncode == 0 and described.stdout.strip():
            return f"commit {described.stdout.strip()}"
    except (OSError, subprocess.SubprocessError):  # git missing, or too slow (TimeoutExpired)
        pass
    try:
        return f"version {version('soba_reference_repo')}"
    except PackageNotFoundError:
        return "unknown"

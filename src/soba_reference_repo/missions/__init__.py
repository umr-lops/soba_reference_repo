"""The SAR missions of the SOBA datasets, and what the pipeline needs to know of each.

Each mission is one ``Mission`` in its own module (``sentinel1.py``, ``rcm.py``). The stages ask
this registry rather than carrying their own patterns:

- ``of_unit("RCM2")``, ``of_mode("SC50M")``, ``of_recipe_mode("RCM")``, ``of_file(name)``: the
  mission of a satellite, a file-name mode, a curation recipe mode, a file (None if none);
- ``UNIT_RE`` and ``MODE_RE``: any satellite and any mode of any mission, as groups to put inside
  a file-name pattern.

A new mission is a module here, added to ``MISSIONS``, with its patterns in ``spec.py``; its rows
are a ``coalign`` mode class, its point documents a ``Platform`` of ``reports.grd_catalogue``.
"""

from __future__ import annotations

import re
from pathlib import Path

from soba_reference_repo.missions.base import Mission
from soba_reference_repo.missions.rcm import RCM
from soba_reference_repo.missions.sentinel1 import SENTINEL1

MISSIONS = (SENTINEL1, RCM)
UNIT_RE = re.compile("(?:" + "|".join(m.unit_re.pattern for m in MISSIONS) + ")")
MODE_RE = re.compile("(?:" + "|".join(m.mode_re.pattern for m in MISSIONS) + ")")
POINT_MODE_RE = re.compile("(?:" + "|".join(m.point_mode_re.pattern for m in MISSIONS) + ")")

__all__ = ["MISSIONS", "MODE_RE", "Mission", "POINT_MODE_RE", "RCM", "SENTINEL1", "UNIT_RE",
           "get", "of_file", "of_mode", "of_recipe_mode", "of_unit"]


def get(name: str) -> Mission:
    """The mission called ``name`` (``"S1"``, ``"RCM"``)."""
    for mission in MISSIONS:
        if mission.name == name:
            return mission
    raise KeyError(f"unknown mission {name!r}; known: {[m.name for m in MISSIONS]}")


def of_unit(unit) -> Mission | None:
    """The mission of a satellite (``S1A``, ``RCM2``)."""
    return next((m for m in MISSIONS if m.is_unit(unit)), None)


def of_mode(mode) -> Mission | None:
    """The mission of a file-name ``<mode>`` (``WV``, ``IW``, ``SC50M``)."""
    return next((m for m in MISSIONS if m.is_mode(mode)), None)


def of_recipe_mode(mode) -> Mission | None:
    """The mission of a curation recipe ``mode``: a file-name mode or a mission's ``any_mode``."""
    return of_mode(mode) or next((m for m in MISSIONS if m.any_mode == mode), None)


def of_file(path) -> Mission | None:
    """The mission of a SOBA file, from the satellite that starts its name."""
    return of_unit(Path(path).name.split("_", 1)[0])

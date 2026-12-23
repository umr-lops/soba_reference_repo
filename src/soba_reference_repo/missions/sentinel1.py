"""Sentinel-1: units S1A..S1D; WV imagettes, and IW (EW, SM) GRD scenes."""

from __future__ import annotations

import re

from soba_reference_repo import spec
from soba_reference_repo.missions.base import Mission

SENTINEL1 = Mission(
    name="S1",
    title="Sentinel-1",
    unit_re=spec.S1_MISSION_RE,
    units="S1A..S1D",
    mode_re=re.compile("(?:" + "|".join(spec.CATALOGUE_COLUMNS) + ")"),   # WV, IW, EW, SM
    modes="WV, IW, EW, SM",
    point_mode_re=re.compile("IW"),
    point_report="soba_reference_repo.reports.grd_catalogue:S1_IW",
    matchup_folder="s1",
    colors={"S1A": "#0072B2", "S1B": "#E69F00", "S1C": "#009E73", "S1D": "#CC79A7"},
)

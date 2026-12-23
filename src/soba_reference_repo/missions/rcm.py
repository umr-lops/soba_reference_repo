"""RCM (RADARSAT Constellation Mission): units RCM1..RCM3; one mode per beam family (draft spec)."""

from __future__ import annotations

from soba_reference_repo import spec
from soba_reference_repo.missions.base import Mission

RCM = Mission(
    name="RCM",
    title="RCM",
    unit_re=spec.RCM_MISSION_RE,
    units="RCM1..RCM3",
    mode_re=spec.RCM_SAR_MODE_RE,
    modes="a beam family (SC50M, SCLN, 3M...)",
    point_mode_re=spec.RCM_SAR_MODE_RE,
    point_report="soba_reference_repo.reports.rcm_catalogue:RCM",
    matchup_folder="rcm",
    any_mode="RCM",
    empty_columns=spec.RCM_EMPTY_COLUMNS,
    beam_family=spec.rcm_beam_family,
    colors={"RCM1": "#56B4E9", "RCM2": "#D55E00", "RCM3": "#F0E442"},
)

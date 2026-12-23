"""What the pipeline needs to know of one SAR mission."""

from __future__ import annotations

import importlib
import re
from collections.abc import Callable
from dataclasses import dataclass, field


@dataclass(frozen=True, eq=False)
class Mission:
    """One SAR mission: everything the stages ask about it, declared once.

    The patterns are regex groups, so their ``.pattern`` can go inside a file-name pattern.
    """

    name: str                     # "S1", "RCM"
    title: str                    # "Sentinel-1", for messages and documents
    unit_re: re.Pattern           # <S1X> of its file names: one satellite (S1A, RCM2...)
    units: str                    # the same, for messages: "S1A..S1D"
    mode_re: re.Pattern           # <mode> of its file names (WV, IW... or an RCM beam family)
    modes: str                    # the same, for messages
    # The modes whose rows are one reference point and one GRD product: curated batch by batch,
    # described by ``reports.grd_catalogue`` with the Platform ``point_report`` names.
    point_mode_re: re.Pattern
    point_report: str             # "module:attribute" of that grd_catalogue.Platform
    matchup_folder: str           # its folder under the soba_matchups root: "s1", "rcm"
    any_mode: str | None = None   # a curation recipe ``mode`` that takes all its point modes
    empty_columns: tuple = ()     # catalogue columns it never fills (no such product)
    beam_family: Callable[[str], str] | None = None  # <mode> of a row's sar_beam, if per beam
    colors: dict = field(default_factory=dict)       # unit -> figure color

    def is_unit(self, unit) -> bool:
        return isinstance(unit, str) and self.unit_re.fullmatch(unit) is not None

    def is_mode(self, mode) -> bool:
        """Whether ``mode`` is a <mode> of its file names."""
        return isinstance(mode, str) and self.mode_re.fullmatch(mode) is not None

    def is_point_mode(self, mode) -> bool:
        """Whether a recipe ``mode`` is one (or, ``any_mode``, all) of its point modes."""
        return isinstance(mode, str) and (
            self.point_mode_re.fullmatch(mode) is not None
            or (self.any_mode is not None and mode == self.any_mode))

    def report_platform(self):
        """The ``reports.grd_catalogue.Platform`` of its point modes (imported on demand)."""
        module, attribute = self.point_report.split(":")
        return getattr(importlib.import_module(module), attribute)

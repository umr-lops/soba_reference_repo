"""RCM (RADARSAT Constellation Mission) specifics of the co-aligned catalogues.

A row is one reference point matched with one RCM **GRD** scene, as in the IW catalogues
(``iw.py``): the reference products, the point fields, the columns, the checks and the ancillary
sources are the IW ones; this module changes what is specific to RCM.

- **Layout.** The matchups are ``<stac_root>/<collection>/<YYYY-MM-DD>/grd/<beam>/``, one folder
  per beam mnemonic (``sc50md``, ``sclna``, ``3m32``, ``16mcp9``...); most hold no Item.
- **Mode = beam family.** As Sentinel-1 has IW or WV, an RCM build is one **beam family**
  (``SC50M``, ``SCLN``, ``3M``, ``16MCP``...), the recipe's ``sar_mode``: it reads the beams of
  that family only (``spec.rcm_beam_patterns``), and it is the ``<mode>`` of the file names and
  the ``sar_mode`` attribute. The beam itself is the ``sar_beam`` column.
- **Satellite.** ``rcm-1`` -> ``RCM1`` (``sar_missions`` of the recipe). The naming is provisional
  until the SOBA parquet specification covers RCM.
- **Polarization.** Only the four spec codes exist: ``HH+HV`` -> ``DH``, ``VV+VH`` -> ``DV``,
  ``HH`` -> ``SH``, ``VV`` -> ``SV``. Any other combination (``HH+VV``, compact ``CH+CV``, ``HV``)
  is skipped and counted (``skipped_polarization``).
- **SAR identity.** ``sar_safe_grd`` is the product name (RCM has no ``.SAFE`` suffix);
  ``sar_time`` is the Item ``start_datetime`` (the product name carries a rounded time). RCM has
  no OCN or SLC product: ``sar_*_ocn`` and ``sar_*_slc`` stay empty. ``sar_path_grd`` is looked up
  in the RCM archives (``<root>/rcm-N/<beam>/<year>/<doy>/<product>``), empty when not found.
- **Incidence band.** The IW swath band does not apply to RCM beams: ``sar_incidence_out_of_band``
  is empty.
"""

from __future__ import annotations

import json
import re
from collections import Counter
from pathlib import Path

import pyarrow as pa

from soba_reference_repo import spec
from soba_reference_repo.coalign.iw import (
    ANCILLARY, BOOLEANS, INTEGERS, STRINGS, TIMES, IW, columns, reference_for,
)
from soba_reference_repo.coalign.rows import KEY_DECIMALS, as_flag, as_float, stac_time
from soba_reference_repo.coalign.stac import find_beam_days

# sarmatchup:polarization -> file-name polarization. Only the spec codes: no HH+VV, no compact.
POLARIZATION = {frozenset({"HH", "HV"}): "DH", frozenset({"VV", "VH"}): "DV",
                frozenset({"HH"}): "SH", frozenset({"VV"}): "SV"}
# Columns beyond the IW ones.
EXTRA = ("sar_beam", "sar_angles_extrapolated")
PLATFORM_RE = re.compile(r"rcm-(\d)")  # sarmatchup:sar_platform


def satellite_of(platform: str) -> str:
    """``rcm-1`` -> ``RCM1``."""
    found = PLATFORM_RE.fullmatch(platform)
    if not found:
        raise ValueError(f"unexpected RCM platform {platform!r} (expected rcm-<n>)")
    return f"RCM{found.group(1)}"


def polarization_of(value: str | None) -> str | None:
    """File-name polarization of a ``sarmatchup:polarization`` (``HH+HV``), None if no spec code."""
    return POLARIZATION.get(frozenset((value or "").upper().split("+")))


beam_family = spec.rcm_beam_family  # the rule of the file names lives in the spec module


class Archives:
    """Where RCM products are looked for; a product found nowhere gives an empty path.

    Layout of the CSA provider tree: ``<root>/rcm-<n>/<beam>/<year>/<doy>/<product>``.
    """

    def __init__(self, roots=()):
        self.roots = [Path(p) for p in roots]
        self.found = Counter()

    def path(self, product: str | None, platform: str, beam: str, time) -> str | None:
        if not product:
            return None
        for root in self.roots:
            candidate = root / platform / beam.lower() / time.strftime("%Y/%j") / product
            if candidate.is_dir():
                self.found["GRD"] += 1
                return str(candidate)
        return None


def item_rows(item: dict, reference, archives: Archives) -> tuple:
    """(rows, skipped) for one RCM GRD Item (``reference``: an ``iw.IWReference``)."""
    props = item["properties"]
    if props["sarmatchup:sar_product_type"] != "GRD":
        return [], "product_type"
    polarization = polarization_of(props.get("sarmatchup:polarization"))
    if polarization is None:
        return [], "polarization"
    grd = props["sarmatchup:sar_safe"]
    platform = props["sarmatchup:sar_platform"]
    beam = props["sarmatchup:sar_instrument_mode"]
    sar_time = stac_time(props["start_datetime"]).replace(microsecond=0)
    base = {
        "sar_time": sar_time, "sar_safe_grd": grd, "sar_safe_ocn": None, "sar_safe_slc": None,
        "sar_path_grd": archives.path(grd, platform, beam, sar_time),
        "sar_path_ocn": None, "sar_path_slc": None,
        "sar_orbit_direction": props.get("sarmatchup:sar_orbit_direction"),
        "sar_beam": beam,
        "_satellite": satellite_of(platform), "_polarization": polarization,
    }
    rows = []
    for group in props["sarmatchup:matchups"]:
        for p in group["points"]:
            lon, lat = p["ref_lon"], p["ref_lat"]
            row = {
                **base,
                "primary_key": f"{grd}_{lon:.{KEY_DECIMALS}f}_{lat:.{KEY_DECIMALS}f}",
                "sar_incidence_angle": as_float(p.get("sar_incidence_angle")),
                "sar_elevation_angle": as_float(p.get("sar_elevation_angle")),
                "sar_ground_heading": as_float(p.get("sar_ground_heading")),
                "sar_ground_heading_uncertainty": as_float(p.get("sar_ground_heading_uncertainty")),
                "sar_incidence_angle_uncertainty": as_float(
                    p.get("sar_incidence_angle_uncertainty")),
                "sar_elevation_angle_uncertainty": as_float(
                    p.get("sar_elevation_angle_uncertainty")),
                "sar_angles_coarse": (None if p.get("sar_angles_coarse") is None
                                      else bool(p["sar_angles_coarse"])),
                "sar_angles_extrapolated": (None if p.get("sar_angles_extrapolated") is None
                                            else bool(p["sar_angles_extrapolated"])),
                "sar_incidence_out_of_band": None,
                "sar_distance_to_along_track_edge": as_float(
                    p.get("sar_distance_to_along_track_edge")),
                "sar_distance_to_cross_track_edge": as_float(
                    p.get("sar_distance_to_cross_track_edge")),
                "ref_lon": float(lon), "ref_lat": float(lat),
                "ref_time": stac_time(p["ref_time_utc"]).replace(microsecond=0),
                "ref_time_delta_min": as_float(p.get("delta_diff_time_minutes")),
                "ref_id": group["reference_file"], "ref_source": group["reference_source"],
                "ref_distance_to_coast": as_float(p.get("sar_distance_to_coast")),
                "ref_flag": as_flag(p.get(reference.flag)) if reference.flag else None,
            }
            for column, field in reference.params:
                row[column] = as_float(p.get(field))
            for field in reference.extras:
                row[field] = (as_flag if field in INTEGERS else as_float)(p.get(field))
            rows.append(row)
    return rows, ""


class RCM(IW):
    """RCM GRD scenes of one beam family: the IW columns plus the beam, without OCN / SLC twins."""

    def __init__(self, family, archives=None):
        if not spec.is_rcm_mode(family):
            raise ValueError(f"{family!r} is not an RCM beam family (SC50M, SCLN, 3M...)")
        super().__init__(matcher=None, archives=archives or Archives())
        self.name = family                           # <mode> of the file names, sar_mode attribute
        self.beams = spec.rcm_beam_patterns(family)

    def schema(self, param_names, ancillary):
        strings, booleans = STRINGS | {"sar_beam"}, BOOLEANS | {"sar_angles_extrapolated"}

        def kind(name):
            if name in strings:
                return pa.string()
            if name in TIMES:
                return pa.timestamp("us")
            if name in booleans:
                return pa.bool_()
            return pa.int64() if name in INTEGERS else pa.float64()

        names = [*columns(param_names, self.extras or (), ancillary), *EXTRA]
        return pa.schema([(name, kind(name)) for name in names])

    def attributes(self, sources):
        filled = {c for source in sources for c in source.columns}
        return {
            "ancillary columns not filled": ", ".join(c for c in ANCILLARY if c not in filled),
            "triplets": "not applicable (RCM has GRD products only)",
            "rcm beams": ", ".join(self.beams),
        }

    def rows(self, product_dirs, start, end, counts, satellites=None):
        for collection in product_dirs:
            for beam, run in find_beam_days(collection, start, end, self.beams):
                paths = sorted((run / "items").glob("*.json"))
                if not paths:
                    continue
                label = json.loads((run / "manifest.json").read_text())["reference_product"]
                reference, product = reference_for(label)
                if self.extras is None:
                    self.extras = reference.extras
                elif self.extras != reference.extras:
                    # The schema (extra columns) is per build: one reference kind per recipe.
                    raise ValueError(f"{label} mixed with another reference kind in one build; "
                                     "run one recipe per reference product")
                names = [column for column, _ in reference.params]
                self.tally["beam_days"] += 1
                for path in paths:
                    counts["items"] += 1
                    rows, skipped = item_rows(json.loads(path.read_text()), reference,
                                              self.archives)
                    if skipped:
                        counts[f"skipped_{skipped}"] += 1
                        continue
                    if satellites and rows and rows[0]["_satellite"] not in satellites:
                        continue
                    for row in rows:
                        yield (row["_satellite"], row["_polarization"], product), names, row

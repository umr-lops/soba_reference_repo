"""IW specifics of the co-aligned catalogues (spec 1.5.0, IW section).

A row is one reference point matched with one IW **GRD** scene (``primary_key`` = GRD SAFE name +
ref_lon + ref_lat). The GRD matchups are read from ``<stac_root>/<collection>/<YYYY-MM-DD>/grd/iw``
(``collection`` e.g. ``swot/d2``, ``alti/cci``, ``s1/scat/hscat_hy-2b_25km``). The OCN and SLC
twins of each GRD (same acquisition, slice times differing by a second or so) are found in the
CDSE daily metadata Parquets with cdsodatacli (``match_s1_prodtypes`` parquet backend: same
platform, orbit, datatake and polarisation, closest start time within 8 s); without a matcher
their columns stay empty.

The datasets need SAR metadata only: a ``sar_path_*`` column is empty (null) when the SAFE is not
on the configured archives. The spec ancillary columns without a reader (or not asked for in the
recipe) are written empty and named in the ``ancillary columns not filled`` global attribute, so
a catalogue can be built and checked before every source is ready. The writer, file naming and
ancillary readers are shared (``catalogue.py``, ``ancillary``).
"""

from __future__ import annotations

import json
import logging
import re
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import pyarrow as pa

from soba_reference_repo.coalign.catalogue import Mode
from soba_reference_repo.coalign.rows import KEY_DECIMALS, as_flag, as_float, stac_time
from soba_reference_repo.coalign.sar import PLATFORM
from soba_reference_repo.coalign.stac import find_days

SAR_MODE = "IW"
# File-name polarization (spec 1.1) from the two polarization letters of a SAFE name. A product
# holding one channel of a dual-polarization acquisition (HH, VV) is filed with the single ones.
POLARIZATION = {"SV": "SV", "SH": "SH", "DV": "DV", "DH": "DH", "VV": "SV", "HH": "SH",
                "HV": "HV", "VH": "VH"}


@dataclass(frozen=True)
class IWReference:
    """How one soba_matchups reference product maps onto the IW catalogue."""

    params: tuple  # ((catalogue column, STAC point field), ...): the reference parameters
    flag: str | None  # STAC point field copied to ref_flag
    extras: tuple  # STAC point fields kept as they are (quality, ice, rain flags ...)
    name: str | None = None  # <refproductname>; None: the label with "-" (SWOT, release kept)


SWOT = IWReference(
    params=(("swh_swot", "swh_karin"), ("windspeed_swot", "wind_speed_karin"),
            ("windspeed_2_swot", "wind_speed_karin_2")),
    flag="swh_karin_qual",
    extras=("swh_karin_uncert", "wind_speed_karin_qual", "wind_speed_karin_2_qual",
            "dynamic_ice_flag", "rain_flag"),
)
# Altimeters: same names as the WV catalogues of this library (products.py).
CCI_ALTI = IWReference(
    params=(("swh_alti", "swh"),),
    flag="swh_quality_level",
    extras=("swh_adjusted", "swh_denoised", "swh_uncertainty", "swh_rejection_flags",
            "sea_ice_fraction"),
    name="CCI-SEA-STATE-ALTI-L2-V5",
)
C3S_ALTI = IWReference(  # the CCI fields, without swh_uncertainty
    params=(("swh_alti", "swh"),),
    flag="swh_quality_level",
    extras=("swh_adjusted", "swh_denoised", "swh_rejection_flags", "sea_ice_fraction"),
    name="C3S-WAVE-L2P-INTERIM",
)
CMEMS_ALTI = IWReference(
    params=(("swh_alti", "VAVH"),),
    flag=None,
    extras=("VAVH_UNFILTERED", "WIND_SPEED"),
    name="CMEMS-WAV-L3-ALTI-TAC",
)
# KNMI L2B scatterometers (HSCAT HY-2B/C/D, ASCAT MetOp-A/B/C): wind speed and the direction the
# wind blows to, as in the WV catalogues (products.py); ref_flag = KNMI wvc quality_flag (bit
# field, 2048 = small wind). The KNMI ice probability is kept for the curation.
def _scat(name: str) -> IWReference:
    return IWReference(params=(("windspeed_scat", "wind_speed"),
                               ("winddirection_scat", "wind_direction_to")),
                       flag="quality_flag", extras=("ice_probability",), name=name)


HSCAT_25 = _scat("KNMI-HSCAT-HY2-25km")
ASCAT_12P5, ASCAT_25, ASCAT_5P7 = (_scat("KNMI-ASCAT-METOP-12.5km"), _scat("KNMI-ASCAT-METOP-25KM"),
                                   _scat("KNMI-ASCAT-METOP-5.7KM"))
SCAT = {
    **{f"KNMI_HSCAT_HY2{p}_25KM": HSCAT_25 for p in "BCD"},
    **{f"KNMI_ASCAT_METOP{p}_12P5KM": ASCAT_12P5 for p in "ABC"},
    **{f"KNMI_ASCAT_METOP{p}_25KM": ASCAT_25 for p in "AB"},
    "KNMI_ASCAT_METOPB_5P7KM": ASCAT_5P7,
}
# label -> mapping; a label ending with "_" is a prefix (the SWOT release follows it).
REFERENCES = {"PODAAC_SWOT_KARIN_L2_WINDWAVE_": SWOT, "ESACCI_SEASTATE_L2P_V5": CCI_ALTI,
              "CMEMS_WAV_L3_ALTI_VAVH": CMEMS_ALTI, "C3S_WAVE_L2P_INTERIM": C3S_ALTI, **SCAT}

HEAD = (
    "primary_key", "sar_time", "sar_incidence_angle", "sar_elevation_angle", "sar_ground_heading",
    "sar_distance_to_along_track_edge", "sar_distance_to_cross_track_edge",
    "sar_path_ocn", "sar_path_slc", "sar_path_grd", "sar_safe_grd", "sar_safe_slc", "sar_safe_ocn",
    "ref_lon", "ref_lat",
)
TAIL = ("ref_time", "ref_id", "ref_distance_to_coast")
# Spec ancillary columns; written empty when no source fills them.
ANCILLARY = ("sea_ice_concentration", "bathymetry", "WW3_Hs", "ECMWF_Wind_Speed",
             "ECMWF_Wind_Direction", "imerg_rainrate")
# Kept beyond the spec: useful for curation. sar_angles_coarse (soba_matchups schema >= 23): true
# when incidence and elevation are s1-geometry's coarse estimate (footprint width just outside
# its orbit-altitude band, satellite distance clamped to it); null in older matchups.
# sar_incidence_angle_uncertainty / sar_elevation_angle_uncertainty (schema >= 24): s1-geometry's
# empirical uncertainty of the angles (deg, 68th percentile of the difference to ESA OCN angles).
EXTRA = ("ref_flag", "ref_source", "ref_time_delta_min", "sar_incidence_angle_uncertainty",
         "sar_elevation_angle_uncertainty", "sar_ground_heading_uncertainty",
         "sar_angles_coarse", "sar_incidence_out_of_band", "sar_orbit_direction")
# sar_incidence_out_of_band: true when sar_incidence_angle lies outside the IW swath band
# (ESA nominal 29.1-46.0 deg) widened by INCIDENCE_BAND_MARGIN, i.e. the s1-geometry estimate is
# implausible (seen at ~-76 S, mostly coarse estimates). Values are kept; null when the incidence
# is missing. Curation decides what to do with the flagged rows.
IW_INCIDENCE_BAND = (29.1, 46.0)
INCIDENCE_BAND_MARGIN = 3.0  # deg, s1-geometry p68 uncertainty beyond the far swath edge
STRINGS = {"primary_key", "sar_path_ocn", "sar_path_slc", "sar_path_grd", "sar_safe_grd",
           "sar_safe_slc", "sar_safe_ocn", "ref_id", "ref_source", "sar_orbit_direction"}
TIMES = {"sar_time", "ref_time"}
BOOLEANS = {"sar_angles_coarse", "sar_incidence_out_of_band"}
INTEGERS = {"ref_flag", "swh_karin_qual", "wind_speed_karin_qual", "wind_speed_karin_2_qual",
            "dynamic_ice_flag", "rain_flag", "swh_rejection_flags"}
MANDATORY = ("primary_key", "sar_time", "sar_safe_grd", "ref_lon", "ref_lat", "ref_time",
             "ref_id")


def incidence_out_of_band(incidence: float | None) -> bool | None:
    """True when ``incidence`` (deg) is outside the widened IW swath band, None when missing."""
    if incidence is None or incidence != incidence:
        return None
    low, high = IW_INCIDENCE_BAND
    return not (low - INCIDENCE_BAND_MARGIN <= incidence <= high + INCIDENCE_BAND_MARGIN)


def reference_for(label: str) -> tuple[IWReference, str]:
    """(mapping, ``<refproductname>``) of a soba_matchups ``reference_product`` label.

    The SWOT name carries the release of the run: ``PODAAC_SWOT_KARIN_L2_WINDWAVE_D2`` ->
    ``PODAAC-SWOT-KARIN-L2-WINDWAVE-D2`` (spec 1.5.0). The altimeters and scatterometers have a
    fixed name; the platforms of one scatterometer product share it (HY-2B/C/D ->
    ``KNMI-HSCAT-HY2-25km``), as in the WV catalogues.
    """
    for key, reference in REFERENCES.items():
        if key.endswith("_"):
            found = label.startswith(key) and len(label) > len(key)
        else:
            found = label == key
        if found:
            return reference, reference.name or label.replace("_", "-")
    known = sorted(k + "<release>" if k.endswith("_") else k for k in REFERENCES)
    raise ValueError(f"no IW catalogue mapping for reference product {label!r}; known: {known}")


def columns(param_names, extras=(), ancillary=()) -> list:
    """All IW catalogue columns; ``ancillary`` are the source columns beyond the spec ones."""
    return [*HEAD, *param_names, *TAIL, *ANCILLARY,
            *[c for c in ancillary if c not in ANCILLARY], *EXTRA, *extras]


# --------------------------------------------------------------------------------------------
# SAFE names, archive paths, twins
# --------------------------------------------------------------------------------------------
START = re.compile(r"_(\d{8}T\d{6})_")


def _start(safe: str) -> datetime:
    """Start time of a SAFE name (the first stamp: ``..._1SDV_<start>_<stop>_...``)."""
    found = START.search(safe)
    if found is None:
        raise ValueError(f"no _YYYYMMDDTHHMMSS_ start time in the SAFE name {safe}")
    return datetime.strptime(found.group(1), "%Y%m%dT%H%M%S")


def _folder(safe: str) -> tuple[str, str, str]:
    """(sentinel-1x, product folder, year/doy) of a SAFE name."""
    mission, mode, kind = safe[:3], safe[4:6], safe[7:11]
    suffix = {"OCN_": "OCN__2S", "SLC_": "SLC__1S"}.get(kind, f"{kind}_1S")
    return (f"sentinel-1{mission[-1].lower()}", f"{mission}_{mode}_{suffix}",
            _start(safe).strftime("%Y/%j"))


def safe_slc_ref(safe: str) -> str:
    """Spec form of ``sar_safe_slc``: ``S1A_IW_SLC__1S/<year>/<doy>/<SAFE>``."""
    _, folder, yearday = _folder(safe)
    return f"{folder}/{yearday}/{safe}"


class Archives:
    """Where SAFEs are looked for; a SAFE found nowhere gives an empty path.

    ``ocn``: the CERSAT provider tree of the L2 products
    (``sentinel-1x/c-band_sar/s1x_iw_ocn__2s/<year>/<doy>/``); ``l1``: roots in the MPC layout
    (``sentinel-1x/L1/IW/<S1x>_IW_<GRDH_1S|SLC__1S>/<year>/<doy>/``), tried in order.
    """

    def __init__(self, ocn=None, l1=()):
        self.ocn = Path(ocn) if ocn else None
        self.l1 = [Path(p) for p in l1]
        self.found = Counter()

    def path(self, safe: str | None) -> str | None:
        if not safe:
            return None
        sat, folder, yearday = _folder(safe)
        kind = safe[7:10]
        if kind == "OCN":
            candidates = [self.ocn / sat / "c-band_sar" / folder.lower() / yearday / safe] \
                if self.ocn else []
        else:
            candidates = [root / sat / "L1" / safe[4:6] / folder / yearday / safe
                          for root in self.l1]
        for candidate in candidates:
            if candidate.is_dir():
                self.found[kind] += 1
                return str(candidate)
        return None


def cdsodatacli_matcher(parquet_root):
    """A twin matcher on the CDSE daily metadata Parquets (cdsodatacli >= 2026.11.27)."""
    from cdsodatacli.scripts.match_s1_product_types import find_products_in_parquet

    logger = logging.getLogger("soba_reference_repo.coalign.iw.twins")

    def match(names: list, target: str) -> dict:
        results = find_products_in_parquet(list(names), target, Path(parquet_root), logger,
                                           defaultdict(int))
        return {r["source_id"]: r.get("target_name") for r in results}

    return match


# --------------------------------------------------------------------------------------------
# Rows
# --------------------------------------------------------------------------------------------
def item_rows(item: dict, reference: IWReference, twins: dict, archives: Archives) -> tuple:
    """(rows, skipped) for one GRD IW Item; ``twins`` maps the GRD SAFE to (OCN, SLC) names."""
    props = item["properties"]
    if props["sarmatchup:sar_instrument_mode"] != SAR_MODE:
        return [], "mode"
    if props["sarmatchup:sar_product_type"] != "GRD":
        return [], "product_type"
    grd = props["sarmatchup:sar_safe"]
    ocn, slc = twins.get(grd, (None, None))
    base = {
        "sar_time": _start(grd),
        "sar_safe_grd": grd, "sar_safe_ocn": ocn, "sar_safe_slc": slc and safe_slc_ref(slc),
        "sar_path_grd": archives.path(grd), "sar_path_ocn": archives.path(ocn),
        "sar_path_slc": archives.path(slc),
        "sar_orbit_direction": props.get("sarmatchup:sar_orbit_direction"),
        "_satellite": PLATFORM[props["sarmatchup:sar_platform"]],
        # S1C_IW_GRDH_1SDV_...: the two polarization letters are at 14:16 (OCN__2SDV too).
        "_polarization": POLARIZATION[grd[14:16]],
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
                "sar_incidence_out_of_band": incidence_out_of_band(
                    as_float(p.get("sar_incidence_angle"))),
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


class IW(Mode):
    """IW GRD scenes, with their OCN and SLC twins on the same rows."""

    name = SAR_MODE
    # TenGeoP classifies WV imagettes only.
    sources = ("ecmwf", "era5", "ww3", "gebco", "seaice", "imerg")

    def __init__(self, matcher=None, archives=None):
        self.matcher, self.archives = matcher, archives or Archives()
        self.extras = None  # extra columns of the reference product, set by the first day read
        self.tally = Counter()

    def schema(self, param_names, ancillary):
        def kind(name):
            if name in STRINGS:
                return pa.string()
            if name in TIMES:
                return pa.timestamp("us")
            if name in BOOLEANS:
                return pa.bool_()
            return pa.int64() if name in INTEGERS else pa.float64()

        return pa.schema([(name, kind(name))
                          for name in columns(param_names, self.extras or (), ancillary)])

    def check(self, rows, param_names, ancillary):
        for row in rows:
            missing = [name for name in MANDATORY if row.get(name) is None]
            if missing:
                raise ValueError(f"empty mandatory columns {missing} in {row['primary_key']}")
        return {"rows": len(rows)}

    def attributes(self, sources):
        filled = {c for source in sources for c in source.columns}
        return {
            "ancillary columns not filled": ", ".join(c for c in ANCILLARY if c not in filled),
            "triplets": "OCN / SLC twins from the CDSE daily metadata Parquets (cdsodatacli)"
                        if self.matcher is not None else "not associated (no sar_parquet_root)",
        }

    def counts(self):
        return {**self.tally,
                **{f"paths_found_{k.lower()}": n for k, n in self.archives.found.items()}}

    def rows(self, product_dirs, start, end, counts, satellites=None):
        for collection in product_dirs:
            for run in find_days(collection, start, end, run=("grd", "iw"), legacy=False):
                label = json.loads((run / "manifest.json").read_text())["reference_product"]
                reference, product = reference_for(label)
                if self.extras is None:
                    self.extras = reference.extras
                elif self.extras != reference.extras:
                    # The schema (extra columns) is per build: one reference kind per recipe.
                    raise ValueError(f"{label} mixed with another reference kind in one build; "
                                     "run one recipe per reference product")
                names = [column for column, _ in reference.params]
                items = [json.loads(p.read_text()) for p in sorted((run / "items").glob("*.json"))]
                twins = {}
                if self.matcher is not None and items:
                    grds = [i["properties"]["sarmatchup:sar_safe"] for i in items]
                    ocn, slc = self.matcher(grds, "OCN_"), self.matcher(grds, "SLC_")
                    twins = {n: (ocn.get(n), slc.get(n)) for n in grds}
                self.tally["days"] += 1
                for item in items:
                    counts["items"] += 1
                    rows, skipped = item_rows(item, reference, twins, self.archives)
                    if skipped:
                        counts[f"skipped_{skipped}"] += 1
                        continue
                    if satellites and rows and rows[0]["_satellite"] not in satellites:
                        continue
                    ocn_name, slc_name = twins.get(item["properties"]["sarmatchup:sar_safe"],
                                                   (None, None))
                    self.tally["grd_without_ocn"] += ocn_name is None
                    self.tally["grd_without_slc"] += slc_name is None
                    for row in rows:
                        yield (row["_satellite"], row["_polarization"], product), names, row

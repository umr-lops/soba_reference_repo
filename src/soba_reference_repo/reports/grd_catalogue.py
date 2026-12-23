"""PDF + HTML description of the IW co-aligned catalogues or curated datasets (SWOT, altimeters,
scatterometers).

The IW catalogues (``coalign/iw.py``) hold one row per reference point (a SWOT KaRIn 2 km cell or
a 1 Hz altimeter point) inside a Sentinel-1 IW GRD footprint, with the OCN and SLC twins of the
GRD on the same row. They can be large (tens of millions of rows), so this report never loads a
whole file: each Parquet is read batch by batch, a few columns at a time, into fixed-bin
aggregates (counts per 2 degree cell, per month and satellite, histograms, flag counts, reference
missions). Fill rates come from the same pass.

One document covers one family of catalogues, found from the file names (``PROFILES``):

- ``swot``: every SWOT release (D0, D2) -> ``S1_catalogue_IW_SWOT_KARIN_<version>``;
- ``alti``: ESA CCI Sea State v5 and CMEMS L3 -> ``S1_catalogue_IW_ALTI_<version>``;
- ``scat``: KNMI L2B HSCAT and ASCAT winds -> ``S1_catalogue_IW_SCAT_<version>``.

The documents of the other missions are made by the same functions: a mission is a ``Platform``
(its file names and words, and what it changes in ``PROFILES``), passed to ``collect``,
``build_report`` and ``build_reports``. ``rcm_catalogue`` is the RCM one.

The same document describes the curated datasets made from them (``S1X_curated_IW_...``,
``soba_curate_dataset`` with ``mode = "IW"``): ``S1_curated_IW_SWOT_KARIN_<version>`` or
``S1_curated_IW_ALTI_<version>``, with a Curation section (the rules and the rows each one removed)
built from the run manifest.

Each section of the document is one release (SWOT) or one reference product (altimeters,
scatterometers). The outputs are ``<output_dir>/<stem>_<version>.{pdf,html}``, the figures and
``iw_catalogue_report.json`` (the aggregates). The PDF uses the SOBA LaTeX style
(``assets/latex/soba.sty``); the HTML page is standalone (figures embedded).
"""

from __future__ import annotations

import argparse
import base64
import html
import json
import re
from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import numpy as np
import pyarrow.compute as pc
import pyarrow.parquet as pq

from soba_reference_repo import references, spec
from soba_reference_repo.reports.latex import (
    ASSET_DIR, compile_pdf, library_version, purge_latex_byproducts, stage_latex_assets,
)
from soba_reference_repo.reports.plotting import MISSION_COLORS

NAME_RE = re.compile(
    r"^(?P<sat>" + spec.S1_MISSION_RE.pattern + r")_(?P<kind>coaligned_catalogue|curated)_"
    r"(?P<mode>IW)_(?P<start>\d{8})_(?P<end>\d{8})_(?P<prod>\d{8})_"
    r"(?P<pol>[A-Z]{2})_(?P<ref>[A-Za-z0-9.-]+?)_(?P<version>\d+\.\d+)\.parquet$")
# The sections (products) of each reference and their titles live in ``references``; these names
# are kept for code that imports them.
SWOT_PREFIX = references.SWOT.release_prefix
ALTI_SECTIONS = references.ALTIMETER.sections
ALTI_TITLES = references.ALTIMETER.titles
SCAT_SECTIONS = references.SCATTEROMETER.sections
SCAT_TITLES = references.SCATTEROMETER.titles
SCAT_GOOD_FLAGS = (0, 2048)  # KNMI wvc quality_flag: no bit set, or only the small-wind bit
MAP_STEP = 2.0  # degrees
INCIDENCE_BINS = (10.0, 65.0, 0.5)
FLAGS = {  # label: description, for every family
    "rows": "all rows",
    "ocn_twin": "an OCN twin of the GRD is known (sar_safe_ocn filled)",
    "slc_twin": "an SLC twin of the GRD is known (sar_safe_slc filled)",
    "triplet": "GRD, OCN and SLC twins all known",
    "ocn_on_disk": "the OCN SAFE is on the Ifremer archive (sar_path_ocn filled)",
    "slc_on_disk": "the SLC SAFE is on the Ifremer archive (sar_path_slc filled)",
    "grd_on_disk": "the GRD SAFE is on the Ifremer archive (sar_path_grd filled)",
    "land": "reference point on land (ref_distance_to_coast < 0)",
    "sea_ice": "sea ice concentration > 0.15",
    "angles_coarse": "coarse s1-geometry angles (sar_angles_coarse)",
    "incidence_out_of_band": "incidence outside the IW band (sar_incidence_out_of_band)",
}
COLUMN_DESCRIPTIONS = {  # shared by every family; PROFILES[...]["columns"] adds or overrides
    "_curation_mission": "Curated files: Sentinel-1 unit of the source catalogue.",
    "_curation_row": "Curated files: row number of the row in its source catalogue (0-based).",
    "primary_key": "GRD SAFE name + reference longitude + latitude (4 decimals): row identifier.",
    "sar_time": "Start time of the GRD acquisition (UTC).",
    "sar_incidence_angle": "SAR incidence angle at the reference point (deg, s1-geometry).",
    "sar_elevation_angle": "SAR elevation (look) angle at the reference point (deg, s1-geometry).",
    "sar_ground_heading": "SAR ground track heading at the reference point (deg from north).",
    "sar_distance_to_along_track_edge": "Distance of the point to the nearest along-track edge "
                                        "of the GRD footprint (m).",
    "sar_distance_to_cross_track_edge": "Distance of the point to the nearest cross-track edge "
                                        "of the GRD footprint (m).",
    "sar_path_ocn": "Path of the OCN SAFE on the Ifremer archive; null when not on disk.",
    "sar_path_slc": "Path of the SLC SAFE on the Ifremer archive; null when not on disk.",
    "sar_path_grd": "Path of the GRD SAFE on the Ifremer archive; null when not on disk.",
    "sar_safe_grd": "GRD SAFE name (the matchup scene).",
    "sar_safe_slc": "SLC twin SAFE name (same datatake, cdsodatacli); null when unknown.",
    "sar_safe_ocn": "OCN twin SAFE name (same datatake, cdsodatacli); null when unknown.",
    "ref_lon": "Longitude of the reference point (deg).",
    "ref_lat": "Latitude of the reference point (deg).",
    "ref_time": "Reference point time (UTC).",
    "ref_id": "Reference file of the point.",
    "ref_distance_to_coast": "Signed distance to coast (km, negative on land), NASA GSFC grid.",
    "sea_ice_concentration": "Sea ice concentration (0..1), Bremen ASI v5.4 AMSR2, 6.25 km.",
    "bathymetry": "Water depth from GEBCO 2019 (m, positive in water, negative on land).",
    "WW3_Hs": "WAVEWATCH III CCI GLOB-30M significant wave height (m), nearest hour and cell.",
    "WW3_Tp": "WAVEWATCH III CCI GLOB-30M peak period (s).",
    "ECMWF_Wind_Speed": "ECMWF operational forecast 10 m wind speed, 0.1 deg hourly (m/s).",
    "ECMWF_Wind_Direction": "ECMWF 10 m wind direction, 'to' convention (deg from north).",
    "ERA5_Wind_Speed": "ERA5 reanalysis 10 m wind speed, 0.25 deg hourly (m/s).",
    "ERA5_Wind_Direction": "ERA5 10 m wind direction, 'to' convention (deg from north).",
    "imerg_rainrate": "GPM IMERG Late V07B rain rate, 0.1 deg half-hourly (mm/h).",
    "ref_source": "Reference mission (source) of the point.",
    "ref_time_delta_min": "Reference minus SAR time difference (min).",
    "sar_incidence_angle_uncertainty": "Empirical incidence angle uncertainty (deg, p68 vs OCN).",
    "sar_elevation_angle_uncertainty": "Empirical elevation angle uncertainty (deg, p68 vs OCN).",
    "sar_ground_heading_uncertainty": "Ground heading uncertainty (deg).",
    "sar_angles_coarse": "True when the angles are s1-geometry's coarse estimate.",
    "sar_incidence_out_of_band": "True when the incidence is outside the IW band 29.1-46.0 deg "
                                 "widened by 3 deg (value kept).",
    "sar_orbit_direction": "Sentinel-1 orbit direction (ascending / descending).",
}
_SAR_PRODUCTION = [
    "SAR geometry: incidence, elevation and heading at each point from s1-geometry, with an "
    "empirical uncertainty; coarse estimates are flagged (sar_angles_coarse) and implausible "
    "incidences too (sar_incidence_out_of_band).",
    "Rows: built from the GRD matchups (primary key on the GRD SAFE). The OCN and SLC twins of "
    "each GRD are found in the CDSE daily metadata Parquets with cdsodatacli (same platform, "
    "orbit, datatake and polarisation, closest start time). SAFE paths are filled only when the "
    "product is on the Ifremer archive: the chain needs SAR metadata only.",
    "Ancillary fields: ECMWF operational and ERA5 10 m winds, WAVEWATCH III CCI GLOB-30M sea "
    "state, GEBCO 2019 bathymetry, Bremen ASI AMSR2 sea ice, GPM IMERG rain rate, NASA GSFC "
    "distance to coast.",
    "Library: umr-lops/soba_reference_repo (coalign IW recipe, soba_build_coalign).",
]
PROFILES = {
    "swot": {
        "stem": "S1_catalogue_IW_SWOT_KARIN",
        "title": "SWOT KaRIn",
        "title_tex": "SWOT KaRIn",
        "points": "SWOT KaRIn cells",
        "point": "cell",
        "sections": "SWOT releases",
        "section_title": lambda s: f"SWOT release {s}",
        "histograms": {  # column: (label, low, high, step)
            "swh_swot": ("SWOT KaRIn Hs (m)", 0.0, 15.0, 0.1),
            "windspeed_swot": ("SWOT KaRIn wind speed (m/s)", 0.0, 30.0, 0.25),
            "sar_incidence_angle": ("SAR incidence angle (deg)", *INCIDENCE_BINS),
            "ref_distance_to_coast": ("Distance to coast (km, negative on land)",
                                      -300.0, 600.0, 5.0),
            "ref_time_delta_min": ("SWOT - SAR time difference (min)", -60.0, 60.0, 1.0),
            "ECMWF_Wind_Speed": ("ECMWF 10 m wind speed (m/s)", 0.0, 30.0, 0.25),
        },
        "flags": {"rain": "SWOT rain_flag > 0", "dynamic_ice": "SWOT dynamic_ice_flag > 0"},
        "scope": "Sentinel-1 IW scenes (GRD, with their OCN and SLC twins) co-located with SWOT "
                 "KaRIn L2 LR WindWave 2 km cells, enriched with model and satellite ancillary "
                 "fields.",
        "production": [
            "Matchups: umr-lops/soba_matchups (STAC items, schema 24), one item per Sentinel-1 "
            "IW scene and SWOT product; every KaRIn 2 km cell inside the SAR footprint within "
            "60 min is kept. Runs per product type (GRD, OCN, SLC) and SWOT release (D0 = "
            "PGD0/PID0, D2 = PGD2/PID2, PG preferred over PI for a given cycle and pass).",
            *_SAR_PRODUCTION,
        ],
        "columns": {
            "ref_lon": "Longitude of the SWOT KaRIn 2 km cell (deg).",
            "ref_lat": "Latitude of the SWOT KaRIn 2 km cell (deg).",
            "swh_swot": "SWOT KaRIn significant wave height swh_karin (m).",
            "windspeed_swot": "SWOT KaRIn wind speed wind_speed_karin (m/s).",
            "windspeed_2_swot": "SWOT KaRIn wind speed wind_speed_karin_2 (m/s).",
            "ref_time": "SWOT KaRIn cell time (UTC).",
            "ref_id": "SWOT L2 LR SSH WindWave file of the cell.",
            "ref_flag": "SWOT swh_karin_qual quality flag.",
            "ref_source": "Reference source name.",
            "ref_time_delta_min": "SWOT minus SAR time difference (min).",
            "swh_karin_uncert": "SWOT KaRIn Hs uncertainty (m).",
            "wind_speed_karin_qual": "SWOT wind_speed_karin quality flag.",
            "wind_speed_karin_2_qual": "SWOT wind_speed_karin_2 quality flag.",
            "dynamic_ice_flag": "SWOT dynamic ice flag.",
            "rain_flag": "SWOT rain flag.",
        },
    },
    "alti": {
        "stem": "S1_catalogue_IW_ALTI",
        "title": "altimeters (ESA CCI Sea State v5, CMEMS L3)",
        "title_tex": "altimeters (ESA CCI Sea State v5, CMEMS L3)",
        "points": "altimeter 1 Hz points",
        "point": "point",
        "sections": "reference products",
        "section_title": lambda s: ALTI_TITLES.get(s, s),
        "histograms": {
            "swh_alti": ("Altimeter Hs (m)", 0.0, 15.0, 0.1),
            "WW3_Hs": ("WAVEWATCH III Hs (m)", 0.0, 15.0, 0.1),
            "sar_incidence_angle": ("SAR incidence angle (deg)", *INCIDENCE_BINS),
            "ref_distance_to_coast": ("Distance to coast (km, negative on land)",
                                      -300.0, 600.0, 5.0),
            "ref_time_delta_min": ("Altimeter - SAR time difference (min)", -30.0, 30.0, 0.5),
            "ECMWF_Wind_Speed": ("ECMWF 10 m wind speed (m/s)", 0.0, 30.0, 0.25),
        },
        "flags": {"quality_good": "CCI swh_quality_level = 3 (good; CMEMS: no flag)"},
        "scope": "Sentinel-1 IW scenes (GRD, with their OCN and SLC twins) co-located with 1 Hz "
                 "altimeter significant wave heights (ESA CCI Sea State v5 L2P and CMEMS L3 NRT, "
                 "all missions), enriched with model and satellite ancillary fields.",
        "production": [
            "Matchups: umr-lops/soba_matchups (STAC items, schema 24), one item per Sentinel-1 "
            "IW scene and altimeter file; every 1 Hz point inside the SAR footprint within 30 "
            "min is kept. Runs per product type (GRD, OCN, SLC) and reference product: ESA CCI "
            "Sea State v5 L2P (2014-10 to 2025) and CMEMS WAVE_GLO_PHY_SWH_L3_NRT_014_001 "
            "(2019-07 onwards).",
            *_SAR_PRODUCTION,
        ],
        "columns": {
            "ref_lon": "Longitude of the altimeter 1 Hz point (deg).",
            "ref_lat": "Latitude of the altimeter 1 Hz point (deg).",
            "swh_alti": "Altimeter significant wave height: CCI swh, CMEMS VAVH (m).",
            "ref_time": "Altimeter point time (UTC).",
            "ref_id": "Altimeter file of the point (CCI L2P or CMEMS L3 3-hour file).",
            "ref_flag": "CCI swh_quality_level (3 = good); null for CMEMS (no flag).",
            "ref_source": "Altimeter mission of the point (e.g. Jason-3 altimeter).",
            "ref_time_delta_min": "Altimeter minus SAR time difference (min).",
            "swh_adjusted": "CCI swh adjusted (inter-calibrated) (m).",
            "swh_denoised": "CCI swh denoised (m).",
            "swh_uncertainty": "CCI swh uncertainty (m).",
            "swh_rejection_flags": "CCI swh rejection flags (bit field).",
            "sea_ice_fraction": "CCI sea ice fraction along the track (0..1).",
            "VAVH_UNFILTERED": "CMEMS unfiltered significant wave height (m).",
            "WIND_SPEED": "CMEMS altimeter wind speed (m/s); null before mid-2020 (not in the "
                          "NRT files).",
        },
    },
    "scat": {
        "stem": "S1_catalogue_IW_SCAT",
        "title": "scatterometers (KNMI HSCAT, ASCAT)",
        "title_tex": "scatterometers (KNMI HSCAT, ASCAT)",
        "points": "scatterometer wind cells",
        "point": "wind cell",
        "sections": "reference products",
        "section_title": lambda s: SCAT_TITLES.get(s, s),
        "histograms": {
            "windspeed_scat": ("Scatterometer wind speed (m/s)", 0.0, 30.0, 0.25),
            "winddirection_scat": ("Scatterometer wind direction, 'to' (deg)", 0.0, 360.0, 5.0),
            "sar_incidence_angle": ("SAR incidence angle (deg)", *INCIDENCE_BINS),
            "ref_distance_to_coast": ("Distance to coast (km, negative on land)",
                                      -300.0, 600.0, 5.0),
            "ref_time_delta_min": ("Scatterometer - SAR time difference (min)", -30.0, 30.0, 0.5),
            "ECMWF_Wind_Speed": ("ECMWF 10 m wind speed (m/s)", 0.0, 30.0, 0.25),
        },
        "flags": {"quality_good": "KNMI quality_flag 0 or 2048 (small wind bit only)",
                  "scat_ice": "KNMI ice_probability > 0"},
        "scope": "Sentinel-1 IW scenes (GRD, with their OCN and SLC twins) co-located with KNMI "
                 "L2B scatterometer wind vector cells (HSCAT on HY-2B/C/D, ASCAT on "
                 "MetOp-A/B/C), enriched with model and satellite ancillary fields.",
        "production": [
            "Matchups: umr-lops/soba_matchups (STAC items, schema 26), one item per Sentinel-1 "
            "IW scene and KNMI L2B orbit file; every wind vector cell inside the SAR footprint "
            "within 30 min is kept, quality and ice flags recorded, never filtered. Runs per "
            "product type (GRD, OCN, SLC; GRDH preferred over GRDM) and reference product: "
            "HSCAT HY-2B/C/D 25 km, ASCAT MetOp-A 25/12.5 km (to 2021-11-15), MetOp-B "
            "25/12.5/5.7 km and MetOp-C 12.5 km, from 2020-06-30.",
            *_SAR_PRODUCTION,
        ],
        "columns": {
            "ref_lon": "Longitude of the scatterometer wind vector cell (deg).",
            "ref_lat": "Latitude of the scatterometer wind vector cell (deg).",
            "windspeed_scat": "KNMI L2B 10 m wind speed (m/s).",
            "winddirection_scat": "KNMI L2B wind direction, 'to' convention (deg from north).",
            "ref_time": "Scatterometer wind vector cell time (UTC).",
            "ref_id": "KNMI L2B orbit file of the cell.",
            "ref_flag": "KNMI wvc quality_flag (bit field; 0 = good, 2048 = small wind).",
            "ref_source": "Scatterometer of the cell (e.g. HY-2B HSCAT, MetOp-C ASCAT).",
            "ref_time_delta_min": "Scatterometer minus SAR time difference (min).",
            "ice_probability": "KNMI ice probability of the cell (0..1).",
        },
    },
}
# Columns read for the aggregates, besides the histograms of the profile.
# Wording of the document per kind of file.
KINDS = {
    "coaligned_catalogue": {
        "noun": "co-aligned catalogue", "version": "Catalogue version",
        "scope": "Pre-curation catalogue: every matched {points} is kept.",
        "produced": "How the catalogue is produced",
    },
    "curated": {
        "noun": "curated dataset", "version": "Dataset version",
        "scope": "Curated dataset: the catalogue rows that pass every rule of the recipe "
                 "(section Curation).",
        "produced": "How the curated dataset is produced",
    },
}
CURATION_STEP_TEMPLATE = ("Curation: umr-lops/soba_reference_repo soba_curate_dataset ({recipe} "
                          "recipe), one curated file per catalogue; the rules are applied in "
                          "cascade and are listed in the Curation section.")
CURATION_STEP = CURATION_STEP_TEMPLATE.format(recipe="IW")  # the IW sentence, as it always was

BASE_COLUMNS = ("ref_lon", "ref_lat", "ref_time", "ref_source", "ref_flag", "sar_angles_coarse",
                "sar_incidence_out_of_band", "sea_ice_concentration", "rain_flag",
                "dynamic_ice_flag", "sar_safe_ocn", "sar_safe_slc", "sar_path_ocn",
                "sar_path_slc", "sar_path_grd", "sar_incidence_angle", "ref_distance_to_coast",
                "ice_probability")


@dataclass(frozen=True, eq=False)
class Platform:
    """The SAR side of the catalogues: all that changes from one mission (or mode) to another.

    Each section and figure of the documents is the same for every mission; a new one is a
    ``Platform`` (``rcm_catalogue`` is an example) with:

    - ``name_re``, the pattern of its file names (groups ``sat``, ``kind``, ``mode``, ``ref``);
    - the words of its documents (``title``, ``scene``, ``unit``, ``recipe``);
    - ``profiles``: per reference family, the entries of ``PROFILES`` it changes (stem, scope,
      production, columns, ``drop_flags``). ``None`` takes ``PROFILES`` as they are; otherwise a
      family left out has no report on this platform.

    ``{mode}`` in ``title`` and in the strings of ``profiles`` becomes the mode of the files (IW,
    the RCM beam family...).
    """

    name: str                     # one report covers one platform: "S1", "RCM"
    name_re: re.Pattern
    title: str                    # "Sentinel-1 IW", "RCM {mode}"
    scene: str                    # one SAR product: "IW GRD"
    unit: str                     # the bars of the monthly figure: "Sentinel-1 unit"
    recipe: str                   # the curation recipe named in curated documents: "IW"
    incidence_band: bool = True   # whether the IW band of sar_incidence_out_of_band applies
    profiles: dict | None = None
    json_prefix: str = "iw"       # <prefix>_catalogue_report.json, <prefix>_curated_report.json

    def title_of(self, mode) -> str:
        return self.title.replace("{mode}", mode or "").strip()


S1_IW = Platform(name="S1", name_re=NAME_RE, title="Sentinel-1 IW", scene="IW GRD",
                 unit="Sentinel-1 unit", recipe="IW")
# soba_curate_dataset ``reference`` -> family of documents (key of PROFILES, if it has one).
REFERENCE_FAMILY = {r.name: r.kind for r in references.REFERENCES}


def has_report(reference: str, platform: Platform | None = None) -> bool:
    """Whether the catalogues of a curation ``reference`` (``altimeter``...) have a report."""
    family = REFERENCE_FAMILY.get(reference)
    profiles = (platform or S1_IW).profiles
    return family in PROFILES and (profiles is None or family in profiles)


def profile_of(family: str, platform: Platform | None = None, mode: str | None = None) -> dict:
    """``PROFILES[family]`` with the changes of ``platform`` (``{mode}`` replaced by ``mode``)."""
    platform = platform or S1_IW
    base: dict = PROFILES[family]
    if platform.profiles is None:
        return base
    if family not in platform.profiles:
        raise NotImplementedError(f"no {platform.name} report for the {family!r} family yet")
    override: dict = {key: value.replace("{mode}", mode or "") if isinstance(value, str)
                      else value for key, value in platform.profiles[family].items()}
    return {**base, **override, "columns": {**base["columns"], **override.get("columns", {})}}


def _platform(collected) -> Platform:
    return collected.get("sar") or S1_IW


def _profile(collected) -> dict:
    return collected.get("profile") or profile_of(collected["family"], _platform(collected),
                                                  collected.get("mode"))


def _one(infos, key, message):
    """The value of ``key`` shared by every file, or ValueError(``message``)."""
    values = {info[key] for info in infos}
    if len(values) != 1:
        raise ValueError(f"{message}, got {sorted(values) or 'none'}")
    return values.pop()


def describe_file(path, platform: Platform | None = None) -> dict:
    """File-name fields of a catalogue of ``platform`` (Sentinel-1 IW by default), with its
    ``family`` (key of ``PROFILES``) and ``section``.

    ``section`` (also ``release`` for SWOT) is the SWOT release or the reference product. A new
    reference product is a new entry of ``ALTI_SECTIONS`` or ``SCAT_SECTIONS`` (or a new family).
    """
    platform = platform or S1_IW
    name = Path(path).name
    match = platform.name_re.match(name)
    found = references.section_of(match["ref"]) if match else None
    if match and found and found[0].kind in PROFILES:
        reference, section = found
        release = {"release": section} if reference.release_prefix else {}
        return {**match.groupdict(), "family": reference.kind, "section": section, **release}
    raise ValueError(f"not a {platform.title_of('')} SWOT KaRIn, altimeter or scatterometer "
                     f"catalogue name: {name}")


def _empty_aggregate(histograms) -> dict:
    nlon, nlat = int(360 / MAP_STEP), int(180 / MAP_STEP)
    low, high, step = INCIDENCE_BINS
    return {
        "map": np.zeros((nlat, nlon), dtype=np.int64),
        "monthly": defaultdict(lambda: defaultdict(int)),  # sat -> YYYY-MM -> rows
        "hist": {c: np.zeros(int(round((hi - lo) / st)), dtype=np.int64)
                 for c, (_, lo, hi, st) in histograms.items()},
        "hist_out_of_band": np.zeros(int(round((high - low) / step)), dtype=np.int64),
        "flags": defaultdict(int),
        "sources": defaultdict(int),  # reference mission -> rows
    }


def _filled(column) -> np.ndarray:
    return ~np.asarray(column.is_null().to_numpy(zero_copy_only=False), dtype=bool)


def _true(column) -> np.ndarray:
    return np.asarray(pc.fill_null(column, False).to_numpy(zero_copy_only=False), dtype=bool)


def _floats(column) -> np.ndarray:
    return np.asarray(column.to_numpy(zero_copy_only=False), dtype=float)


def _hist(values, low, high, step) -> np.ndarray:
    edges = np.linspace(low, high, int(round((high - low) / step)) + 1)
    counts, _ = np.histogram(values[np.isfinite(values)], bins=edges)
    return counts


def accumulate(path, aggregate, satellite, histograms, batch_size=2_000_000) -> dict:
    """Add one catalogue to ``aggregate``; returns the file's fill counts per column."""
    parquet = pq.ParquetFile(path)
    names = parquet.schema_arrow.names
    columns = [c for c in dict.fromkeys((*BASE_COLUMNS, *histograms)) if c in names]
    for batch in parquet.iter_batches(batch_size=batch_size, columns=columns):
        n = batch.num_rows
        col = {name: batch.column(name) for name in columns}
        lon, lat = _floats(col["ref_lon"]), _floats(col["ref_lat"])
        ilon = np.clip(((lon + 180.0) // MAP_STEP).astype(int), 0, aggregate["map"].shape[1] - 1)
        ilat = np.clip(((lat + 90.0) // MAP_STEP).astype(int), 0, aggregate["map"].shape[0] - 1)
        np.add.at(aggregate["map"], (ilat, ilon), 1)
        months = pc.strftime(col["ref_time"], format="%Y-%m").to_numpy(zero_copy_only=False)
        for month, count in zip(*np.unique(months.astype(str), return_counts=True)):
            aggregate["monthly"][satellite][month] += int(count)
        if "ref_source" in col:
            for entry in pc.value_counts(col["ref_source"]).to_pylist():
                aggregate["sources"][entry["values"] or "(none)"] += int(entry["counts"])
        for name, (_, low, high, step) in histograms.items():
            if name in col:
                aggregate["hist"][name] += _hist(_floats(col[name]), low, high, step)
        flags = aggregate["flags"]
        flags["rows"] += n
        ocn, slc = _filled(col["sar_safe_ocn"]), _filled(col["sar_safe_slc"])
        flags["ocn_twin"] += int(ocn.sum())
        flags["slc_twin"] += int(slc.sum())
        flags["triplet"] += int((ocn & slc).sum())
        for flag, name in (("ocn_on_disk", "sar_path_ocn"), ("slc_on_disk", "sar_path_slc"),
                           ("grd_on_disk", "sar_path_grd")):
            flags[flag] += int(_filled(col[name]).sum())
        coast = _floats(col["ref_distance_to_coast"])
        flags["land"] += int((coast < 0).sum())
        ice = _floats(col["sea_ice_concentration"])
        flags["sea_ice"] += int((ice > 0.15).sum())
        for flag, name in (("rain", "rain_flag"), ("dynamic_ice", "dynamic_ice_flag")):
            if name in col:
                flags[flag] += int((_floats(col[name]) > 0).sum())
        if "swh_alti" in names and "ref_flag" in col:  # altimeters: CCI swh_quality_level
            flags["quality_good"] += int((_floats(col["ref_flag"]) == 3).sum())
        if "windspeed_scat" in names and "ref_flag" in col:  # KNMI wvc quality_flag
            flags["quality_good"] += int(np.isin(_floats(col["ref_flag"]), SCAT_GOOD_FLAGS).sum())
        if "ice_probability" in col:
            flags["scat_ice"] += int((_floats(col["ice_probability"]) > 0).sum())
        if "sar_angles_coarse" in col:
            flags["angles_coarse"] += int(_true(col["sar_angles_coarse"]).sum())
        if "sar_incidence_out_of_band" in col:
            out = _true(col["sar_incidence_out_of_band"])
            flags["incidence_out_of_band"] += int(out.sum())
            aggregate["hist_out_of_band"] += _hist(
                _floats(col["sar_incidence_angle"])[out], *INCIDENCE_BINS)
    fill: defaultdict[str, int] = defaultdict(int)
    metadata = parquet.metadata
    for group in range(metadata.num_row_groups):
        row_group = metadata.row_group(group)
        for index in range(row_group.num_columns):
            chunk = row_group.column(index)
            stats = chunk.statistics
            nulls = stats.null_count if stats is not None and stats.has_null_count else 0
            fill[chunk.path_in_schema] += row_group.num_rows - nulls
    return dict(fill)


def collect(paths, platform: Platform | None = None) -> dict:
    """Aggregates per section (SWOT release or reference product) over the catalogue ``paths`` of
    ``platform`` (Sentinel-1 IW by default).

    The aggregates are under ``releases`` (one key per section) for every family; ``sar`` and
    ``profile`` are what the documents are written from.
    """
    platform = platform or S1_IW
    paths = sorted(paths, key=lambda p: Path(p).name)
    infos = [describe_file(path, platform) for path in paths]
    family = _one(infos, "family", "one report covers one catalogue family")
    kind = _one(infos, "kind", "one report covers catalogues or curated files, not both")
    mode = _one(infos, "mode", "one report covers one SAR mode (build_reports writes one per mode)")
    profile = profile_of(family, platform, mode)
    histograms = profile["histograms"]
    files: list[dict] = []
    releases: dict[str, dict] = {}
    for path, info in zip(paths, infos):
        parquet = pq.ParquetFile(path)
        aggregate = releases.setdefault(info["section"], _empty_aggregate(histograms))
        fill = accumulate(path, aggregate, info["sat"], histograms)
        rows = parquet.metadata.num_rows
        attrs = {k.decode(): v.decode("utf-8", errors="replace")
                 for k, v in (parquet.schema_arrow.metadata or {}).items()
                 if k not in {b"ARROW:schema", b"pandas"}}
        files.append({**info, "name": Path(path).name, "path": str(path), "rows": rows,
                      "size_mb": Path(path).stat().st_size / 1e6, "fill": fill, "attrs": attrs,
                      "columns": parquet.schema_arrow.names,
                      "types": {f.name: str(f.type) for f in parquet.schema_arrow}})
    return {"family": family, "kind": kind, "platform": platform.name, "mode": mode,
            "sar": platform, "profile": profile, "files": files, "releases": releases}


# ----------------------------------------------------------------------------- figures

def plot_figures(collected, out_dir) -> dict:
    """PNG figures per section; returns {key: path}."""
    import matplotlib

    matplotlib.use("Agg")
    from matplotlib import colors
    from matplotlib import pyplot as plt
    from matplotlib.patches import Polygon

    profile = _profile(collected)
    platform = _platform(collected)
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    land = json.loads((ASSET_DIR / "maps/ne_110m_land.geojson").read_text())
    figures = {}
    for release, agg in sorted(collected["releases"].items()):
        # One dot only in a figure name: LaTeX reads "ASCAT-12.5km.png" as extension ".5km.png".
        stem_name = release.replace(".", "p")
        # density map
        fig, ax = plt.subplots(figsize=(10, 5.2))
        counts = np.ma.masked_equal(agg["map"], 0)
        mesh = ax.pcolormesh(np.arange(-180, 180.1, MAP_STEP), np.arange(-90, 90.1, MAP_STEP),
                             counts, norm=colors.LogNorm(vmin=1, vmax=max(2, counts.max())),
                             cmap=colors.LinearSegmentedColormap.from_list(
                                 "soba", ["#d3e8e5", "#123a40"]))
        for feature in land["features"]:
            geometry = feature["geometry"]
            polygons = ([geometry["coordinates"]] if geometry["type"] == "Polygon"
                        else geometry["coordinates"])
            for polygon in polygons:
                ax.add_patch(Polygon(polygon[0], facecolor="none", edgecolor="#8a8984",
                                     linewidth=0.35, zorder=3))
        ax.set(xlim=(-180, 180), ylim=(-90, 90), aspect="equal",
               title=f"{release}: {int(agg['flags']['rows']):,} rows "
                     f"({profile['points']} x {platform.scene})")
        fig.colorbar(mesh, ax=ax, fraction=0.03, pad=0.02, label=f"rows per {MAP_STEP:g} deg cell")
        fig.tight_layout()
        figures[f"map_{release}"] = out_dir / f"map_{stem_name}.png"
        fig.savefig(figures[f"map_{release}"], dpi=130)
        plt.close(fig)
        # monthly rows per satellite
        months = sorted({m for sat in agg["monthly"].values() for m in sat})
        fig, ax = plt.subplots(figsize=(10, 3.6))
        bottom = np.zeros(len(months))
        for sat in sorted(agg["monthly"]):
            values = np.array([agg["monthly"][sat].get(m, 0) for m in months], dtype=float)
            ax.bar(range(len(months)), values, bottom=bottom, label=sat,
                   color=MISSION_COLORS.get(sat))
            bottom += values
        step = max(1, len(months) // 18)
        ax.set_xticks(range(0, len(months), step), months[::step], rotation=45, ha="right",
                      fontsize=8)
        ax.set(ylabel="rows", title=f"{release}: rows per month of reference time")
        ax.legend(fontsize=8)
        fig.tight_layout()
        figures[f"monthly_{release}"] = out_dir / f"monthly_{stem_name}.png"
        fig.savefig(figures[f"monthly_{release}"], dpi=130)
        plt.close(fig)
        # histograms
        fig, axes = plt.subplots(2, 3, figsize=(11, 6))
        for ax, (name, (label, low, high, step)) in zip(axes.flat,
                                                        profile["histograms"].items()):
            edges = np.linspace(low, high, len(agg["hist"][name]) + 1)
            ax.stairs(agg["hist"][name], edges, fill=True, baseline=0.8, color="#2a626d", alpha=0.8,
                      label="all rows")
            if name == "sar_incidence_angle" and agg["hist_out_of_band"].any():
                ax.stairs(agg["hist_out_of_band"], edges, fill=True, baseline=0.8, color="#d68737",
                          label="out of band")
                ax.legend(fontsize=7)
            if agg["hist"][name].any():
                ax.set_yscale("log")
            ax.set_xlabel(label, fontsize=8)
            ax.tick_params(labelsize=7)
        fig.suptitle(f"{release}: distributions (log scale)")
        fig.tight_layout()
        figures[f"hist_{release}"] = out_dir / f"hist_{stem_name}.png"
        fig.savefig(figures[f"hist_{release}"], dpi=130)
        plt.close(fig)
    return figures


# ----------------------------------------------------------------------------- tables

def flag_table(collected) -> list[tuple]:
    """(flag, description, {section: (count, percent)})."""
    rows = []
    profile = _profile(collected)
    for flag, description in {**FLAGS, **profile["flags"]}.items():
        if flag in profile.get("drop_flags", ()):
            continue
        cells = {}
        for release, agg in sorted(collected["releases"].items()):
            total = agg["flags"]["rows"] or 1
            count = agg["flags"].get(flag, 0)
            cells[release] = (count, 100.0 * count / total)
        rows.append((flag, description, cells))
    return rows


def column_table(collected) -> list[tuple]:
    """(column, type, fill percent over all files, description) in file column order."""
    files = collected["files"]
    total = sum(f["rows"] for f in files) or 1
    names = list(dict.fromkeys(c for f in files for c in f["columns"]))
    descriptions = {**COLUMN_DESCRIPTIONS, **_profile(collected)["columns"]}
    table = []
    for name in names:
        filled = sum(f["fill"].get(name, 0) for f in files)
        kind = next(f["types"][name] for f in files if name in f["types"])
        table.append((name, kind, 100.0 * filled / total, descriptions.get(name, "")))
    return table


def source_table(collected) -> list[tuple]:
    """(section, reference mission, rows, percent of the section), most rows first."""
    table = []
    for release, agg in sorted(collected["releases"].items()):
        total = agg["flags"]["rows"] or 1
        for source, count in sorted(agg["sources"].items(), key=lambda kv: -kv[1]):
            table.append((release, source, count, 100.0 * count / total))
    return table


def _common_attrs(collected) -> list[tuple]:
    first = collected["files"][0]["attrs"]
    keys = ("sar_mode", "ref_product", "version", "creation_date", "stac_root", "stac_days",
            *[k for k in first if k.startswith("source ") and k != "source ancillary datasets"],
            "source ancillary datasets", "library used to produce the parquet",
            "library version", "triplets", "ancillary columns not filled",
            "sar_parquet_root", "dataset_version", "production_date", "recipe_path",
            "source_catalogue_dataset", "source catalogue library version") + tuple(
                k for k in first if k.startswith("ancillary path"))
    keys = tuple(k for k in keys if any(k in f["attrs"] for f in collected["files"])
                 or k in ("sar_mode", "ref_product", "version"))
    rows = []
    for key in keys:
        values = sorted({f["attrs"].get(key, "") for f in collected["files"]})
        rows.append((key, " | ".join(v for v in values if v) or "(empty)"))
    return rows


def stem(collected) -> str:
    """Document stem: S1_catalogue_IW_<...> or S1_curated_IW_<...> (the profile's ``stem``)."""
    base = _profile(collected)["stem"]
    return base.replace("_catalogue_", "_curated_") if collected.get("kind") == "curated" else base


def wording(collected) -> dict:
    """Title noun, version label, scope and production list for this kind of file."""
    profile = _profile(collected)
    kind = KINDS[collected.get("kind", "coaligned_catalogue")]
    production = list(profile["production"])
    if collected.get("kind") == "curated":
        production.append(CURATION_STEP_TEMPLATE.format(recipe=_platform(collected).recipe))
    return {**kind, "scope": profile["scope"] + " " + kind["scope"].format(points=profile["point"]),
            "production": production}


def curation_tables(collected, curation) -> dict:
    """Rule definitions, per-file input/curated rows and rows removed per rule and section.

    ``curation`` is the run manifest of ``soba_curate_dataset`` (``sources`` with ``rules`` and
    ``steps``). Returns {"rules": [(id, name, clauses text, applies to)], "files": [(section,
    catalogue, input, curated, percent)], "cascade": {section: [(id, name, removed, percent of
    input)]}, "inputs": {section: input rows}}. A rule whose clauses differ between catalogues
    (e.g. the SAR period of each unit) has one row per variant, next to each other.
    """
    rules: dict[tuple[str, str], list] = {}
    files: list[tuple] = []
    cascade: dict[str, dict] = {}
    inputs: defaultdict[str, int] = defaultdict(int)
    order: dict[str, int] = {}
    platform = _platform(collected)
    for source in curation.get("sources", []):
        section = describe_file(source["path"], platform)["section"]
        inputs[section] += source["input_rows"]
        share = 100.0 * source["curated_rows"] / (source["input_rows"] or 1)
        files.append((section, Path(source["path"]).name, source["input_rows"],
                      source["curated_rows"], share))
        for rule in source.get("rules") or source["steps"]:
            if not rule.get("enabled", True):
                continue
            text = "; ".join(" ".join(json.dumps(part) if not isinstance(part, str) else part
                                      for part in clause) for clause in rule["clauses"])
            order.setdefault(rule["id"], len(order))
            entry = rules.setdefault((rule["id"], text), [rule["name"], set()])
            entry[1].add((section, source["mission"]))
        steps = cascade.setdefault(section, {})
        for step in source["steps"]:
            if step["status"] != "applied":
                continue
            entry = steps.setdefault(step["id"], [step["name"], 0])
            entry[1] += step["removed"]
    def applies(units):
        sections = sorted({section for section, _ in units})
        return "; ".join(f"{section} " + ", ".join(sorted(m for s, m in units if s == section))
                         for section in sections)

    return {
        "rules": [(identifier, name, text, applies(units))
                  for (identifier, text), (name, units) in sorted(
                      rules.items(), key=lambda kv: (order[kv[0][0]], kv[0][1]))],
        "files": sorted(files),
        "cascade": {section: [(identifier, name, removed,
                               100.0 * removed / (inputs[section] or 1))
                              for identifier, (name, removed) in steps.items()]
                    for section, steps in sorted(cascade.items())},
        "inputs": dict(inputs),
    }


# ----------------------------------------------------------------------------- LaTeX

def _tex(text) -> str:
    text = str(text)
    for old, new in (("\\", r"\textbackslash{}"), ("&", r"\&"), ("%", r"\%"), ("$", r"\$"),
                     ("#", r"\#"), ("_", r"\_"), ("{", r"\{"), ("}", r"\}"),
                     ("~", r"\textasciitilde{}"), ("^", r"\textasciicircum{}")):
        text = text.replace(old, new)
    return text


def _breakable(text) -> str:
    """Long file names: allow breaks after underscores."""
    return _tex(text).replace(r"\_", r"\_\allowbreak{}")


def _curation_latex(tables) -> list:
    lines = [
        r"\section{Curation}",
        "Each curated file keeps the rows of one catalogue that pass every rule, applied in the "
        "order below (cascade). A rule removes only rows still present after the previous ones.",
        r"\subsection{Rules}",
        r"{\footnotesize\begin{longtable}{L{3.0cm}L{4.6cm}L{6.4cm}L{1.6cm}}",
        r"\toprule \textbf{Rule} & \textbf{Meaning} & \textbf{Clauses (all must hold)} & "
        r"\textbf{Applies to} \\ \midrule \endhead",
        *[rf"{_breakable(i)} & {_tex(name)} & {_breakable(text)} & {_tex(units)} \\"
          for i, name, text, units in tables["rules"]],
        r"\bottomrule\end{longtable}}",
        r"\subsection{Rows removed per rule}",
    ]
    for section, steps in tables["cascade"].items():
        total = tables["inputs"][section]
        kept = total - sum(removed for _, _, removed, _ in steps)
        lines += [
            r"{\footnotesize\begin{longtable}{L{3.6cm}L{7.6cm}rr}",
            r"\toprule \textbf{" + _tex(section) + r"} & \textbf{Rule} & \textbf{Removed} & "
            r"\textbf{\% of input} \\ \midrule \endhead",
            rf"input & catalogue rows & {total:,} & 100.0 \\",
            *[rf"{_breakable(i)} & {_tex(name)} & {removed:,} & {pct:.1f} \\"
              for i, name, removed, pct in steps],
            r"\midrule kept & curated rows & " + f"{kept:,} & {100.0 * kept / (total or 1):.1f}"
            + r" \\",
            r"\bottomrule\end{longtable}}",
        ]
    lines += [
        r"\subsection{Curated files}",
        r"{\footnotesize\begin{longtable}{L{1.6cm}L{9.4cm}rrr}",
        r"\toprule \textbf{Section} & \textbf{Source catalogue} & \textbf{Input} & "
        r"\textbf{Kept} & \textbf{\%} \\ \midrule \endhead",
        *[rf"{_tex(section)} & {_breakable(name)} & {n_in:,} & {n_out:,} & {pct:.1f} \\"
          for section, name, n_in, n_out, pct in tables["files"]],
        r"\bottomrule\end{longtable}}",
    ]
    return lines


def build_latex(collected, figures, *, version, production_date, image_dir_name,
                curation=None) -> str:
    profile = _profile(collected)
    platform = _platform(collected)
    words = wording(collected)
    files = collected["files"]
    total = sum(f["rows"] for f in files)
    releases = sorted(collected["releases"])
    lines = [
        r"\documentclass[11pt,a4paper]{article}",
        r"\input{soba.sty}",
        r"\graphicspath{{" + image_dir_name + "/}}",
        r"\hypersetup{hidelinks}",
        r"\newcolumntype{L}[1]{>{\raggedright\arraybackslash}p{#1}}",
        r"\geometry{top=2.6cm,headheight=44pt,headsep=15pt}",
        r"\begin{document}",
        r"\begin{titlepage}\centering\vspace*{2cm}",
        r"\includegraphics[width=0.4\textwidth]{logo_soba.png}\par\vspace{2cm}",
        r"{\Huge \textbf{SOBA Project}\par}\vspace{1cm}",
        r"{\Large \textbf{Technical documentation for the "
        + _tex(platform.title_of(collected.get("mode")))
        + r" $\times$ " + _tex(profile["title_tex"]) + " " + words["noun"] + r"}\par}\vspace{2cm}",
        r"\textbf{Work Package 3: Datasets Preparation}\\\vspace{0.5cm}",
        r"\begin{minipage}{0.85\textwidth}\textbf{Scope:} " + _tex(words["scope"])
        + r"\end{minipage}",
        r"\vfill\begin{tabular}{ll}",
        r"\textbf{" + words["version"] + "} & " + _tex(version) + r" \\",
        rf"\textbf{{Date}} & {_tex(production_date)} \\",
        r"\textbf{Authors} & SOBA consortium \\",
        r"\textbf{Intended Audience} & internal \\",
        r"\end{tabular}\vspace{1cm}\end{titlepage}",
        r"\tableofcontents\newpage",
        r"\section{Overview}",
        _tex(words["scope"]) + " " + _tex(
            f"{len(files)} Parquet files, {total:,} rows, {profile['sections']} "
            f"{', '.join(releases)}."),
        r"\subsection{" + words["produced"] + "}",
        r"\begin{itemize}",
        *[r"\item " + _tex(item) for item in words["production"]],
        r"\end{itemize}",
        r"\subsection{Files}",
        r"{\footnotesize\begin{longtable}{L{11.2cm}rr}",
        r"\toprule \textbf{File} & \textbf{Rows} & \textbf{MB} \\ \midrule \endhead",
        *[rf"{_breakable(f['name'])} & {f['rows']:,} & {f['size_mb']:.0f} \\" for f in files],
        r"\midrule \textbf{Total} & " + f"{total:,}" + " & " +
        f"{sum(f['size_mb'] for f in files):.0f}" + r" \\",
        r"\bottomrule\end{longtable}}",
        *(_curation_latex(curation_tables(collected, curation)) if curation else []),
        r"\section{Columns}",
        "Fill rate over all files. The SAFE paths are empty when the product is not on the "
        "Ifremer archive (SAFEs are downloaded after curation only).",
        r"{\footnotesize\begin{longtable}{L{4.4cm}L{2.2cm}rL{7.0cm}}",
        r"\toprule \textbf{Column} & \textbf{Type} & \textbf{Fill \%} & \textbf{Description} "
        r"\\ \midrule \endhead",
        *[rf"{_breakable(name)} & {_tex(kind)} & {fill:.1f} & {_tex(desc)} \\"
          for name, kind, fill, desc in column_table(collected)],
        r"\bottomrule\end{longtable}}",
        r"\section{Flags and availability}",
        r"{\footnotesize\begin{longtable}{L{3.4cm}L{6.2cm}" + "r" * len(releases) + "}",
        r"\toprule \textbf{Flag} & \textbf{Meaning} & " +
        " & ".join(rf"\textbf{{{r}}}" for r in releases) + r" \\ \midrule \endhead",
        *[rf"{_breakable(flag)} & {_tex(desc)} & " + " & ".join(
            f"{cells[r][0]:,} ({cells[r][1]:.1f}\\%)" if flag != "rows" else f"{cells[r][0]:,}"
            for r in releases) + r" \\" for flag, desc, cells in flag_table(collected)],
        r"\bottomrule\end{longtable}}",
        *([r"\paragraph{Incidence angles out of band.} The s1-geometry estimates are "
           r"implausible for a small share of rows, mostly coarse estimates around 76$^\circ$S. "
           r"Their values are kept and flagged by \texttt{sar\_incidence\_out\_of\_band}; the "
           r"curation decides."]
          if collected.get("kind") != "curated" and platform.incidence_band
          else []),
        r"\section{Reference missions}",
        r"{\footnotesize\begin{longtable}{L{2.5cm}L{7.0cm}rr}",
        r"\toprule \textbf{Section} & \textbf{Mission} & \textbf{Rows} & \textbf{\%} \\ "
        r"\midrule \endhead",
        *[rf"{_tex(r)} & {_tex(src)} & {n:,} & {pct:.1f} \\"
          for r, src, n, pct in source_table(collected)],
        r"\bottomrule\end{longtable}}",
    ]
    for release in releases:
        lines += [
            r"\section{" + _tex(profile["section_title"](release)) + "}",
            r"\begin{figure}[H]\centering\includegraphics[width=\textwidth]{"
            + figures[f"map_{release}"].name + r"}\caption{" + release
            + r": rows per 2$^\circ$ cell.}\end{figure}",
            r"\begin{figure}[H]\centering\includegraphics[width=\textwidth]{"
            + figures[f"monthly_{release}"].name + r"}\caption{" + release
            + r": rows per month and " + _tex(platform.unit) + r".}\end{figure}",
            r"\begin{figure}[H]\centering\includegraphics[width=\textwidth]{"
            + figures[f"hist_{release}"].name + r"}\caption{" + release
            + r": distributions of the main columns.}\end{figure}",
        ]
    lines += [
        r"\section{Global attributes}",
        r"{\footnotesize\begin{longtable}{L{4.4cm}L{12cm}}",
        r"\toprule \textbf{Attribute} & \textbf{Value(s)} \\ \midrule \endhead",
        *[rf"{_tex(k)} & {_breakable(v)} \\" for k, v in _common_attrs(collected)],
        r"\bottomrule\end{longtable}}",
        r"\paragraph{Report.} Generated by soba\_reference\_repo "
        + _tex(library_version()) + " (iw\\_catalogue\\_report).",
        r"\end{document}",
    ]
    return "\n".join(lines) + "\n"


# ----------------------------------------------------------------------------- HTML

HTML_STYLE = """
:root{--bg:#fbfbf9;--fg:#1d2a2d;--muted:#5b6b6e;--line:#d8dcd9;--accent:#2a626d;--card:#fff}
@media (prefers-color-scheme: dark){:root{--bg:#141a1b;--fg:#e3e8e7;--muted:#9fb0b2;
--line:#2f3a3c;--accent:#7fc1cc;--card:#1b2324}}
body{margin:0;background:var(--bg);color:var(--fg);font:15px/1.5 system-ui,sans-serif}
main{max-width:1100px;margin:auto;padding:16px}
h1{font-size:1.6rem;margin:.6em 0 .2em}h2{border-bottom:2px solid var(--accent);
padding-bottom:.2em;margin-top:2em}.muted{color:var(--muted)}
.table{overflow-x:auto}table{border-collapse:collapse;width:100%;font-size:13px}
th,td{border-bottom:1px solid var(--line);padding:4px 8px;text-align:left;vertical-align:top}
td.n{text-align:right;font-variant-numeric:tabular-nums}code{word-break:break-all}
img{max-width:100%;height:auto;background:#fff;border-radius:4px}
.cards{display:flex;flex-wrap:wrap;gap:12px}.card{background:var(--card);border:1px solid
var(--line);border-radius:6px;padding:10px 14px}.card b{font-size:1.3rem;display:block}
"""


def _img(path) -> str:
    data = base64.b64encode(Path(path).read_bytes()).decode()
    return f'<img alt="{html.escape(Path(path).stem)}" src="data:image/png;base64,{data}">'


def _curation_html(tables) -> list:
    esc = html.escape
    parts = ["<h2>Curation</h2><p>Each curated file keeps the rows of one catalogue that pass "
             "every rule, applied in the order below (cascade).</p>",
             "<div class='table'><table><tr><th>Rule</th><th>Meaning</th>"
             "<th>Clauses (all must hold)</th><th>Applies to</th></tr>",
             *[f"<tr><td><code>{esc(i)}</code></td><td>{esc(name)}</td><td><code>{esc(text)}"
               f"</code></td><td>{esc(units)}</td></tr>"
               for i, name, text, units in tables["rules"]],
             "</table></div>"]
    for section, steps in tables["cascade"].items():
        total = tables["inputs"][section]
        kept = total - sum(removed for _, _, removed, _ in steps)
        parts += [f"<h3>{esc(section)}: rows removed per rule</h3><div class='table'><table>"
                  "<tr><th>Rule</th><th>Meaning</th><th>Removed</th><th>% of input</th></tr>",
                  f"<tr><td>input</td><td>catalogue rows</td><td class='n'>{total:,}</td>"
                  "<td class='n'>100.0</td></tr>",
                  *[f"<tr><td><code>{esc(i)}</code></td><td>{esc(name)}</td>"
                    f"<td class='n'>{removed:,}</td><td class='n'>{pct:.1f}</td></tr>"
                    for i, name, removed, pct in steps],
                  f"<tr><th>kept</th><th>curated rows</th><th class='n'>{kept:,}</th>"
                  f"<th class='n'>{100.0 * kept / (total or 1):.1f}</th></tr></table></div>"]
    parts += ["<h3>Curated files</h3><div class='table'><table><tr><th>Section</th>"
              "<th>Source catalogue</th><th>Input</th><th>Kept</th><th>%</th></tr>",
              *[f"<tr><td>{esc(section)}</td><td><code>{esc(name)}</code></td>"
                f"<td class='n'>{n_in:,}</td><td class='n'>{n_out:,}</td>"
                f"<td class='n'>{pct:.1f}</td></tr>"
                for section, name, n_in, n_out, pct in tables["files"]],
              "</table></div>"]
    return parts


def build_html(collected, figures, *, version, production_date, pdf_name=None,
               curation=None) -> str:
    esc = html.escape
    profile = _profile(collected)
    platform = _platform(collected)
    title = platform.title_of(collected.get("mode"))
    words = wording(collected)
    files = collected["files"]
    releases = sorted(collected["releases"])
    total = sum(f["rows"] for f in files)
    parts = [
        "<!doctype html><html lang='en'><head><meta charset='utf-8'>",
        "<meta name='viewport' content='width=device-width,initial-scale=1'>",
        f"<title>SOBA {esc(title.removeprefix('Sentinel-1 '))} "
        f"{esc(profile.get('short') or profile['stem'].split('_IW_')[1].split('_')[0])} "
        f"{'curated' if collected.get('kind') == 'curated' else 'catalogue'} "
        f"{esc(version)}</title><style>{HTML_STYLE}</style>",
        "</head><body><main>",
        f"<h1>{esc(title)} &times; {esc(profile['title'])} {esc(words['noun'])}</h1>",
        f"<p class='muted'>version {esc(version)} &middot; production {esc(production_date)}"
        f" &middot; report {date.today().isoformat()}"
        + (f" &middot; <a href='{esc(pdf_name)}'>PDF</a>" if pdf_name else "") + "</p>",
        f"<p>{esc(words['scope'])}</p>",
        "<div class='cards'>",
        f"<div class='card'><b>{total:,}</b>rows</div>",
        f"<div class='card'><b>{len(files)}</b>Parquet files</div>",
        *[f"<div class='card'><b>{collected['releases'][r]['flags']['rows']:,}</b>"
          f"rows {esc(r)}</div>" for r in releases],
        "</div>",
        f"<h2>{esc(words['produced'])}</h2><ul>",
        *[f"<li>{esc(item)}</li>" for item in words["production"]],
        "</ul>",
        *(_curation_html(curation_tables(collected, curation)) if curation else []),
        "<h2>Files</h2><div class='table'><table><tr><th>File</th><th>Rows</th>"
        "<th>MB</th></tr>",
        *[f"<tr><td><code>{esc(f['name'])}</code></td><td class='n'>{f['rows']:,}</td>"
          f"<td class='n'>{f['size_mb']:.0f}</td></tr>" for f in files],
        "</table></div><h2>Flags and availability</h2><div class='table'><table><tr>"
        "<th>Flag</th><th>Meaning</th>" + "".join(f"<th>{esc(r)}</th>" for r in releases)
        + "</tr>",
        *["<tr><td><code>" + esc(flag) + "</code></td><td>" + esc(desc) + "</td>" + "".join(
            f"<td class='n'>{cells[r][0]:,}" + ("" if flag == "rows" else
                                                 f" ({cells[r][1]:.1f}%)") + "</td>"
            for r in releases) + "</tr>" for flag, desc, cells in flag_table(collected)],
        "</table></div><h2>Reference missions</h2><div class='table'><table><tr>"
        "<th>Section</th><th>Mission</th><th>Rows</th><th>%</th></tr>",
        *[f"<tr><td>{esc(r)}</td><td>{esc(src)}</td><td class='n'>{n:,}</td>"
          f"<td class='n'>{pct:.1f}</td></tr>" for r, src, n, pct in source_table(collected)],
        "</table></div>",
    ]
    for release in releases:
        parts += [f"<h2>{esc(profile['section_title'](release))}</h2>",
                  *[_img(figures[f"{kind}_{release}"]) for kind in ("map", "monthly", "hist")]]
    parts += [
        "<h2>Columns</h2><div class='table'><table><tr><th>Column</th><th>Type</th>"
        "<th>Fill %</th><th>Description</th></tr>",
        *[f"<tr><td><code>{esc(n)}</code></td><td>{esc(k)}</td><td class='n'>{fill:.1f}</td>"
          f"<td>{esc(d)}</td></tr>" for n, k, fill, d in column_table(collected)],
        "</table></div><h2>Global attributes</h2><div class='table'><table>",
        *[f"<tr><td>{esc(k)}</td><td><code>{esc(v)}</code></td></tr>"
          for k, v in _common_attrs(collected)],
        "</table></div>",
        f"<p class='muted'>Generated by soba_reference_repo {esc(library_version())} "
        "(reports.grd_catalogue).</p></main></body></html>",
    ]
    return "\n".join(parts) + "\n"


# ----------------------------------------------------------------------------- driver

def _jsonable(collected) -> dict:
    releases = {}
    for release, agg in collected["releases"].items():
        releases[release] = {
            "flags": dict(agg["flags"]),
            "monthly": {s: dict(m) for s, m in agg["monthly"].items()},
            "hist": {k: v.tolist() for k, v in agg["hist"].items()},
            "hist_out_of_band": agg["hist_out_of_band"].tolist(),
            "sources": dict(agg["sources"]),
        }
    files = [{k: v for k, v in f.items() if k not in {"attrs", "types"}}
             for f in collected["files"]]
    return {"family": collected["family"], "kind": collected.get("kind"), "files": files,
            "releases": releases}


def build_report(paths, output_dir, *, version, production_date, compile_report=True,
                 miktex_bin=None, curation=None, platform: Platform | None = None) -> dict:
    """Figures, LaTeX (+ PDF) and HTML for the catalogue or curated ``paths`` of ``platform``
    (Sentinel-1 IW by default), which are of one SAR mode.

    ``curation`` (the ``soba_curate_dataset`` run manifest) adds the Curation section.
    """
    platform = platform or S1_IW
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    collected = collect(paths, platform)
    name = stem(collected)
    image_dir = output_dir / f"images_{name}"
    figures = plot_figures(collected, image_dir)
    stage_latex_assets(ASSET_DIR / "latex", output_dir)
    name = f"{name}_{version}"
    tex_path = output_dir / f"{name}.tex"
    tex_path.write_text(build_latex(collected, figures, version=version,
                                    production_date=production_date,
                                    image_dir_name=image_dir.name, curation=curation),
                        encoding="utf-8")
    pdf_path = None
    if compile_report:
        pdf_path = compile_pdf(output_dir, name, miktex_bin)
        purge_latex_byproducts(output_dir, name)
    html_path = output_dir / f"{name}.html"
    html_path.write_text(build_html(collected, figures, version=version,
                                    production_date=production_date,
                                    pdf_name=pdf_path.name if pdf_path else None,
                                    curation=curation),
                         encoding="utf-8")
    summary = _jsonable(collected)
    if curation:
        summary["curation"] = curation_tables(collected, curation)
    json_name = (f"{platform.json_prefix}_curated_report.json" if collected["kind"] == "curated"
                 else f"{platform.json_prefix}_catalogue_report.json")
    (output_dir / json_name).write_text(json.dumps(summary, indent=1) + "\n")
    return {"tex": tex_path, "pdf": pdf_path, "html": html_path, "figures": figures}


def _mode_of(path, platform) -> str | None:
    try:
        return describe_file(path, platform)["mode"]
    except ValueError:
        return None


def build_reports(paths, output_dir, *, platform: Platform | None = None, curation=None,
                  **kwargs) -> list:
    """One report per SAR mode of ``paths``: one for Sentinel-1 IW, one per beam family for RCM.

    Several modes at once go to ``<output_dir>/<mode>/``, a single one to ``output_dir``; each gets
    the sources of the curation manifest that are of its mode. Returns the ``build_report``
    results, each with its ``mode``.
    """
    platform = platform or S1_IW
    output_dir = Path(output_dir)
    groups = defaultdict(list)
    for path in sorted(paths, key=lambda p: Path(p).name):
        groups[describe_file(path, platform)["mode"]].append(path)
    results = []
    for mode, group in sorted(groups.items()):
        part = None if curation is None else {
            **curation, "sources": [source for source in curation.get("sources", [])
                                    if _mode_of(source["path"], platform) in (mode, None)]}
        target = output_dir / mode if len(groups) > 1 else output_dir
        results.append({**build_report(group, target, curation=part, platform=platform,
                                       **kwargs), "mode": mode})
    return results


def cli(argv=None, *, platform: Platform | None = None, prog=None, description=None) -> int:
    """The command of a platform's report: ``soba_iw_catalogue_report``, ``soba_rcm_...``."""
    platform = platform or S1_IW
    parser = argparse.ArgumentParser(prog=prog, description=description or __doc__.splitlines()[0])
    parser.add_argument("catalogues", nargs="+", type=Path,
                        help=f"{platform.title_of('')} catalogue or curated Parquet files (SWOT, "
                             "altimeters or scatterometers, one family) or directories holding "
                             "them; one report per SAR mode")
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--version", required=True,
                        help="catalogue or curated dataset version, e.g. 0.1")
    parser.add_argument("--production-date", default=date.today().strftime("%Y%m%d"))
    parser.add_argument("--no-compile", action="store_true", help="skip the PDF step")
    parser.add_argument("--miktex-bin", type=Path, default=None)
    parser.add_argument("--curation-manifest", type=Path, default=None,
                        help="manifest.json of the soba_curate_dataset run (curated files): "
                             "adds the Curation section")
    args = parser.parse_args(argv)
    paths = []
    for item in args.catalogues:
        paths += sorted(item.glob("*.parquet")) if item.is_dir() else [item]
    results = build_reports(paths, args.output_dir, platform=platform, version=args.version,
                            production_date=args.production_date,
                            compile_report=not args.no_compile, miktex_bin=args.miktex_bin,
                            curation=json.loads(args.curation_manifest.read_text())
                            if args.curation_manifest else None)
    for result in results:
        for key in ("tex", "pdf", "html"):
            print(f"{key.upper():5s} {result[key]}")
    return 0


def main(argv=None) -> int:
    return cli(argv)


if __name__ == "__main__":
    raise SystemExit(main())

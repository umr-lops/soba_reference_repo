"""What the SOBA parquet format specification requires, kept in one place.

Source: https://soba.ifremer.fr/parquet_format_specification.html (``parquet_format_spec.py`` of
soba-dataflux-overview). Update this module when the spec changes.
"""

from __future__ import annotations

import re

SPEC_VERSION = "1.9.0"

# <refproductname> of the file names (spec, naming convention). SWOT carries the release of the
# run (D0, D2, ...).
REF_PRODUCTS = (
    "KNMI-HSCAT-HY2-25km",
    "KNMI-ASCAT-METOP-12.5km",
    "KNMI-ASCAT-METOP-25KM",
    "KNMI-ASCAT-METOP-5.7KM",
    "CMEMS-WAV-L3-ALTI-TAC",
    "CCI-SEASTATE-ALTI-L2P-V4",
    "CCI-SEA-STATE-ALTI-L2-V5",
    "CMEMS-ALTI-L3-VAVH",
    "CMEMS-INSITU_013_030-BUOYS-HISTORY",
    "NOAA-NDBC-BUOYS-STDMET-TXT",
    "NOAA-NDBC-BUOYS-CWIND-TXT",
    # The CERSAT/SIAM daily files of the CMEMS in situ wave collection (soba_matchups buoy_waves).
    "INSITU_CMEMS_WAVE_CERSAT",
)
SWOT_PRODUCT_RE = re.compile(r"PODAAC-SWOT-KARIN-L2-WINDWAVE-[A-Za-z0-9]+")


def is_spec_product(name: str) -> bool:
    """Whether ``name`` is a ``<refproductname>`` of the spec list."""
    return name in REF_PRODUCTS or SWOT_PRODUCT_RE.fullmatch(name) is not None


# Mandatory columns of the co-aligned catalogue tables; curated datasets have the same status.
# ``ref_param[_1,2,...N]`` is named per dataset (e.g. windspeed_scat): not listed.
WV_CATALOGUE_COLUMNS = (
    "primary_key", "sar_time", "sar_incidence_angle", "sar_elevation_angle",
    "sar_ground_heading", "sar_distance_to_coast", "sar_path_ocn", "sar_path_slc",
    "sar_safe_slc", "sar_safe_ocn", "ref_lon", "ref_lat", "ref_time", "ref_flag", "ref_id",
    "legacy_usage", "ref_source", "class_1", "pos_1",
)
IW_CATALOGUE_COLUMNS = (
    "primary_key", "sar_time", "sar_incidence_angle", "sar_elevation_angle",
    "sar_ground_heading", "sar_distance_to_along_track_edge", "sar_distance_to_cross_track_edge",
    "sar_path_ocn", "sar_path_slc", "sar_path_grd", "sar_safe_grd", "sar_safe_slc",
    "sar_safe_ocn", "ref_lon", "ref_lat", "ref_time", "ref_id", "sea_ice_concentration",
    "bathymetry", "ref_distance_to_coast", "WW3_Hs", "ECMWF_Wind_Speed",
    "ECMWF_Wind_Direction", "imerg_rainrate",
)
# The spec has WV and IW tables; EW and SM products are SAFE-level like IW.
CATALOGUE_COLUMNS = {
    "WV": WV_CATALOGUE_COLUMNS, "IW": IW_CATALOGUE_COLUMNS,
    "EW": IW_CATALOGUE_COLUMNS, "SM": IW_CATALOGUE_COLUMNS,
}
# <S1X> of the file names: a Sentinel-1 unit.
S1_MISSION_RE = re.compile(r"S1[A-D]")

# --------------------------------------------------------------------------------------------
# RCM (RADARSAT Constellation Mission): DRAFT, not in the published specification (1.9.0).
# The proposal for the specification owner is docs/rcm_spec_draft.md; keep both in step.
# The patterns are groups, so their ``.pattern`` can be put inside a larger expression.
# --------------------------------------------------------------------------------------------
# <S1X> of an RCM file: a satellite of the constellation (``missions.UNIT_RE``: any mission).
RCM_MISSION_RE = re.compile(r"RCM[1-3]")
# <sarmode> of an RCM file: the family of the beam (``rcm_beam_family``), not the beam itself. The
# beams are many and new ones appear, so the families are a pattern, not a list: fine, spotlight
# and quad-pol beams (3M, 5M, 16M, FSL, QP) or ScanSAR beams (SC30M, SC50M, SC100M, SCLN, SCSD),
# each with an optional variant (CP compact, HV, HIPRF high PRF).
RCM_SAR_MODE_RE = re.compile(
    r"(?:(?:\d+M|FSL|QP)(?:CP|HV)?|SC(?:\d+M|LN|SD)(?:CP|HV|HIPRF|HIPRFCP)?)")
# The IW table (a RCM row is one reference point and one GRD product) and the beam, which the
# file name only gives as a family. sar_path_ocn, sar_path_slc, sar_safe_ocn and sar_safe_slc
# are columns of the table but always empty (null): RCM has no OCN or SLC product.
RCM_CATALOGUE_COLUMNS = (*IW_CATALOGUE_COLUMNS, "sar_beam")
RCM_EMPTY_COLUMNS = ("sar_path_ocn", "sar_path_slc", "sar_safe_ocn", "sar_safe_slc")


def is_rcm_mode(mode) -> bool:
    """Whether ``mode`` is a ``<sarmode>`` of RCM files (False for anything but such a string)."""
    return isinstance(mode, str) and RCM_SAR_MODE_RE.fullmatch(mode) is not None


def catalogue_columns(mode: str) -> tuple:
    """The mandatory columns of the catalogue table of a ``<sarmode>``."""
    return RCM_CATALOGUE_COLUMNS if is_rcm_mode(mode) else CATALOGUE_COLUMNS[mode]


def rcm_beam_family(beam: str) -> str:
    """The ``<sarmode>`` of an RCM beam mnemonic: the beam without its variant.

    Trailing digits are the beam number of the fine and spotlight modes (``3m32`` -> ``3M``,
    ``16mcp9`` -> ``16MCP``); the trailing letter of a ScanSAR beam is its variant (``sc50md`` ->
    ``SC50M``, ``sclna`` -> ``SCLN``, ``sc100mhva`` -> ``SC100MHV``).
    """
    low = beam.lower()
    family = low.rstrip("0123456789")
    if family.startswith("sc") and family == low:
        family = family[:-1]
    return family.upper()


def rcm_beam_patterns(family: str) -> list:
    """``fnmatch`` patterns (recipe ``beams``) selecting exactly the beams of one family.

    The inverse of ``rcm_beam_family``: a ScanSAR family is followed by its variant letter
    (``SC50M`` -> ``sc50m?``), the others by the beam number (``16M`` -> ``16m[0-9]*``).
    """
    low = family.lower()
    return [low + "?"] if low.startswith("sc") else [low + "[0-9]*"]


def spec_label(mode: str) -> str:
    """The specification a ``<sarmode>`` is checked against, for the reports."""
    return f"{SPEC_VERSION} + RCM draft" if is_rcm_mode(mode) else SPEC_VERSION


# Optional in every dataset (spec 1.5.0 dropped them); checked when present.
OPTIONAL_POSITION_COLUMNS = ("sar_lat", "sar_lon")

# Global attributes mandatory in every SOBA parquet; plus ``source <ref>`` (scat, alti, swot...).
GLOBAL_ATTRIBUTES = (
    "source ancillary datasets", "library used to produce the parquet", "library version",
    "creation date",
)
SOURCE_ATTRIBUTE_RE = re.compile(r"source \S+")  # "source scat", not "source ancillary datasets"
CURATED_ATTRIBUTE = "source_catalogue_dataset"

MIN_KEY_DECIMALS = 2  # ref_lon / ref_lat in primary_key

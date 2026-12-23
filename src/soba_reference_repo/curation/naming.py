"""Catalogue and curated file names.

The name patterns of the catalogues each recipe takes, the product of a catalogue name and the
curated name (``curated_filename``), whose dates are the first and last SAR dates kept
(``curated_sar_bounds``).
"""

from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path

import pandas as pd

from soba_reference_repo import missions

_CATALOGUE_PRODUCT = re.compile(
    missions.UNIT_RE.pattern + r"_coaligned_catalogue_[A-Z0-9]+_[^_]+_[^_]+_[^_]+_[A-Z]{2}_"
    r"(?P<product>.+)_\d+\.\d+\.parquet$"
)


# WV x altimeter coaligned catalogue filenames carry full timestamps
# (YYYYMMDDTHHMMSS) in the start/stop/production slots and a CCI or CMEMS
# product token. Example:
#   S1A_..._WV_20191001T005910_20260629T193043_20261018T022921_SV_CMEMS-ALTI-L3-VAVH_1.0.parquet
S1_WV_ALTI_NAME_RE = re.compile(
    r"(S1[A-D])_coaligned_catalogue_(WV)_(\d{8}T\d{6})_(\d{8}T\d{6})_(\d{8}T\d{6})_"
    r"(SV|DV|SH|DH)_([A-Za-z0-9][A-Za-z0-9._-]*)_(\d+\.\d+)\.parquet"
)

# IW catalogues (coalign/iw.py): dates YYYYMMDD; the product is the <refproductname>, e.g.
#   S1A_coaligned_catalogue_IW_20141006_20251231_20261203_DV_CCI-SEA-STATE-ALTI-L2-V5_0.1.parquet
#   S1C_..._IW_20250327_20261116_20261202_DV_PODAAC-SWOT-KARIN-L2-WINDWAVE-D0_0.1.parquet
S1_IW_NAME_RE = re.compile(
    r"(S1[A-D])_coaligned_catalogue_(IW)_(\d{8})_(\d{8})_(\d{8})_"
    r"(SV|DV|SH|DH)_([A-Za-z0-9][A-Za-z0-9.-]*)_(\d+\.\d+)\.parquet"
)
# WV catalogues of the wave buoy reference (coalign/products.py): dates YYYYMMDD and a product name
# with underscores, e.g.
#   S1A_coaligned_catalogue_WV_20250106_20251224_20261211_SV_INSITU_CMEMS_WAVE_CERSAT_0.1.parquet
S1_WV_BUOY_NAME_RE = re.compile(
    r"(S1[A-D])_coaligned_catalogue_(WV)_(\d{8})_(\d{8})_(\d{8})_"
    r"(SV|DV|SH|DH)_(INSITU_[A-Za-z0-9_.-]*[A-Za-z0-9])_(\d+\.\d+)\.parquet"
)
# Point catalogues of every mission (rows of reference points in GRD scenes: S1 IW, the RCM beam
# families), e.g. RCM3_coaligned_catalogue_SCLN_20251120_20251122_20261221_DH_<product>_0.1.parquet;
# ``_point_match`` also checks that the satellite and the mode are of one mission.
POINT_NAME_RE = re.compile(
    r"(" + missions.UNIT_RE.pattern + r")_coaligned_catalogue_("
    + missions.POINT_MODE_RE.pattern + r")_(\d{8})_(\d{8})_(\d{8})_"
    r"(SV|DV|SH|DH)_([A-Za-z0-9][A-Za-z0-9.-]*)_(\d+\.\d+)\.parquet"
)


def _point_match(name):
    """The ``POINT_NAME_RE`` match of a catalogue name whose satellite and mode go together."""
    match = POINT_NAME_RE.fullmatch(name)
    if match and missions.of_unit(match.group(1)) is missions.of_mode(match.group(2)):
        return match
    return None


def _parse_catalogue_date(value):
    """Return the YYYYMMDD part of a catalogue date (YYYYMMDD or YYYYMMDDTHHMMSS)."""
    if len(value) == 8:
        parsed = datetime.strptime(value, "%Y%m%d")
    elif len(value) == 15 and value[8] == "T":
        parsed = datetime.strptime(value, "%Y%m%dT%H%M%S")
    else:
        raise ValueError(f"invalid catalogue date: {value}")
    return parsed.date().strftime("%Y%m%d")


def curated_sar_bounds(frame):
    """Return the (start, stop) YYYYMMDD SAR dates actually present in a curated frame.

    Per the SOBA naming convention, the curated ``startdate``/``stopdate`` are the
    first and last SAR starting dates *within the curated dataset*, so these are
    derived from the real (post-filter) ``sar_time`` values rather than the source
    catalogue's filename coverage.
    """
    if "sar_time" not in frame.columns:
        raise ValueError("cannot derive curated filename dates: missing sar_time column")
    times = pd.to_datetime(frame["sar_time"], utc=True, errors="coerce").dropna()
    if times.empty:
        raise ValueError("cannot derive curated filename dates: no valid sar_time")
    return times.min().strftime("%Y%m%d"), times.max().strftime("%Y%m%d")


def _curated_filename_parts(source_path):
    """Validate the source catalogue filename and return its identity groups."""
    name = Path(source_path).name
    match = (S1_WV_ALTI_NAME_RE.match(name) or _point_match(name)
             or S1_WV_BUOY_NAME_RE.fullmatch(name)) or re.fullmatch(
        r"(S1[A-D])_coaligned_catalogue_(WV)_(\d{8})_(\d{8})_(\d{8})_"
        r"(SV|DV|SH|DH)_([A-Za-z0-9][A-Za-z0-9.-]*)_(\d+\.\d+)\.parquet",
        name,
    )
    if match is None:
        raise ValueError(f"invalid WV, IW or RCM catalogue filename: {name}")
    return match.groups()


def _validate_curated_run(production_date, version):
    if not isinstance(production_date, str) or not re.fullmatch(r"[0-9]{8}", production_date):
        raise ValueError("production_date must use YYYYMMDD")
    try:
        datetime.strptime(production_date, "%Y%m%d")
    except ValueError as error:
        raise ValueError("invalid production_date") from error
    if not isinstance(version, str) or not re.fullmatch(r"[0-9]+\.[0-9]+", version):
        raise ValueError("version must use X.Y")


def curated_filename(source_path, production_date, version, override_dates=None):
    """Build the Curated filename, retaining the source product identity.

    ``override_dates`` (a ``(start, stop)`` YYYYMMDD pair) overrides the source
    catalogue's filename coverage; when omitted the source coverage is used.
    """
    mission, mode, start, stop, source_date, polarization, product, _ = (
        _curated_filename_parts(source_path)
    )
    _validate_curated_run(production_date, version)
    if override_dates is None:
        start_d = _parse_catalogue_date(start)
        stop_d = _parse_catalogue_date(stop)
    else:
        start_d, stop_d = _parse_catalogue_date(override_dates[0]), _parse_catalogue_date(
            override_dates[1]
        )
    _parse_catalogue_date(source_date)
    if start_d > stop_d:
        raise ValueError("catalogue startdate must not exceed stopdate")
    return (
        f"{mission}_curated_{mode}_{start_d}_{stop_d}_{production_date}_"
        f"{polarization}_{product}_{version}.parquet"
    )

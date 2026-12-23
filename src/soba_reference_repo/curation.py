"""Per-catalogue quality curation (catalogue -> curated) and persisted Arrow stages.

WV catalogues (SWOT, HSCAT, altimeters, wave buoys) and, with ``mode = "IW"`` in the recipe, the IW
catalogues of ``coalign/iw.py`` (SWOT KaRIn, altimeters). IW catalogues can hold tens of millions
of rows: when every rule is row-wise (no ``imagette_circstd_le``), a catalogue is curated batch by
batch and never loaded whole.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
import tomllib
from datetime import datetime
from pathlib import Path
from copy import deepcopy

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

from .quality_disclaimers import flagged_safe_mask

# Spec global attributes (section "Global attributes", mandatory for any SOBA parquet).
LIBRARY = "soba_reference_repo"
# The reference kind of ``source <kind>``, from the start of the reference product name.
# (coalign/catalogue.py keeps the same table for the catalogues it writes.)
REFERENCE_KIND = {"KNMI": "scat", "CMEM": "alti", "CCI-": "alti", "SWOT": "swot", "PODA": "swot",
                  "INSI": "buoy"}
# Catalogues made before the coalign builder do not list their ancillary sources: they are read
# from the columns those sources added.
ANCILLARY_COLUMNS = (
    (("class_1", "class"), "class: TenGeoP SAR Sentinel-1 surface roughness classification"),
    (("imerg_rainrate",), "rain: IMERG NASA GPM rain rate"),
    (("ECMWF_Wind_Speed", "ecmwf_wind_speed"), "wind: ECMWF operational forecast 10 m wind"),
    (("ERA5_Wind_Speed",), "wind: ERA5 reanalysis 10 m wind"),
    (("WW3_Hs", "ww3_swh", "ww3_hs"), "sea state: WAVEWATCH III"),
    (("bathymetry",), "bathymetry: GEBCO"),
    (("sea_ice_concentration",), "sea ice: sea ice concentration"),
)
_CATALOGUE_PRODUCT = re.compile(
    r"S1[A-D]_coaligned_catalogue_[A-Z]{2}_[^_]+_[^_]+_[^_]+_[A-Z]{2}_(?P<product>.+)_\d+\.\d+\.parquet$"
)


def curated_global_attributes(source_path, metadata, table, production_date=None) -> dict:
    """The spec global attributes of a curated file made from the catalogue ``source_path``.

    ``source_catalogue_dataset`` names the catalogue. ``source <kind>`` and ``source ancillary
    datasets`` are kept from the catalogue; for catalogues made before the coalign builder they
    come from the older keys (``source_ref``, HSCAT ``utils_meta`` attrs) or the columns. The
    library is this one (it produces the curated file); the catalogue's own version is kept as
    ``source catalogue library version``. ``creation date`` is the run's production date.
    """
    from .pdf_support import library_version

    meta = {k.decode(): v.decode() for k, v in (metadata or {}).items()
            if not k.startswith(b"ARROW") and k != b"pandas"}
    try:
        utils = json.loads(meta.get("utils_meta", "{}")).get("attrs", {})
    except ValueError:
        utils = {}
    name = Path(source_path).name
    found = _CATALOGUE_PRODUCT.match(name)
    product = found["product"] if found else ""
    kind = next((k for k, v in meta.items() if k.startswith("source ")
                 and k not in ("source ancillary datasets", "source catalogue library version")),
                None)
    if kind is not None:
        source_key, source = kind, meta[kind]
    else:
        source_key = f"source {REFERENCE_KIND.get(product[:4], 'ref')}"
        source = meta.get("source_ref") or utils.get("source ref")
        if not source and "ref_source" in table.column_names:
            source = ", ".join(sorted({str(v) for v in table.column("ref_source").to_pylist()
                                       if v is not None}))
        source = source or product
    if "source ancillary datasets" in meta:
        ancillary = meta["source ancillary datasets"]
    else:
        ancillary = ", ".join(text for columns, text in ANCILLARY_COLUMNS
                              if any(c in table.column_names for c in columns))
    attributes = {
        "source_catalogue_dataset": name,
        source_key: source,
        "source ancillary datasets": ancillary or "none",
        "library used to produce the parquet": LIBRARY,
        "library version": library_version(),
        "creation date": str(production_date or datetime.now().strftime("%Y%m%d")),
    }
    if meta.get("library version"):
        attributes["source catalogue library version"] = meta["library version"]
    return attributes


_DEFAULT_SPEC = (
    ("sea_proxy", "S1 land and coast proxy", [
        ["oswLandCoverage", "eq", 0], ["sar_distance_to_coast", "gt", 0],
    ]),
    ("no_dynamic_ice", "dynamic ice == 0", [["swot_dynamic_ice_flag", "eq", 0]]),
    ("time_present", "time delta present", [["ref_time_delta", "present"]]),
    ("karin_positive", "SWOT KaRIn Hs > 0", [["ref_mean_hs_karin", "gt", 0]]),
    ("ocn_positive", "S1 OCN Hs > 0", [["oswTotalHs", "gt", 0]]),
    ("altimeter_positive", "nearest altimeter Hs > 0", [["ref_hs_alti_closest", "gt", 0]]),
    ("ww3_positive", "WW3 Hs > 0", [["ww3_hs", "gt", 0]]),
    ("classification_present", "classification present", [["prob_1", "ge", 0]]),
    ("time_under_two_hours", "time delta < 2 h", [["ref_time_delta", "lt", 7200]]),
    ("full_overlap", "full overlap", [["overlap_pct", "ge", 100]]),
    ("imerg_rain", "no IMERG rain", [["max_rainrate_IMERG", "le", 0]]),
    ("no_swot_rain_flag", "SWOT rain flag == 0", [["swot_rain_flag", "eq", 0]]),
    ("accepted_classes", "S1 accepted classes", [
        ["class_1", "in", ["AF", "BS", "MCC", "OF", "POS", "RC", "WS"]],
    ]),
)
DEFAULT_SWOT_RULES = tuple(
    {"id": identifier, "name": name, "clauses": clauses, "enabled": True}
    for identifier, name, clauses in _DEFAULT_SPEC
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
MODES = ("WV", "IW")
# Rows read at a time when a catalogue is curated batch by batch.
BATCH_ROWS = 2_000_000
_DATE = r"\d{4}-\d{2}-\d{2}"
_DATE_FORMATS = {10: "%Y-%m-%d", 19: "%Y-%m-%dT%H:%M:%S"}

# Reference filenames identify the altimeter that produced the row:
# * CMEMS ALTI-L3-VAVH : ``global_vavh_l3_rt_<token>_<start>_<stop>_<gen>.nc``
#   (cfo = CFOSAT, h2b = HaiYang-2B, c2 = CryoSat-2, al = SARAL, j3 = Jason-3,
#   h2c = HaiYang-2C, s3a/s3b/s6a/swon, ...)
# * CCI SeaState L2P   : ``SEASTATE-L2P-SWH-<satellite>-<timestamp>-fv01.nc``
# The ``not_in_window_for`` clause takes plain-English prefixes of these names
# (e.g. ``global_vavh_l3_rt_cfo_`` or ``SEASTATE-L2P-SWH-CFOSAT-``) as regexes.


def resolve_rules(overrides, include_defaults=True, defaults=None):
    """Resolve ordered rule overrides over a caller-selected default set."""
    base_rules = DEFAULT_SWOT_RULES if defaults is None else defaults
    rules = deepcopy(list(base_rules) if include_defaults else [])
    indices = {rule["id"]: index for index, rule in enumerate(rules)}
    seen = set()
    for override in overrides:
        _keys(override, {"id", "name", "clauses", "enabled"}, {"id"})
        identifier = override["id"]
        if not isinstance(identifier, str) or not identifier or identifier in seen:
            raise ValueError(f"duplicate or invalid rule id: {identifier!r}")
        seen.add(identifier)
        if identifier not in indices and not {"name", "clauses"} <= override.keys():
            raise ValueError(f"new rule {identifier} requires name and clauses")
        if "name" in override and (not isinstance(override["name"], str) or not override["name"]):
            raise ValueError("rule name must be nonempty")
        if "enabled" in override and not isinstance(override["enabled"], bool):
            raise ValueError("enabled must be boolean")
        if "clauses" in override:
            if not isinstance(override["clauses"], list) or not override["clauses"]:
                raise ValueError("clauses must be nonempty")
            for clause in override["clauses"]:
                _validate_clause(clause)
        if identifier in indices:
            rules[indices[identifier]].update(deepcopy(override))
        else:
            rules.append({**deepcopy(override), "enabled": override.get("enabled", True)})
            indices[identifier] = len(rules) - 1
    validate_rule_order(rules)
    return rules


def validate_rule_order(rules):
    """Group statistics must see all and only the preceding eligible rows."""
    active = [rule for rule in rules if rule.get("enabled", True)]
    for index, rule in enumerate(active):
        for clause in rule["clauses"]:
            _validate_clause(clause)
            if clause[1] == "imagette_circstd_le" and (
                len(rule["clauses"]) != 1 or index != len(active) - 1
            ):
                raise ValueError("imagette_circstd_le must be the sole clause of the "
                                 "last enabled rule")


def validate_filter_columns(columns, rules):
    """Check active source operands even when earlier rules select no rows."""
    for rule in rules:
        if not rule.get("enabled", True):
            continue
        for clause in rule["clauses"]:
            if clause[1] == "qd_flagged":
                required = list(clause[2])
            else:
                required = [clause[0]]
                if clause[1] in {"abs_diff_le", "angle_diff_le", "rel_diff_le",
                                 "imagette_circstd_le", "not_in_window_for"}:
                    required.append(clause[2][0])
            for name in required:
                if name not in columns:
                    raise ValueError(f"missing filter column: {name}")


def _keys(value, allowed, required=()):
    if not isinstance(value, dict):
        raise ValueError("expected a TOML table")
    unknown = value.keys() - allowed
    missing = set(required) - value.keys()
    if unknown or missing:
        raise ValueError(f"unknown keys {sorted(unknown)}; missing keys {sorted(missing)}")


def _validate_clause(clause):
    if not isinstance(clause, list) or len(clause) not in (2, 3):
        raise ValueError(f"invalid clause: {clause!r}")
    column, operation = clause[:2]
    if not isinstance(column, str) or not column:
        raise ValueError("clause column must be a nonempty string")
    if operation == "present" and len(clause) == 2:
        return
    if operation == "qd_flagged" and len(clause) == 3 and isinstance(clause[2], list) and all(
        isinstance(value, str) and value for value in clause[2]
    ):
        return
    if (operation in ("in", "not_in") and len(clause) == 3 and isinstance(clause[2], list)
            and clause[2]):
        values = clause[2]
        if all(isinstance(value, str) for value in values):
            return
        if all(type(value) in (int, float) and math.isfinite(float(value)) for value in values):
            return
    if operation in {"date_gt", "date_lt"} and len(clause) == 3 and isinstance(clause[2], str):
        # A date, or a date and time (UTC), e.g. "2020-06-30T12:00:00" (IPF 003.31).
        if not re.fullmatch(_DATE + r"(T\d{2}:\d{2}:\d{2})?", clause[2]):
            raise ValueError(f"{operation} requires a YYYY-MM-DD date or YYYY-MM-DDTHH:MM:SS")
        try:
            datetime.strptime(clause[2], _DATE_FORMATS[len(clause[2])])
        except ValueError as error:
            raise ValueError(f"invalid {operation} date") from error
        return
    if operation in {"abs_diff_le", "angle_diff_le", "rel_diff_le",
                     "imagette_circstd_le"} and len(clause) == 3:
        comparison = clause[2]
        valid_tolerance = (
            isinstance(comparison, list)
            and len(comparison) == 2
            and isinstance(comparison[0], str)
            and bool(comparison[0])
            and type(comparison[1]) in (int, float)
            and math.isfinite(float(comparison[1]))
            and comparison[1] >= 0
        )
        if valid_tolerance and (
            operation != "angle_diff_le" or comparison[1] <= 180
        ):
            return
    if operation == "metric_abs_lt" and len(clause) == 3:
        spec = clause[2]
        if (isinstance(spec, list) and len(spec) == 3
                and isinstance(spec[0], str) and spec[0]
                and isinstance(spec[1], str) and spec[1]
                and type(spec[2]) in (int, float) and math.isfinite(float(spec[2]))
                and spec[2] > 0):
            return
    if operation == "not_in_window_for" and len(clause) == 3:
        window = clause[2]
        if (isinstance(window, list) and len(window) == 4
                and isinstance(window[0], str) and bool(window[0])
                and isinstance(window[1], list)
                and window[1]
                and all(isinstance(pattern, str) and pattern for pattern in window[1])
                and all(
                    isinstance(bound, str) and _is_valid_yyyymmdd(bound)
                    for bound in (window[2], window[3])
                )
                and window[2] < window[3]):
            for pattern in window[1]:
                try:
                    re.compile(pattern)
                except re.error:
                    raise ValueError(f"invalid filter operation or operand: {clause!r}")
            return
    if (operation in ("eq", "gt", "ge", "lt", "le", "eq_or_missing") and len(clause) == 3
            and type(clause[2]) in (int, float) and math.isfinite(float(clause[2]))):
        return
    raise ValueError(f"invalid filter operation or operand: {clause!r}")


def _is_valid_yyyymmdd(value):
    try:
        datetime.strptime(value, "%Y-%m-%d")
    except ValueError:
        return False
    return True


def read_recipe(path):
    """Load and validate a SWOT recipe without writing files."""
    path = Path(path).resolve()
    with path.open("rb") as stream:
        recipe = tomllib.load(stream)
    _keys(
        recipe,
        {
            "reference", "reference_variable", "output_dir", "production_date",
            "version", "compile", "report", "catalogues", "quality_disclaimers",
            "rename_columns", "mode", "metric_tables",
        },
        {"reference", "output_dir", "production_date", "version", "catalogues"},
    )
    if "report" in recipe and not isinstance(recipe["report"], bool):
        raise ValueError("report must be boolean")
    if "quality_disclaimers" in recipe and not isinstance(
        recipe["quality_disclaimers"], (str, dict)
    ):
        raise ValueError("quality_disclaimers must be a path or a mapping")
    if "rename_columns" in recipe:
        rename = recipe["rename_columns"]
        if (not isinstance(rename, dict)
                or not all(isinstance(k, str) and isinstance(v, str)
                           and k and v for k, v in rename.items())):
            raise ValueError("rename_columns must map nonempty strings to nonempty strings")
    if recipe["reference"] not in {"swot", "scat", "altimeter", "buoy"}:
        raise ValueError(
            f"unsupported reference: {recipe['reference']!r}; "
            "supported: swot, scat, altimeter, buoy"
        )
    recipe.setdefault("mode", "WV")
    if recipe["mode"] not in MODES:
        raise ValueError(f"unsupported mode: {recipe['mode']!r}; supported: {', '.join(MODES)}")
    iw = recipe["mode"] == "IW"
    if iw and recipe["reference"] not in {"swot", "altimeter", "scat"}:
        raise ValueError("IW recipes support reference = 'swot', 'altimeter' or 'scat'")
    if recipe["reference"] == "swot":
        recipe.setdefault("reference_variable", "swh")
        if recipe["reference_variable"] != "swh":
            raise ValueError("SWOT WV supports only reference_variable = 'swh'")
    elif recipe["reference"] == "scat" and not iw:  # IW curation keeps both wind columns
        if "reference_variable" not in recipe:
            raise ValueError(
                "HSCAT recipes require reference_variable = "
                "'windspeed' or 'winddirection'"
            )
        if (not isinstance(recipe["reference_variable"], str)
                or recipe["reference_variable"] not in {"windspeed", "winddirection"}):
            raise ValueError("HSCAT reference_variable must be 'windspeed' or 'winddirection'")
    date = recipe["production_date"]
    if not isinstance(date, str) or not re.fullmatch(r"[0-9]{8}", date):
        raise ValueError("production_date must use YYYYMMDD")
    try:
        datetime.strptime(date, "%Y%m%d")
    except ValueError as error:
        raise ValueError("invalid production_date") from error
    if (not isinstance(recipe["version"], str)
            or not re.fullmatch(r"[0-9]+\.[0-9]+", recipe["version"])):
        raise ValueError("version must use X.Y")
    if not isinstance(recipe.get("compile", False), bool):
        raise ValueError("compile must be boolean")
    if not isinstance(recipe["output_dir"], str):
        raise ValueError("output_dir must be a path")
    recipe.setdefault("compile", False)
    recipe["output_dir"] = (path.parent / recipe["output_dir"]).resolve()
    if any(char in str(recipe["output_dir"]) for char in ("|", "\n", "\r")):
        raise ValueError("unsafe output directory for LaTeX report")
    if recipe["output_dir"].exists():
        raise FileExistsError(f"output_dir already exists: {recipe['output_dir']}")
    if not isinstance(recipe["catalogues"], list) or not recipe["catalogues"]:
        raise ValueError("catalogues must be a nonempty list")
    missions = set()
    for catalogue in recipe["catalogues"]:
        _keys(catalogue, {"mission", "path", "rules"}, {"mission", "path"})
        mission = catalogue["mission"]
        if not isinstance(mission, str) or not re.fullmatch(r"S1[A-D]", mission):
            raise ValueError(f"invalid mission: {mission!r}")
        # IW: one catalogue per polarisation (and SWOT release), so a mission repeats.
        # Altimeter and buoy: one catalogue per product and polarisation, so a mission repeats.
        if recipe["reference"] not in {"altimeter", "buoy"} and not iw and mission in missions:
            raise ValueError(f"duplicate mission: {mission}")
        missions.add(mission)
        if not isinstance(catalogue["path"], str):
            raise ValueError("catalogue path must be a string")
        catalogue["path"] = (path.parent / catalogue["path"]).resolve()
        if any(char in str(catalogue["path"]) for char in ("|", "\n", "\r")):
            raise ValueError(f"unsafe catalogue path for LaTeX report: {catalogue['path']}")
        if not catalogue["path"].is_file():
            raise FileNotFoundError(f"missing catalogue: {catalogue['path']}")
        if iw:
            match = S1_IW_NAME_RE.fullmatch(catalogue["path"].name)
        elif recipe["reference"] == "swot":
            match = re.match(r"^(S1[A-D])_coaligned_catalogue_(WV)_", catalogue["path"].name)
        elif recipe["reference"] == "buoy":
            match = S1_WV_BUOY_NAME_RE.fullmatch(catalogue["path"].name)
        elif recipe["reference"] == "scat":
            match = re.match(
                r"^(S1[A-D])_coaligned_catalogue_WV_\d{8}_\d{8}_\d{8}_"
                r"(SV|DV|SH|DH)_KNMI-HSCAT-HY2-25km_"
                r"\d+\.\d+\.parquet$",
                catalogue["path"].name,
            )
        else:
            match = S1_WV_ALTI_NAME_RE.match(catalogue["path"].name)
        if match is None or match.group(1) != mission:
            raise ValueError(
                "mission/filename conflict or unsupported HSCAT catalogue: "
                f"{catalogue['path'].name}"
            )
        catalogue.setdefault("rules", [])
        if not isinstance(catalogue["rules"], list):
            raise ValueError("rules must be a list")
        ids = set()
        for rule in catalogue["rules"]:
            _keys(rule, {"id", "name", "clauses", "enabled"}, {"id"})
            if not isinstance(rule["id"], str) or not rule["id"] or rule["id"] in ids:
                raise ValueError(f"duplicate or invalid rule id: {rule['id']!r}")
            ids.add(rule["id"])
            if "name" in rule and (not isinstance(rule["name"], str) or not rule["name"]):
                raise ValueError("rule name must be nonempty")
            if "enabled" in rule and not isinstance(rule["enabled"], bool):
                raise ValueError("enabled must be boolean")
            if "clauses" in rule:
                if not isinstance(rule["clauses"], list) or not rule["clauses"]:
                    raise ValueError("clauses must be nonempty")
                for clause in rule["clauses"]:
                    _validate_clause(clause)
    recipe["metric_tables"] = _read_metric_table_specs(recipe.get("metric_tables", {}), path)
    for catalogue in recipe["catalogues"]:
        for rule in catalogue["rules"]:
            for clause in rule.get("clauses", []):
                if clause[1] == "metric_abs_lt" and clause[2][0] not in recipe["metric_tables"]:
                    raise ValueError(
                        f"rule {rule['id']}: no [metric_tables.{clause[2][0]}] in the recipe")
    if isinstance(recipe.get("quality_disclaimers"), str):
        qd_path = (path.parent / recipe["quality_disclaimers"]).resolve()
        if any(char in str(qd_path) for char in ("|", "\n", "\r")):
            raise ValueError("unsafe quality-disclaimer path for LaTeX report")
        recipe["quality_disclaimers"] = qd_path
    return recipe


def clause_mask(frame, clause, context=None):
    """Evaluate one validated numeric, membership or numeric-presence clause."""
    _validate_clause(clause)
    column, operation = clause[:2]
    if operation == "qd_flagged":
        flagged = (context or {}).get("qd_flagged")
        if flagged is None:
            raise ValueError("qd_flagged rule requires the quality_disclaimers config")
        return ~flagged_safe_mask(frame, clause[2], flagged)
    if operation == "metric_abs_lt":
        return _metric_mask(frame, clause, context)[0]
    if column not in frame:
        raise ValueError(f"missing filter column: {column}")
    if operation == "in":
        values = clause[2]
        if all(type(value) in (int, float) and not isinstance(value, bool) for value in values):
            numeric = pd.to_numeric(frame[column], errors="coerce")
            return numeric.isin([float(value) for value in values]).fillna(False)
        return frame[column].astype("string").isin(values).fillna(False)
    if operation == "not_in":
        # keep the rows whose value is present and not in the list (missing -> rejected),
        # e.g. ["sar_safe_slc", "not_in", ["UNKNOWN", ""]]
        values = clause[2]
        if all(type(value) in (int, float) and not isinstance(value, bool) for value in values):
            numeric = pd.to_numeric(frame[column], errors="coerce")
            listed = numeric.isin([float(value) for value in values])
            return (numeric.notna() & ~listed).astype(bool)
        text = frame[column].astype("string")
        return (text.notna() & ~text.isin(values).fillna(False)).astype(bool)
    if operation in {"date_gt", "date_lt"}:
        timestamp = pd.to_datetime(frame[column], utc=True, errors="coerce")
        boundary = pd.Timestamp(clause[2], tz="UTC")
        comparator = timestamp.gt if operation == "date_gt" else timestamp.lt
        return comparator(boundary).fillna(False)
    if operation in {"abs_diff_le", "angle_diff_le", "rel_diff_le"}:
        comparison_column, tolerance = clause[2]
        if comparison_column not in frame:
            raise ValueError(f"missing filter column: {comparison_column}")
        left = pd.to_numeric(frame[column], errors="coerce")
        right = pd.to_numeric(frame[comparison_column], errors="coerce")
        difference = (left - right).abs()
        if operation == "angle_diff_le":
            difference = difference.mod(360)
            difference = difference.where(difference <= 180, 360 - difference)
            return difference.le(tolerance).fillna(False)
        if operation == "rel_diff_le":
            # relative difference against the reference column; the reference
            # must be strictly positive (an Hs reference), NaN -> rejected
            ratio = difference / right.where(right > 0)
            return (ratio <= float(tolerance) + 1e-12).fillna(False)
        return difference.le(tolerance).fillna(False)
    if operation == "not_in_window_for":
        # Reject rows whose reference ``fname`` matches any of the patterns
        # (the altimeter that produced the row) while the row time is in the
        # half-open window [start_date, end_date).
        time_column, patterns, start_date, end_date = clause[2]
        if time_column not in frame:
            raise ValueError(f"missing filter column: {time_column}")
        timestamps = pd.to_datetime(frame[time_column], utc=True, errors="coerce")
        start = pd.Timestamp(start_date, tz="UTC")
        end = pd.Timestamp(end_date, tz="UTC")
        in_window = timestamps.ge(start) & timestamps.lt(end)
        names = frame[column].astype("string").fillna("")
        name_match = pd.Series(False, index=frame.index)
        for pattern in patterns:
            name_match |= names.str.contains(pattern, regex=True, na=False)
        return ~(in_window & name_match)
    values = pd.to_numeric(frame[column], errors="coerce")
    if operation == "present":
        return values.notna()
    if operation == "eq_or_missing":
        # e.g. sea_ice_concentration: missing outside the polar ice grids, 0 in open water
        return (values.isna() | values.eq(clause[2])).astype(bool)
    operations = {"eq": values.eq, "gt": values.gt, "ge": values.ge,
                  "lt": values.lt, "le": values.le}
    return operations[operation](clause[2]).fillna(False)


def _imagette_circstd_mask(frame, clause):
    column, _, (identity, threshold) = clause
    keys = frame[identity].astype("string").str.rsplit("/", n=1).str[-1]
    missing = (keys.isna() | keys.str.strip().eq("").fillna(False)).astype(bool)
    valid_keys = keys.str.fullmatch(r"[^/:\s]+\.SAFE:WV_[0-9]{3}").fillna(False).astype(bool)
    malformed = ~missing & ~valid_keys
    if malformed.any():
        examples = frame.loc[malformed, identity].head(3).tolist()
        raise ValueError(f"{identity}: malformed imagette identity; "
                         f"expected final basename SAFE:WV_###; examples: {examples!r}")
    values = pd.to_numeric(frame[column], errors="coerce").to_numpy(dtype=float, na_value=np.nan)
    identified = ~missing.to_numpy(dtype=bool)
    finite = np.isfinite(values) & identified
    normalized = np.remainder(values[finite], 360)
    angles = np.deg2rad(normalized)
    valid = pd.DataFrame({"key": keys.to_numpy()[finite],
                          "sin": np.sin(angles), "cos": np.cos(angles),
                          "direction": normalized})
    grouped = valid.groupby("key", sort=False)
    counts = grouped.size()
    means = grouped[["sin", "cos"]].mean()
    resultant = np.hypot(means["sin"], means["cos"]).clip(0, 1)
    # Resolve floating-point cancellation at R=0; do not cap STD at 180 degrees.
    resultant = resultant.where(resultant > 1e-15, 0)
    with np.errstate(divide="ignore"):
        spread = np.rad2deg(np.sqrt(-2 * np.log(resultant)))
    spread = spread.where(grouped["direction"].nunique() != 1, 0.0)
    rejected = spread.index[spread > threshold + 1e-10]
    mask = pd.Series(finite, index=frame.index) & ~keys.isin(rejected)
    return mask, {
        "evaluated_multi_matchup_groups": int((counts >= 2).sum()),
        "rejected_imagettes": len(rejected),
        "singleton_groups": int((counts == 1).sum()),
        "all_invalid_groups": int(keys.loc[~missing].nunique() - len(counts)),
        "missing_identity_rows": int(missing.sum()),
        "invalid_direction_rows": int((~np.isfinite(values) & identified).sum()),
        "spread_removed_rows": int((finite & keys.isin(rejected)).sum()),
    }


def _read_metric_table_specs(specs, recipe_path):
    """Validate the ``[metric_tables.<name>]`` tables of a recipe and resolve their paths."""
    if not isinstance(specs, dict):
        raise ValueError("metric_tables must be a table of tables")
    out = {}
    for name, spec in specs.items():
        _keys(spec, {"path", "group_by", "min_count", "untested"},
              {"path", "group_by", "untested"})
        if not isinstance(spec["path"], str) or not spec["path"]:
            raise ValueError(f"metric_tables.{name}: path must be a string")
        table_path = (recipe_path.parent / spec["path"]).resolve()
        if any(char in str(table_path) for char in ("|", "\n", "\r")):
            raise ValueError(f"metric_tables.{name}: unsafe path for the LaTeX report")
        if not table_path.is_file():
            raise FileNotFoundError(f"metric_tables.{name}: missing table {table_path}")
        group_by = spec["group_by"]
        if (not isinstance(group_by, list) or not group_by
                or not all(isinstance(item, str) and item and item.count(":") <= 1
                           and (":" not in item or item.endswith(":year")) for item in group_by)
                or len(set(group_by)) != len(group_by)):
            raise ValueError(f"metric_tables.{name}: group_by must list catalogue columns, "
                             "each as 'column' or 'column:year'")
        if spec["untested"] not in ("keep", "drop"):
            raise ValueError(f"metric_tables.{name}: untested must be 'keep' or 'drop'")
        min_count = spec.get("min_count", 1)
        if type(min_count) is not int or min_count < 1:
            raise ValueError(f"metric_tables.{name}: min_count must be an integer >= 1")
        out[name] = {"path": table_path, "group_by": group_by, "min_count": min_count,
                     "untested": spec["untested"]}
    return out


def _group_key_columns(group_by):
    """Table column of each group_by item: 'col' -> 'col', 'col:year' -> 'col_year'."""
    return [item.replace(":year", "_year") for item in group_by]


def load_metric_tables(specs):
    """Read the metric tables of a recipe: one row per group, with ``count`` and the metrics."""
    tables = {}
    for name, spec in specs.items():
        frame = pd.read_parquet(spec["path"])
        keys = _group_key_columns(spec["group_by"])
        missing = [column for column in (*keys, "count") if column not in frame]
        if missing:
            raise ValueError(f"metric_tables.{name}: the table has no column {missing}")
        if frame.duplicated(keys).any():
            raise ValueError(f"metric_tables.{name}: a group appears twice in the table")
        for item, key in zip(spec["group_by"], keys):
            frame[key] = frame[key].astype("Int64" if item.endswith(":year") else "string")
        digest = hashlib.sha256(spec["path"].read_bytes()).hexdigest()
        tables[name] = {**spec, "frame": frame, "sha256": digest,
                        "keys": keys}
    return tables


def check_metric_clauses(rules, tables):
    """Fail before any output when a rule names a table or a metric that is not there."""
    for rule in rules:
        if not rule.get("enabled", True):
            continue
        for clause in rule["clauses"]:
            if clause[1] != "metric_abs_lt":
                continue
            name, metric, _ = clause[2]
            if name not in tables:
                raise ValueError(f"rule {rule['id']}: no [metric_tables.{name}] in the recipe")
            if metric not in tables[name]["frame"] or metric in ("count", *tables[name]["keys"]):
                raise ValueError(f"rule {rule['id']}: the table {name} has no metric {metric!r}")


def describe_metric_tables(tables):
    """What the manifest records about each table: its file, hash, size and settings."""
    return {name: {"path": str(table["path"]), "sha256": table["sha256"],
                   "rows": len(table["frame"]), "group_by": table["group_by"],
                   "min_count": table["min_count"], "untested": table["untested"],
                   "attributes": {key.decode(): value.decode() for key, value in
                                  (pq.read_schema(table["path"]).metadata or {}).items()
                                  if not key.startswith(b"ARROW")}}
            for name, table in tables.items()}


def _metric_mask(frame, clause, context):
    """Keep the rows whose group has |metric| below the threshold (see ``metric_abs_lt``).

    The group of a row is read from the catalogue columns of ``group_by``; its count and metrics
    come from the table. A group missing from the table or with fewer than ``min_count`` points
    is untested: kept or dropped as the table says.
    """
    column = clause[0]
    name, metric, threshold = clause[2]
    tables = (context or {}).get("metric_tables") or {}
    if name not in tables:
        raise ValueError(f"metric table {name!r} is not loaded "
                         "(only soba_curate_dataset loads [metric_tables])")
    table = tables[name]
    if column not in frame:
        raise ValueError(f"missing filter column: {column}")
    if metric not in table["frame"]:
        raise ValueError(f"the table {name} has no metric {metric!r}")
    keys = {}
    for item, table_column in zip(table["group_by"], table["keys"]):
        source = item.split(":")[0]
        if source not in frame:
            raise ValueError(f"missing filter column: {source}")
        if item.endswith(":year"):
            keys[table_column] = pd.to_datetime(frame[source], utc=True,
                                                errors="coerce").dt.year.astype("Int64")
        else:
            keys[table_column] = frame[source].astype("string")
    wanted = pd.DataFrame(keys, index=frame.index)
    reference = table["frame"][[*table["keys"], "count", metric]]
    joined = wanted.reset_index().merge(reference, on=table["keys"], how="left")
    joined.index = frame.index
    count = pd.to_numeric(joined["count"], errors="coerce")
    value = pd.to_numeric(joined[metric], errors="coerce")
    tested = (count >= table["min_count"]) & value.notna() & pd.Series(
        wanted.notna().all(axis=1), index=frame.index)
    agrees = value.abs() < threshold
    keep = agrees.where(tested, table["untested"] == "keep").fillna(False).astype(bool)
    rejected = tested & ~agrees
    rejected_groups = wanted[rejected].drop_duplicates()
    prefix = f"{name}_{metric}"
    return keep, {
        f"{prefix}_tested_rows": int(tested.sum()),
        f"{prefix}_rejected_rows": int(rejected.sum()),
        f"{prefix}_rejected_groups": len(rejected_groups),
        f"{prefix}_untested_rows": int((~tested).sum()),
    }


def curate_frame(frame, rules, context=None):
    """Filter raw source columns cumulatively and retain original row indices."""
    validate_rule_order(rules)
    validate_filter_columns(frame.columns, rules)
    selected = frame.copy()
    steps = []
    for rule in rules:
        before = len(selected)
        diagnostics = {}
        if rule.get("enabled", True):
            mask = pd.Series(True, index=selected.index)
            for clause in rule["clauses"]:
                if clause[1] == "imagette_circstd_le":
                    mask, diagnostics = _imagette_circstd_mask(selected, clause)
                elif clause[1] == "metric_abs_lt":
                    clause_keep, clause_diagnostics = _metric_mask(selected, clause, context)
                    mask &= clause_keep
                    diagnostics.update(clause_diagnostics)
                else:
                    mask &= clause_mask(selected, clause, context)
            selected = selected.loc[mask].copy()
            status = "applied"
        else:
            status = "disabled"
        steps.append({"id": rule["id"], "name": rule["name"], "status": status,
                      "clauses": rule["clauses"], "before": before,
                      "remaining": len(selected), "removed": before - len(selected),
                      **diagnostics})
    return selected, steps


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
    match = S1_WV_ALTI_NAME_RE.match(name) or S1_IW_NAME_RE.fullmatch(name) or (
        S1_WV_BUOY_NAME_RE.fullmatch(name)) or re.fullmatch(
        r"(S1[A-D])_coaligned_catalogue_(WV)_(\d{8})_(\d{8})_(\d{8})_"
        r"(SV|DV|SH|DH)_([A-Za-z0-9][A-Za-z0-9.-]*)_(\d+\.\d+)\.parquet",
        name,
    )
    if match is None:
        raise ValueError(f"invalid WV or IW catalogue filename: {name}")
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


def write_curated(source_path, target_path, rules, mission, context=None):
    """Save selected original Arrow rows, fields, metadata and row provenance.

    With ``context["batched"]`` (IW recipes) and row-wise rules only, the catalogue is read and
    written batch by batch (``write_curated_batched``).
    """
    source_path, target_path = Path(source_path), Path(target_path)
    if not isinstance(mission, str) or not re.fullmatch(r"S1[A-D]", mission):
        raise ValueError(f"invalid mission: {mission}")
    if (context or {}).get("batched") and not any(
        clause[1] == "imagette_circstd_le"
        for rule in rules if rule.get("enabled", True) for clause in rule["clauses"]
    ):
        return write_curated_batched(source_path, target_path, rules, mission, context)
    source = pq.read_table(source_path)
    if {"_curation_mission", "_curation_row"} & set(source.column_names):
        raise ValueError("source contains reserved curation fields")
    kept, steps = curate_frame(source.to_pandas().reset_index(drop=True), rules, context)
    ordinals = kept.index.to_numpy(dtype="int64")
    table = source.take(pa.array(ordinals, type=pa.int64()))
    rename = (context or {}).get("rename_columns")
    if rename:
        table = table.rename_columns(
            [rename.get(name, name) for name in table.column_names]
        )
    table = table.append_column(
        "_curation_mission", pa.array([mission] * len(kept), type=pa.string())
    )
    table = table.append_column("_curation_row", pa.array(ordinals, type=pa.int64()))
    context = context or {}
    meta = dict(table.schema.metadata or {})
    if context.get("recipe_path"):
        meta[b"recipe_path"] = str(Path(context["recipe_path"]).resolve()).encode()
    if context.get("dataset_version"):
        meta[b"dataset_version"] = str(context["dataset_version"]).encode()
    if context.get("production_date"):
        meta[b"production_date"] = str(context["production_date"]).encode()
    # Spec global attributes (source_catalogue_dataset and the five mandatory ones).
    for key, value in curated_global_attributes(
        source_path, source.schema.metadata, source, context.get("production_date")
    ).items():
        meta[key.encode()] = str(value).encode()
    table = table.replace_schema_metadata(meta)
    target_path.parent.mkdir(parents=True, exist_ok=True)
    pq.write_table(table, target_path)
    sar_bounds = None
    if "sar_time" in kept.columns and (len(kept) or not context.get("allow_empty")):
        sar_bounds = curated_sar_bounds(kept)
    return {
        "path": target_path, "input_rows": len(source),
        "curated_rows": len(kept), "steps": steps, "sar_bounds": sar_bounds,
    }


# Catalogue attributes that describe the catalogue rows, stale in a curated file (the curated
# dates are in its name, its rows in the file); source_catalogue_dataset names the catalogue.
_CATALOGUE_ROW_ATTRIBUTES = (b"rows", b"start_date", b"end_date")


def write_curated_batched(source_path, target_path, rules, mission, context=None,
                          batch_rows=None):
    """``write_curated`` for row-wise rules, one batch of ``batch_rows`` rows at a time.

    Same output as ``write_curated`` (rows, ``_curation_mission`` / ``_curation_row``, metadata,
    rule steps summed over the batches), with memory bounded by the batch size.
    """
    source_path, target_path = Path(source_path), Path(target_path)
    context = context or {}
    validate_rule_order(rules)
    parquet = pq.ParquetFile(source_path)
    source_schema = parquet.schema_arrow
    if {"_curation_mission", "_curation_row"} & set(source_schema.names):
        raise ValueError("source contains reserved curation fields")
    validate_filter_columns(source_schema.names, rules)
    meta = {k: v for k, v in (source_schema.metadata or {}).items()
            if k not in _CATALOGUE_ROW_ATTRIBUTES}
    if context.get("recipe_path"):
        meta[b"recipe_path"] = str(Path(context["recipe_path"]).resolve()).encode()
    if context.get("dataset_version"):
        meta[b"dataset_version"] = str(context["dataset_version"]).encode()
    if context.get("production_date"):
        meta[b"production_date"] = str(context["production_date"]).encode()
    for key, value in curated_global_attributes(
        source_path, source_schema.metadata, source_schema.empty_table(),
        context.get("production_date")
    ).items():
        meta[key.encode()] = str(value).encode()
    rename = context.get("rename_columns") or {}
    fields = [field.with_name(rename.get(field.name, field.name)) for field in source_schema]
    schema = pa.schema([*fields, pa.field("_curation_mission", pa.string()),
                        pa.field("_curation_row", pa.int64())], metadata=meta)
    totals, steps, offset, kept_rows, first, last = None, None, 0, 0, None, None
    target_path.parent.mkdir(parents=True, exist_ok=True)
    with pq.ParquetWriter(target_path, schema) as writer:
        for batch in parquet.iter_batches(batch_size=batch_rows or BATCH_ROWS):
            frame = batch.to_pandas()
            frame.index = pd.RangeIndex(offset, offset + len(frame))
            kept, batch_steps = curate_frame(frame, rules, context)
            if steps is None:
                steps = batch_steps
                totals = [{k: 0 for k in ("before", "remaining", "removed")} for _ in steps]
            for total, step in zip(totals, batch_steps):
                for key in total:
                    total[key] += step[key]
            ordinals = kept.index.to_numpy(dtype="int64")
            table = pa.Table.from_batches([batch]).take(
                pa.array(ordinals - offset, type=pa.int64()))
            table = table.rename_columns([f.name for f in fields])
            table = table.append_column(
                "_curation_mission", pa.array([mission] * len(ordinals), type=pa.string()))
            table = table.append_column("_curation_row", pa.array(ordinals, type=pa.int64()))
            writer.write_table(table.cast(schema))
            if len(kept) and "sar_time" in kept.columns:
                times = pd.to_datetime(kept["sar_time"], utc=True, errors="coerce").dropna()
                if len(times):
                    first = times.min() if first is None else min(first, times.min())
                    last = times.max() if last is None else max(last, times.max())
            kept_rows += len(kept)
            offset += len(frame)
    if steps is None:  # empty catalogue
        _, steps = curate_frame(source_schema.empty_table().to_pandas(), rules, context)
    else:
        steps = [{**step, **total} for step, total in zip(steps, totals)]
    if "sar_time" in source_schema.names and kept_rows and first is None:
        raise ValueError("cannot derive curated filename dates: no valid sar_time")
    sar_bounds = (first.strftime("%Y%m%d"), last.strftime("%Y%m%d")) if first is not None else None
    return {"path": target_path, "input_rows": offset, "curated_rows": kept_rows,
            "steps": steps, "sar_bounds": sar_bounds}


def merge_curated(paths_by_mission, merged_path, normalize_timestamp_units=False):
    """Concatenate common Curated columns in mission order.

    SCAT source catalogues can encode the same instant with different Arrow
    timestamp units. Normalize those fields to the finest observed unit only
    when the product adapter explicitly requests it.
    """
    if not paths_by_mission:
        raise ValueError("no Curated Parquets to merge")
    tables = [pq.read_table(paths_by_mission[mission]) for mission in sorted(paths_by_mission)]
    common = [
        field.name for field in tables[0].schema
        if all(field.name in table.column_names for table in tables[1:])
    ]
    fields = []
    timestamp_rank = {"s": 0, "ms": 1, "us": 2, "ns": 3}
    for name in common:
        source_fields = [table.schema.field(name) for table in tables]
        types = [field.type for field in source_fields]
        field = source_fields[0]
        if any(value != types[0] for value in types[1:]):
            compatible_timestamps = (
                normalize_timestamp_units
                and all(pa.types.is_timestamp(value) for value in types)
                and len({value.tz for value in types}) == 1
            )
            if not compatible_timestamps:
                raise ValueError(f"Curated schema has incompatible column types: {name}")
            unit = max((value.unit for value in types), key=lambda value: timestamp_rank[value])
            field = pa.field(name, pa.timestamp(unit, tz=types[0].tz), nullable=field.nullable)
        fields.append(field)
    schema = pa.schema(fields, metadata=tables[0].schema.metadata)
    projected = []
    for table in tables:
        projected.append(table.select(common).cast(schema))
    merged = pa.concat_tables(projected)
    merged_path = Path(merged_path)
    merged_path.parent.mkdir(parents=True, exist_ok=True)
    pq.write_table(merged, merged_path)
    return merged_path

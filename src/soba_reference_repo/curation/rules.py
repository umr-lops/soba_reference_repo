"""Curation rules: ``[column, op, value]`` clauses applied in order.

``_validate_clause`` checks a clause and ``clause_mask`` evaluates it: a new clause type is added
to both. ``resolve_rules`` applies recipe overrides to the default SWOT rules, and
``curate_frame`` applies the rules to a frame and counts the rows each one removes.
"""

from __future__ import annotations

import math
import re
from copy import deepcopy
from datetime import datetime

import numpy as np
import pandas as pd

from soba_reference_repo.curation.quality_disclaimers import flagged_safe_mask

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


def clause_mask(frame, clause, context=None):
    """Evaluate one validated numeric, membership or numeric-presence clause."""
    _validate_clause(clause)
    column, operation = clause[:2]
    if operation == "qd_flagged":
        flagged = (context or {}).get("qd_flagged")
        if flagged is None:
            raise ValueError("qd_flagged rule requires the quality_disclaimers config")
        return ~flagged_safe_mask(frame, clause[2], flagged)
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

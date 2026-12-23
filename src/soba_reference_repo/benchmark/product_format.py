"""TEST and TARGET Parquets that mix reference products: columns, validation and HTML page.

Spec, "Test dataset" and "Target dataset": the reference columns are named after the reference
(``alti_lon``, ``swot_lon``, ``scat_lon``...). A file that mixes reference kinds has one set of
columns per kind and each row fills the set of its own reference only; in TEST files,
``ref_product`` gives the product.
"""

from __future__ import annotations

import html
import json
import re
from pathlib import Path

import pandas as pd
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq
import pyarrow.types as pat

from soba_reference_repo import spec
from soba_reference_repo.reports.html import _TEMPLATE, PLOTLY_JS, aggregate, column_conformity

# variable of the file name: (<param> of the TEST column <ref>_<param>, reference kinds, units,
# label, histogram bins of the page)
VARIABLES = {
    "swh": ("swh", ("alti", "swot"), "m", "Reference Hs (m)", (0, 15, 0.1)),
    "wind-speed": ("windspeed", ("scat",), "m s-1", "Reference wind speed (m/s)", (0, 30, 0.5)),
    "wind-direction": ("winddirection", ("scat",),
                       "degrees clockwise from North, direction the wind blows to",
                       "Reference wind direction (deg)", (0, 360, 10)),
}
KINDS = ("alti", "swot", "scat")
NAME_RE = re.compile(r"S1_(reference_test|target)_dataset_(IW|WV)_(\d{8})_"
                     rf"({'|'.join(VARIABLES)})_(\d+\.\d+)\.parquet")
SAFES = {"IW": ("sar_safe_grd", "sar_safe_slc", "sar_safe_ocn"),
         "WV": ("sar_safe_slc", "sar_safe_ocn")}
TARGET_REF = ("lon", "lat", "time")
_GEOMETRY = ("sar_time", "sar_incidence_angle", "sar_elevation_angle", "sar_ground_heading")
TEST_COLUMNS = {
    "IW": ("primary_key", *_GEOMETRY, "sar_path_ocn", "sar_path_slc", "sar_path_grd",
           *SAFES["IW"], "ref_product"),
    "WV": ("primary_key", *_GEOMETRY, "sar_distance_to_coast", *SAFES["WV"], "ref_product"),
}
# Empty when the SAFE is not on the archive (spec): not a defect.
MAY_BE_NULL = ("sar_path_ocn", "sar_path_slc", "sar_path_grd")
# Mandatory, but missing in some curated WV sources: reported as a warning.
WARN_NULL = {"IW": (), "WV": ("sar_distance_to_coast", "sar_ground_heading")}


def reference_kind(product: str) -> str:
    """alti, swot or scat, from a ``<refproductname>``."""
    return "swot" if "SWOT" in product else "scat" if product.startswith("KNMI") else "alti"


def kinds_of(names) -> list[str]:
    """Reference kinds that have a set of columns in a file."""
    return [kind for kind in KINDS if f"{kind}_lon" in names]


def target_columns(names) -> list[str]:
    """TARGET columns to take from the ``names`` of a TEST Parquet with ``<ref>_*`` columns."""
    safes = SAFES["IW" if "sar_safe_grd" in names else "WV"]
    return ["primary_key", *safes,
            *(f"{kind}_{name}" for kind in kinds_of(names) for name in TARGET_REF)]


def _count(mask) -> int:
    return pc.sum(mask).as_py() or 0


def _valid(column):
    return pc.invert(pc.is_null(column, nan_is_null=True))


def _check_types(table, path) -> None:
    for field in table.schema:
        name = field.name
        if name == "primary_key" or name.startswith(("sar_safe_", "sar_path_")):
            good, wanted = pat.is_string(field.type) or pat.is_large_string(field.type), "string"
        elif name in ("sar_time", *(f"{kind}_time" for kind in KINDS)):
            good, wanted = pat.is_timestamp(field.type), "timestamp"
        elif name.endswith(("_lon", "_lat", "_angle", "_heading", "_distance_to_coast")):
            good, wanted = pat.is_floating(field.type), "float"
        else:
            continue
        if not good:
            raise ValueError(f"{path.name}: {name} must be a {wanted}, got {field.type}")


def validate_product(path) -> list[str]:
    """Check one TEST or TARGET Parquet against the spec; return the warnings.

    The role, the SAR mode and the variable come from the file name. Raises ``ValueError``.
    """
    path = Path(path)
    match = NAME_RE.fullmatch(path.name)
    if match is None:
        raise ValueError(f"not a TEST / TARGET file name of the spec: {path.name}")
    test, mode, variable = match.group(1) != "target", match.group(2), match.group(4)
    param, allowed, *_ = VARIABLES[variable]
    table = pq.read_table(path)
    names, warnings = table.column_names, []
    if not table.num_rows:
        raise ValueError(f"{path.name}: no row")
    kinds = kinds_of(names)
    if not kinds or not set(kinds) <= set(allowed):
        raise ValueError(f"{path.name}: reference columns {kinds}, expected some of {allowed}")
    extra = (param, "source", *(["distance_to_coast"] if mode == "IW" else [])) if test else ()
    common = TEST_COLUMNS[mode] if test else ("primary_key", *SAFES[mode])
    wanted = [*common, *(f"{k}_{name}" for k in kinds for name in (*TARGET_REF, *extra))]
    if missing := [name for name in wanted if name not in names]:
        raise ValueError(f"{path.name}: missing columns {missing}")
    if not test and set(names) != set(wanted):
        raise ValueError(f"{path.name}: unexpected columns {sorted(set(names) - set(wanted))}")
    _check_types(table, path)

    for name in common:
        nulls = table.num_rows - _count(_valid(table[name]))
        if nulls and name in WARN_NULL[mode]:
            warnings.append(f"{nulls:,} missing values in {name}")
        elif nulls and name not in MAY_BE_NULL:
            raise ValueError(f"{path.name}: {nulls} missing values in {name}")
    filled = pd.DataFrame({k: _valid(table[f"{k}_lon"]).to_pandas() for k in kinds})
    if not (filled.sum(axis=1) == 1).all():
        raise ValueError(f"{path.name}: a row must fill the columns of exactly one reference")
    if test and not (table["ref_product"].to_pandas().map(reference_kind)
                     == filled.idxmax(axis=1)).all():
        raise ValueError(f"{path.name}: ref_product and the filled columns disagree")
    for kind in kinds:
        rows = pa.array(filled[kind])
        columns = [name for name in names if name.startswith(f"{kind}_")]
        for column in columns:
            valid = _valid(table[column])
            if _count(pc.and_not(valid, rows)):
                raise ValueError(f"{path.name}: {column} filled on a row of another reference")
            if column in wanted and (absent := _count(pc.and_not(rows, valid))):
                raise ValueError(f"{path.name}: {absent} missing values in {column}")
        for column, bound in ((f"{kind}_lon", 180), (f"{kind}_lat", 90)):
            if (pc.max(pc.abs(table[column])).as_py() or 0) > bound:
                raise ValueError(f"{path.name}: {column} out of range")
        if test and not pc.all(pc.is_finite(table[f"{kind}_{param}"])).as_py():
            raise ValueError(f"{path.name}: {kind}_{param} not finite")

    keys = table["primary_key"].to_pylist()
    if len(set(keys)) != len(keys):
        raise ValueError(f"{path.name}: repeated primary_key")
    safe = "sar_safe_grd" if mode == "IW" else "sar_safe_slc"
    if not all(key.startswith(f"{name}_") for key, name in zip(keys, table[safe].to_pylist())):
        raise ValueError(f"{path.name}: primary_key does not start with {safe}")
    attributes = {key.decode(): value.decode()
                  for key, value in (table.schema.metadata or {}).items()}
    needed = [*spec.GLOBAL_ATTRIBUTES,
              *(f"source {kind}" for kind in kinds if filled[kind].any())]
    if missing := [name for name in needed if not attributes.get(name, "").strip()]:
        raise ValueError(f"{path.name}: missing global attributes {missing}")
    return warnings


def write_report(path, output, files=()) -> Path:
    """Interactive HTML page of a TEST or TARGET Parquet (template of the producer reports).

    ``files``: rows of the source files table (``catalogue``, ``file``, ``input``, ``rows``).
    """
    path, output = Path(path), Path(output)
    match = NAME_RE.fullmatch(path.name)
    if match is None:
        raise ValueError(f"not a TEST / TARGET file name of the spec: {path.name}")
    role, mode, date, variable, version = match.groups()
    test = role != "target"
    param, _, _, label, bins = VARIABLES[variable]
    table = pq.read_table(path)
    kinds = kinds_of(table.column_names)

    def merged(name):
        return pc.coalesce(*(table[f"{kind}_{name}"] for kind in kinds)).to_pandas()

    # a TARGET has no sar_time: months are those of the reference, minutes apart
    frame = pd.DataFrame({
        "ref_lon": merged("lon"), "ref_lat": merged("lat"),
        "sar_time": table["sar_time"].to_pandas() if test else merged("time"),
        "unit": table["primary_key"].to_pandas().str[:3]})
    variables = [(f"ref_{param}", label, bins)] if test else []
    if test:
        frame[f"ref_{param}"] = merged(param)
        frame["group"] = table["ref_product"].to_pandas()
    else:
        frame["group"] = pd.DataFrame(
            {k: table[f"{k}_lon"].to_pandas().notna() for k in kinds}).idxmax(axis=1)
    subsets = [{"id": "ALL", "level": 0, "parent": None}]
    data = {"ALL": aggregate(frame, variables)}
    for group, part in frame.groupby("group"):
        subsets.append({"id": group, "level": 1, "parent": "ALL"})
        data[group] = aggregate(part, variables)
        for unit, rows in part.groupby("unit"):
            subsets.append({"id": f"{group} / {unit}", "level": 2, "parent": group})
            data[f"{group} / {unit}"] = aggregate(rows, variables, with_map=False)
    kind = "test dataset" if test else "target dataset"
    title = f"{mode} {variable} {version} — {'reference ' if test else ''}{kind} report ({date})"
    files = list(files) or [{"catalogue": mode, "file": path.name, "input": len(frame),
                             "rows": len(frame)}]
    payload = {
        "title": title, "kind": kind, "product": variable, "curated": False,
        "version": version, "production_date": date,
        "variables": [{"id": c, "label": text, "bins": list(b)} for c, text, b in variables],
        "subsets": subsets,
        "groups": [{"id": "kept", "label": "Test rows" if test else "Target rows"}],
        "months": sorted(data["ALL"]["monthly"]), "data": {"kept": data}, "cascade": [],
        "files": files, "columns": column_conformity([path]), "previous": None,
    }
    page = (_TEMPLATE.read_text(encoding="utf-8")
            .replace("__TITLE__", html.escape(title)).replace("__PLOTLY__", PLOTLY_JS)
            .replace("__PAYLOAD__", json.dumps(payload, separators=(",", ":"))
                     .replace("</", "<\\/")))
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(page, encoding="utf-8")
    return output

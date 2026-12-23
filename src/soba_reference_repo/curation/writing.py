"""Curated files: ``write_curated`` and their spec global attributes, and ``merge_curated``.

A catalogue is curated whole, or batch by batch (``write_curated_batched``) when every rule is
row-wise. The curated rows keep their provenance (``_curation_mission``, ``_curation_row``).
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

from soba_reference_repo import missions, references
from soba_reference_repo.version import library_version
from soba_reference_repo.curation.naming import _CATALOGUE_PRODUCT, curated_sar_bounds
from soba_reference_repo.curation.rules import (
    curate_frame, validate_filter_columns, validate_rule_order,
)

# Spec global attributes (section "Global attributes", mandatory for any SOBA parquet).
LIBRARY = "soba_reference_repo"
# The reference kind of ``source <kind>``, from the start of the reference product name: the
# registry is ``references.kind_of_product``; this former table (4-character prefixes) is kept for
# code that imports it.
REFERENCE_KIND = {prefix[:4]: kind for prefix, kind in references.KIND_PREFIXES}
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
# Rows read at a time when a catalogue is curated batch by batch.
BATCH_ROWS = 2_000_000


def curated_global_attributes(source_path, metadata, table, production_date=None) -> dict:
    """The spec global attributes of a curated file made from the catalogue ``source_path``.

    ``source_catalogue_dataset`` names the catalogue. ``source <kind>`` and ``source ancillary
    datasets`` are kept from the catalogue; for catalogues made before the coalign builder they
    come from the older keys (``source_ref``, HSCAT ``utils_meta`` attrs) or the columns. The
    library is this one (it produces the curated file); the catalogue's own version is kept as
    ``source catalogue library version``. ``creation date`` is the run's production date.
    """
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
        source_key = f"source {references.kind_of_product(product) or 'ref'}"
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


def write_curated(source_path, target_path, rules, mission, context=None):
    """Save selected original Arrow rows, fields, metadata and row provenance.

    With ``context["batched"]`` (IW recipes) and row-wise rules only, the catalogue is read and
    written batch by batch (``write_curated_batched``).
    """
    source_path, target_path = Path(source_path), Path(target_path)
    if not isinstance(mission, str) or not missions.UNIT_RE.fullmatch(mission):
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

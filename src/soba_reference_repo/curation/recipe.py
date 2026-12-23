"""Curation recipes: ``read_recipe``, the one parser and validator, and the recipe ``mode``."""

from __future__ import annotations

import re
import tomllib
from datetime import datetime
from pathlib import Path

from soba_reference_repo import missions, references
from soba_reference_repo.curation.naming import S1_WV_ALTI_NAME_RE, S1_WV_BUOY_NAME_RE, _point_match
from soba_reference_repo.curation.rules import _keys, _validate_clause

# Recipe ``mode``: WV, IW, RCM (catalogues of any beam family, reported per family) or one RCM beam
# family (SC50M, SCLN...: the catalogues must be of that family, like the coalign ``sar_mode``).
MODES = ("WV", "IW", "RCM")


def is_rcm(mode) -> bool:
    """Whether a recipe ``mode`` is RCM: ``"RCM"`` or one beam family."""
    return missions.of_recipe_mode(mode) is missions.RCM


def is_safe_level(mode) -> bool:
    """Whether the rows of ``mode`` are one reference point and one GRD product (not an imagette):
    the point modes of the missions (IW, RCM), curated batch by batch, with the reports of
    ``reports.grd_catalogue`` (the ``Platform`` of each mission, ``Mission.report_platform``)."""
    mission = missions.of_recipe_mode(mode)
    return mission is not None and mission.is_point_mode(mode)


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
            "rename_columns", "mode",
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
    if references.of_name(recipe["reference"]) is None:
        raise ValueError(
            f"unsupported reference: {recipe['reference']!r}; "
            f"supported: {', '.join(r.name for r in references.REFERENCES)}"
        )
    recipe.setdefault("mode", "WV")
    iw = is_safe_level(recipe["mode"])
    if recipe["mode"] != "WV" and not iw:
        raise ValueError(f"unsupported mode: {recipe['mode']!r}; supported: {', '.join(MODES)} "
                         "or an RCM beam family")
    sar = missions.of_recipe_mode(recipe["mode"])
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
    seen = set()
    unit = sar.unit_re
    for catalogue in recipe["catalogues"]:
        _keys(catalogue, {"mission", "path", "rules"}, {"mission", "path"})
        mission = catalogue["mission"]
        if not isinstance(mission, str) or not unit.fullmatch(mission):
            raise ValueError(f"invalid mission: {mission!r}")
        # IW: one catalogue per polarisation (and SWOT release), so a mission repeats.
        # Altimeter and buoy: one catalogue per product and polarisation, so a mission repeats.
        if recipe["reference"] not in {"altimeter", "buoy"} and not iw and mission in seen:
            raise ValueError(f"duplicate mission: {mission}")
        seen.add(mission)
        if not isinstance(catalogue["path"], str):
            raise ValueError("catalogue path must be a string")
        catalogue["path"] = (path.parent / catalogue["path"]).resolve()
        if any(char in str(catalogue["path"]) for char in ("|", "\n", "\r")):
            raise ValueError(f"unsafe catalogue path for LaTeX report: {catalogue['path']}")
        if not catalogue["path"].is_file():
            raise FileNotFoundError(f"missing catalogue: {catalogue['path']}")
        if iw:
            match = _point_match(catalogue["path"].name)
            if match and recipe["mode"] != sar.any_mode and match.group(2) != recipe["mode"]:
                what = "beam family" if sar.beam_family else "mode"
                raise ValueError(f"{catalogue['path'].name} is not of the {what} "
                                 f"{recipe['mode']} of the recipe")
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
    if isinstance(recipe.get("quality_disclaimers"), str):
        qd_path = (path.parent / recipe["quality_disclaimers"]).resolve()
        if any(char in str(qd_path) for char in ("|", "\n", "\r")):
            raise ValueError("unsafe quality-disclaimer path for LaTeX report")
        recipe["quality_disclaimers"] = qd_path
    return recipe

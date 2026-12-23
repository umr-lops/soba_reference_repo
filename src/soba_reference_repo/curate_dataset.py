"""Curation-only export of coaligned catalogues (catalogue -> curated).

Applies each catalogue's recipe rules and saves one Curated Parquet per source
under ``curated/`` plus a ``manifest.json``. There is no TEST/TARGET pairing: the
curated-to-TEST step is out of scope of this entry point.

WV recipes take altimeter catalogues. IW recipes (``mode = "IW"``) take the IW SWOT KaRIn,
altimeter or scatterometer catalogues of ``coalign/iw.py``; they are curated batch by batch and
their report is the IW one (``iw_catalogue_report``, curated variant, with the rule cascade).
"""

from __future__ import annotations

import argparse
import json
import shutil
from pathlib import Path

from .curation import (check_metric_clauses, curated_filename, describe_metric_tables,
                       load_metric_tables, read_recipe, resolve_rules, write_curated)


def run_curate_recipe(recipe_path, compile_report=None, html=False, previous_run=None) -> int:
    """Curate every catalogue in a curation recipe and save one Parquet each.

    ``compile_report`` overrides the recipe ``compile`` flag when not None;
    ``html`` also writes the HTML companion of the report (``html_report``).
    """
    recipe_path = Path(recipe_path).resolve()
    recipe = read_recipe(recipe_path)
    iw = recipe["mode"] == "IW"
    if not iw and recipe["reference"] not in {"altimeter", "buoy"}:
        raise ValueError(
            f"curation-only recipes require reference = 'altimeter' or 'buoy', "
            f"got {recipe['reference']!r}"
        )
    root = Path(recipe["output_dir"])
    if root.exists():
        raise FileExistsError(f"refusing existing run directory: {root}")

    context = {
        "recipe_path": str(recipe_path),
        "dataset_version": recipe["version"],
        "production_date": recipe["production_date"],
        "batched": iw,
        "allow_empty": recipe["reference"] == "buoy",
    }
    if recipe.get("quality_disclaimers"):
        from .quality_disclaimers import load_flagged_safe_basenames

        context["qd_flagged"] = load_flagged_safe_basenames(recipe["quality_disclaimers"])

    if recipe["metric_tables"]:
        context["metric_tables"] = load_metric_tables(recipe["metric_tables"])

    catalogues = sorted(recipe["catalogues"], key=lambda item: (item["mission"], item["path"].name))
    for item in catalogues:
        name = curated_filename(item["path"], recipe["production_date"], recipe["version"])
        item["curated_name"] = name
        item["resolved_rules"] = resolve_rules(item.get("rules", []), include_defaults=False)
        check_metric_clauses(item["resolved_rules"], context.get("metric_tables", {}))

    root.mkdir(parents=True)
    shutil.copyfile(recipe_path, root / "recipe.toml")
    manifest = {"status": "running", "reference": recipe["reference"], "mode": recipe["mode"],
                "version": recipe["version"], "production_date": recipe["production_date"],
                "sources": []}
    if context.get("metric_tables"):
        manifest["metric_tables"] = describe_metric_tables(context["metric_tables"])
    try:
        for item in catalogues:
            target = root / "curated" / item["mission"] / item["curated_name"]
            target.parent.mkdir(parents=True, exist_ok=True)
            info = write_curated(
                item["path"], target, item["resolved_rules"], item["mission"], context
            )
            # SOBA naming convention: the curated startdate/stopdate are the first/last
            # SAR dates actually kept (e.g. S1A starts 2024-11-25 after `sar_start`),
            # not the source catalogue's coverage. Rename to the real range.
            if (iw or recipe["reference"] == "buoy") and info["curated_rows"] == 0:
                # IW and buoy: a catalogue with no row left gives no curated file (listed in the
                # manifest).
                target.unlink()
                target = None
            elif info["sar_bounds"] is not None:
                final_name = curated_filename(
                    item["path"], recipe["production_date"], recipe["version"],
                    override_dates=info["sar_bounds"],
                )
                if final_name != target.name:
                    target = target.rename(target.with_name(final_name))
                item["curated_name"] = target.name
            manifest["sources"].append({
                "mission": item["mission"],
                "rules": item["resolved_rules"],
                "path": str(item["path"]),
                "curated_path": str(target) if target is not None else None,
                "input_rows": info["input_rows"],
                "curated_rows": info["curated_rows"],
                "steps": info["steps"],
            })
        total_in = sum(source["input_rows"] for source in manifest["sources"])
        total_out = sum(source["curated_rows"] for source in manifest["sources"])
        manifest.update({"status": "complete", "input_rows": total_in, "curated_rows": total_out})
    except Exception as exc:
        manifest.update({"status": "failed", "error": str(exc)})
        (root / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
        raise
    (root / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    print(f"curated rows: {total_out:,} of {total_in:,}")
    for source in manifest["sources"]:
        print(f"  {source['mission']}: {source['curated_rows']:,}/{source['input_rows']:,} "
              f"-> {Path(source['curated_path']).name if source['curated_path'] else 'no file'}")
    kept_paths = [Path(source["curated_path"]) for source in manifest["sources"]
                  if source["curated_path"]]
    if recipe.get("report", False) and iw and not kept_paths:
        print("no curated file (no row kept): no report")
    elif recipe.get("report", False) and iw:
        from .iw_catalogue_report import build_report

        if compile_report is None:
            compile_report = recipe.get("compile", False)
        report = build_report(
            kept_paths, root / "report",
            version=recipe["version"], production_date=recipe["production_date"],
            compile_report=compile_report, curation=manifest)
        for key in ("tex", "pdf", "html"):
            if report[key]:
                print(f"{key.upper():7s}{report[key]}")
    elif recipe.get("report", False) and recipe["reference"] == "buoy":
        from .buoy_report import build_buoy_run_report

        if compile_report is None:
            compile_report = recipe.get("compile", False)
        if not kept_paths:
            print("no curated file (no row kept): no report")
        else:
            report = build_buoy_run_report(root, compile_report=compile_report)
            print(f"REPORT: {report['tex']}")
            if report["pdf"]:
                print(f"PDF:    {report['pdf']}")
            if html:
                from .html_report import build_html_report

                print(f"HTML:   {build_html_report(root, previous_run=previous_run)}")
    elif recipe.get("report", False):
        from .alti_report import build_alti_run_report

        if compile_report is None:
            compile_report = recipe.get("compile", False)
        report = build_alti_run_report(root, compile_report=compile_report)
        print(f"REPORT: {report['tex']}")
        if report["pdf"]:
            print(f"PDF:    {report['pdf']}")
        if html:
            from .html_report import build_html_report

            print(f"HTML:   {build_html_report(root, previous_run=previous_run)}")
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--recipe", type=Path, help="curation recipe to run")
    group.add_argument("--run-dir", type=Path,
                       help="build the report from an existing curated run directory")
    parser.add_argument("--no-compile", action="store_true", help="skip the PDF step")
    parser.add_argument("--html", action="store_true",
                        help="also write the interactive HTML producer report")
    parser.add_argument("--previous-run", type=Path, default=None,
                        help="curated run directory of the previous version (N-1), "
                             "compared in the HTML report")
    args = parser.parse_args(argv)
    if args.recipe is not None:
        return run_curate_recipe(args.recipe, compile_report=False if args.no_compile else None,
                                 html=args.html, previous_run=args.previous_run)
    manifest_path = Path(args.run_dir) / "manifest.json"
    manifest = json.loads(manifest_path.read_text()) if manifest_path.is_file() else {}
    if manifest.get("mode") == "IW":
        from .iw_catalogue_report import build_report

        result = build_report(
            [Path(source["curated_path"]) for source in manifest["sources"]
             if source["curated_path"]], Path(args.run_dir) / "report", version=manifest["version"],
            production_date=manifest["production_date"],
            compile_report=not args.no_compile, curation=manifest)
        for key in ("tex", "pdf", "html"):
            if result[key]:
                print(f"{key.upper():7s}{result[key]}")
        return 0
    if manifest.get("reference") == "buoy":
        from .buoy_report import build_buoy_run_report

        result = build_buoy_run_report(args.run_dir, compile_report=not args.no_compile)
        print(f"REPORT: {result['tex']}")
        if result["pdf"]:
            print(f"PDF:    {result['pdf']}")
        if args.html:
            from .html_report import build_html_report

            print(f"HTML:   {build_html_report(args.run_dir, previous_run=args.previous_run)}")
        return 0
    from .alti_report import build_alti_run_report

    result = build_alti_run_report(args.run_dir, compile_report=not args.no_compile)
    print(f"REPORT: {result['tex']}")
    if result["pdf"]:
        print(f"PDF:    {result['pdf']}")
    if args.html:
        from .html_report import build_html_report

        print(f"HTML:   {build_html_report(args.run_dir, previous_run=args.previous_run)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

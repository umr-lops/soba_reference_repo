# AGENTS.md

Guidance for AI agents (and humans) working in `soba_reference_repo`.

## Project

Recipe-driven producer of the SOBA **reference datasets** (Python package
`soba_reference_repo`, hatchling build), for Sentinel-1 WV and IW and, as a draft
outside the published spec, RCM. It builds the co-aligned catalogues, curates them
(SWOT / HSCAT / altimeters / wave buoys), exports the TEST/TARGET pairs and
CHALLENGER files, validates every file, and builds the accompanying dataset
**documents** (figures + LaTeX + PDF, and HTML) that ship to
`/scale/project/lops-siam-soba-public/documents/dataset_description/`.
The package has one folder per stage (`coalign/`, `curation/`, `benchmark/`,
`validation/`, `reports/`); the README's "Python modules" section maps the
former flat module paths, which still work, to the new ones.

## Python environment

- **Always** use the pixi environment of `pyproject.toml` (`[tool.pixi.*]`, pinned
  by `pixi.lock`): `pixi install` once (the package is installed editable in it),
  then `pixi run <command>`, e.g. `pixi run soba_curate_dataset --recipe recipe.toml` (do
  not use system `python`).
- Keep scratch inputs/outputs in `/scratch/agrouaze/opencode_sandbox/tmp_data/`.

## Entry points (`[project.scripts]`)

The README's "Commands" table lists every command with its example recipe. The
main ones:

- `soba_build_coalign` — co-aligned catalogues (`sar_mode` WV, IW or an RCM beam
  family).
- `soba_curate_dataset` — curated datasets and their report, for WV altimeters and
  wave buoys and for IW / RCM SWOT, altimeters and scatterometers; also supports
  `--run-dir` (rebuild the report from an existing curated run), `--no-compile`
  (skip the PDF) and `--html`.
- `soba_create_test_dataset` (alias `soba_reference_repo`) — TEST/TARGET pair +
  report; **dispatches on `reference`**: `"scat"` -> HSCAT exporter, else SWOT
  exporter.
- `soba_wv_catalogue_report` (former name `soba_catalogue_report`, kept),
  `soba_iw_catalogue_report`, `soba_rcm_catalogue_report` — catalogue documents.
- `soba_validate_parquets` — checks a file against the SOBA parquet spec.

Command names, recipe keys and module paths of `main` must keep working: keep
the old name as an alias when renaming (`tests/test_commands.py`,
`tests/test_main_api.py` and `tests/test_former_paths.py` check it).

## Build recipes are NOT versioned — they live locally

The **production build recipes** are *not* committed to this repository. They are
kept **locally** (they hardcode machine-specific `/scale` source paths and
`/scratch` output paths) under the airflow configs:

```
/scale/project/lops-siam-airflow/configs_exploit/soba-reference-repo/
  s1-wv-alti-curation-recipe_2.0.toml   # reference = "altimeter" (curation + report)
  s1-wv-swot-curation-recipe_1.0.toml    # reference = "swot" (TEST/TARGET + report)
  s1-wv-hscat-curation-recipe_1.0.toml   # reference = "scat" (TEST/TARGET + report)
```

They are **not** in version control (only the `examples/` recipes in this repo are).
`scripts/recipes/*.toml` (local, untracked) are the working copies. Do not commit
these production recipes or their machine-specific paths.

## Testing & quality checks

- Tests: `pixi run test` (`testpaths = ["tests"]`, `pythonpath = ["src"]`);
  `pixi run -e py311 test` on Python 3.11, the oldest supported one.
- Lint: `pixi run lint`: ruff (line-length 100), then mypy (`[tool.mypy]`), which
  reports no errors: keep it at zero.
- **Always** run the test suite + lint after code changes and fix failures.

## Git workflow

- Private repo; the LLM-tagged branch is the working branch for a PR.
- Do not commit secrets or machine-specific paths; keep commits small.

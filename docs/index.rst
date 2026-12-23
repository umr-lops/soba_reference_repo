soba_reference_repo
===================

Recipe-driven production of the SOBA (SAR Ocean Benchmarks Analysis) reference datasets for
Sentinel-1 and, as a draft outside the published specification, RCM. Each step is a command
driven by a TOML recipe, and each one reads the Parquet files of the step before it:

1. **Co-aligned catalogues** (WV, IW, RCM beam families): every ``soba_matchups`` matchup with
   its SAR metadata and ancillary data. ``soba_build_coalign``; documents with
   ``soba_wv_catalogue_report``, ``soba_iw_catalogue_report`` and ``soba_rcm_catalogue_report``.
2. **Curated datasets**: the catalogues filtered by the recipe rules, with a PDF report and an
   optional HTML producer report. ``soba_curate_dataset``, ``soba_html_report``.
3. **TEST and TARGET** datasets (WV SWOT and HSCAT, IW) and their report:
   ``soba_create_test_dataset``; ``soba_create_target_dataset`` rebuilds a TARGET from published
   TEST files.
4. **CHALLENGER** files, predictions to compare with a TEST file: ``soba_produce_challenger``.
5. **Validation** against the SOBA parquet format specification: ``soba_validate_parquets``.

.. code-block:: bash

   soba_build_coalign --recipe coalign.toml
   soba_curate_dataset --recipe curation.toml
   soba_create_test_dataset --recipe swot-curation.toml
   soba_validate_parquets --type test --file TEST.parquet

The example recipes are in ``examples/``, and the README lists every command and recipe key.
Relative paths in a recipe resolve against the recipe file, and a run never overwrites an
existing output. ``CHANGELOG.md`` lists the changes of each version. The commands, recipe keys
and module paths of earlier versions keep working (``soba_catalogue_report`` is the former name
of ``soba_wv_catalogue_report``).

.. toctree::
   :maxdepth: 2

   usage
   rcm_spec_draft
   api/soba_reference_repo

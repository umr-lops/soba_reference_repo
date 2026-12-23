"""Create SWOT WV and HSCAT TEST/TARGET, and IW TEST, datasets from TOML recipes."""

from __future__ import annotations

import argparse
from pathlib import Path


def main(argv=None) -> int:
    """Run a reference recipe."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--recipe", type=Path, help="TOML recipe for a reference dataset")
    args = parser.parse_args(argv)
    if args.recipe is None:
        parser.error("--recipe is required")
    from soba_reference_repo.benchmark.iw_test import is_iw_test_recipe, run_iw_test_recipe

    if is_iw_test_recipe(args.recipe):
        return run_iw_test_recipe(args.recipe)
    from soba_reference_repo.curation import read_recipe

    recipe = read_recipe(args.recipe)
    if recipe["reference"] == "altimeter":
        raise SystemExit(
            "this recipe uses reference = 'altimeter' (curation-only: no TEST/TARGET "
            "pair or report). Run it with the dedicated command:\n"
            "    soba_curate_dataset --recipe <this recipe>"
        )
    if recipe["reference"] == "scat":
        from soba_reference_repo.benchmark.hscat import run_hscat_recipe

        return run_hscat_recipe(args.recipe)
    from soba_reference_repo.benchmark.swot import run_recipe

    return run_recipe(args.recipe)


if __name__ == "__main__":
    raise SystemExit(main())

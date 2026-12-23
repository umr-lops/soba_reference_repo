"""Curation: catalogue -> curated datasets.

- ``recipe``: ``read_recipe``, the one recipe parser and validator, and the recipe modes;
- ``rules``: the clause vocabulary (``clause_mask``, ``_validate_clause``) and ``curate_frame``;
- ``naming``: catalogue and curated file names;
- ``writing``: ``write_curated`` (whole or batch by batch), global attributes, ``merge_curated``;
- ``quality_disclaimers``: the ESA quality-disclaimer database;
- ``run``: the ``soba_curate_dataset`` command (``soba_reference_repo.curate_dataset`` before).

This package was the module ``curation.py``: every name it had is importable from here. A name
set on this package (``curation.BATCH_ROWS = ...``) does not reach the submodule that uses it:
set it there (``curation.writing.BATCH_ROWS``).
"""

# The names of the former module, private ones included (code and tests import them).
from soba_reference_repo.curation.naming import (  # noqa: F401
    POINT_NAME_RE,
    S1_IW_NAME_RE,
    S1_WV_ALTI_NAME_RE,
    S1_WV_BUOY_NAME_RE,
    _CATALOGUE_PRODUCT,
    _curated_filename_parts,
    _parse_catalogue_date,
    _point_match,
    _validate_curated_run,
    curated_filename,
    curated_sar_bounds,
)
from soba_reference_repo.curation.quality_disclaimers import flagged_safe_mask  # noqa: F401
from soba_reference_repo.curation.recipe import (  # noqa: F401
    MODES, is_rcm, is_safe_level, read_recipe,
)
from soba_reference_repo.curation.rules import (  # noqa: F401
    DEFAULT_SWOT_RULES,
    _DATE,
    _DATE_FORMATS,
    _DEFAULT_SPEC,
    _imagette_circstd_mask,
    _is_valid_yyyymmdd,
    _keys,
    _validate_clause,
    clause_mask,
    curate_frame,
    resolve_rules,
    validate_filter_columns,
    validate_rule_order,
)
from soba_reference_repo.curation.writing import (  # noqa: F401
    ANCILLARY_COLUMNS,
    BATCH_ROWS,
    LIBRARY,
    REFERENCE_KIND,
    _CATALOGUE_ROW_ATTRIBUTES,
    curated_global_attributes,
    merge_curated,
    write_curated,
    write_curated_batched,
)

# What the former module imported, for code that reached it through it (``curation.pq``...).
import json  # noqa: F401
import math  # noqa: F401
import re  # noqa: F401
import tomllib  # noqa: F401
from copy import deepcopy  # noqa: F401
from datetime import datetime  # noqa: F401
from pathlib import Path  # noqa: F401

import numpy as np  # noqa: F401
import pandas as pd  # noqa: F401
import pyarrow as pa  # noqa: F401
import pyarrow.parquet as pq  # noqa: F401

from soba_reference_repo import missions, references  # noqa: F401

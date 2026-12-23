"""Former path of this module, kept so that existing imports and patches keep working.

It is ``soba_reference_repo.reports.grd_catalogue``: the same module object.
"""

import sys

from soba_reference_repo.reports import grd_catalogue

if __name__ == "__main__":  # python -m soba_reference_repo.iw_catalogue_report
    raise SystemExit(grd_catalogue.main())
sys.modules[__name__] = grd_catalogue

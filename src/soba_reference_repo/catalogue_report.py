"""Former path of this module, kept so that existing imports and patches keep working.

It is ``soba_reference_repo.reports.wv_catalogue``: the same module object.
"""

import sys

from soba_reference_repo.reports import wv_catalogue

if __name__ == "__main__":  # python -m soba_reference_repo.catalogue_report
    raise SystemExit(wv_catalogue.main())
sys.modules[__name__] = wv_catalogue

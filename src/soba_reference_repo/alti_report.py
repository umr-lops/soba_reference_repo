"""Former path of this module, kept so that existing imports and patches keep working.

It is ``soba_reference_repo.reports.alti``: the same module object.
"""

import sys

from soba_reference_repo.reports import alti

if __name__ == "__main__":  # python -m soba_reference_repo.alti_report
    raise SystemExit(alti.main())
sys.modules[__name__] = alti

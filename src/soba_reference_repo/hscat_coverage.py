"""Former path of this module, kept so that existing imports and patches keep working.

It is ``soba_reference_repo.reports.hscat_coverage``: the same module object.
"""

import sys

from soba_reference_repo.reports import hscat_coverage

sys.modules[__name__] = hscat_coverage

"""Former path of this module, kept so that existing imports and patches keep working.

It is ``soba_reference_repo.reports.curated``: the same module object.
"""

import sys

from soba_reference_repo.reports import curated

sys.modules[__name__] = curated

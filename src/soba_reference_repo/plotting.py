"""Former path of this module, kept so that existing imports and patches keep working.

It is ``soba_reference_repo.reports.plotting``: the same module object.
"""

import sys

from soba_reference_repo.reports import plotting

sys.modules[__name__] = plotting

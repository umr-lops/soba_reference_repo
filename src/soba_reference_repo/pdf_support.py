"""Former path of this module, kept so that existing imports and patches keep working.

It is ``soba_reference_repo.reports.latex``: the same module object.
"""

import sys

from soba_reference_repo.reports import latex

sys.modules[__name__] = latex

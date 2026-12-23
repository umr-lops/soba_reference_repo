"""Former path of this module, kept so that existing imports and patches keep working.

It is ``soba_reference_repo.benchmark.iw_test``: the same module object.
"""

import sys

from soba_reference_repo.benchmark import iw_test

sys.modules[__name__] = iw_test

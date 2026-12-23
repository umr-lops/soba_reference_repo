"""Former path of this module, kept so that existing imports and patches keep working.

It is ``soba_reference_repo.benchmark.product_format``: the same module object.
"""

import sys

from soba_reference_repo.benchmark import product_format

sys.modules[__name__] = product_format

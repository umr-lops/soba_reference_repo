"""Former path of this module, kept so that existing imports and patches keep working.

It is ``soba_reference_repo.validation.catalogue``: the same module object.
"""

import sys

from soba_reference_repo.validation import catalogue

sys.modules[__name__] = catalogue

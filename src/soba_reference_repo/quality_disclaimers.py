"""Former path of this module, kept so that existing imports and patches keep working.

It is ``soba_reference_repo.curation.quality_disclaimers``: the same module object.
"""

import sys

from soba_reference_repo.curation import quality_disclaimers

sys.modules[__name__] = quality_disclaimers

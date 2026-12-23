"""Former path of this module, kept so that existing imports and patches keep working.

It is ``soba_reference_repo.benchmark.challenger``: the same module object.
"""

import sys

from soba_reference_repo.benchmark import challenger

if __name__ == "__main__":  # python -m soba_reference_repo.challenger
    raise SystemExit(challenger.main())
sys.modules[__name__] = challenger

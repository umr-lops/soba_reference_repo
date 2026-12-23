"""Former path of this module, kept so that existing imports and patches keep working.

It is ``soba_reference_repo.curation.run``: the same module object.
"""

import sys

from soba_reference_repo.curation import run

if __name__ == "__main__":  # python -m soba_reference_repo.curate_dataset
    raise SystemExit(run.main())
sys.modules[__name__] = run

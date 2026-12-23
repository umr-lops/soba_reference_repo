"""Former path of this module, kept so that existing imports and patches keep working.

It is ``soba_reference_repo.benchmark.create_test``: the same module object.
"""

import sys

from soba_reference_repo.benchmark import create_test

if __name__ == "__main__":  # python -m soba_reference_repo.create_test_dataset
    raise SystemExit(create_test.main())
sys.modules[__name__] = create_test

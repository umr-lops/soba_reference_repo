"""Former path of this module, kept so that existing imports and patches keep working.

It is ``soba_reference_repo.validation.benchmark``: the same module object.
"""

import sys

from soba_reference_repo.validation import benchmark

if __name__ == "__main__":  # python -m soba_reference_repo.validator
    raise SystemExit(benchmark.main())
sys.modules[__name__] = benchmark

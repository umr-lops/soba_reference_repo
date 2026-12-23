"""Former path of this module, kept so that existing imports and patches keep working.

It is ``soba_reference_repo.benchmark.rename_test_references``: the same module object.
"""

import sys

from soba_reference_repo.benchmark import rename_test_references

if __name__ == "__main__":  # python -m soba_reference_repo.rename_test_references
    raise SystemExit(rename_test_references.main())
sys.modules[__name__] = rename_test_references

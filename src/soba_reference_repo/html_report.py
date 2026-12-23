"""Former path of this module, kept so that existing imports and patches keep working.

It is ``soba_reference_repo.reports.html``: the same module object.
"""

import sys

from soba_reference_repo.reports import html

if __name__ == "__main__":  # python -m soba_reference_repo.html_report
    raise SystemExit(html.main())
sys.modules[__name__] = html

"""Read soba_matchups STAC output: day folders, manifests and Items.

Read-only, with no catalogue logic.
"""

from __future__ import annotations

import fnmatch
import json
import os
import re
from pathlib import Path

DAY = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def find_days(product_dir, start: str, end: str, run=("ocn", "wv"), legacy=True) -> list:
    """The run folder (it holds ``manifest.json`` and ``items/``) of each day, in day order.

    Two soba_matchups layouts are read:

    - the common one, ``<product_dir>/<YYYY-MM-DD>/<product_type>/<mode>/`` with ``run`` =
      ``(product_type, mode)`` (e.g. ``swot/d2/2026-11-20/ocn/wv``);
    - with ``legacy``, the older one where the day folder is the run: ``<day>/`` or
      ``ocn/wv/<day>/``.

    When a day has both, the common layout wins. ``<day>.replaced-*`` folders are not days;
    ``start`` and ``end`` are inclusive.
    """
    root = Path(product_dir)
    common: dict[str, Path] = {}
    old: dict[str, Path] = {}
    for manifest in [*root.glob("*/manifest.json"), *root.glob("*/*/*/manifest.json")]:
        folder = manifest.parent
        if DAY.match(folder.name):
            if legacy:
                old.setdefault(folder.name, folder)
        elif (DAY.match(folder.parent.parent.name) and folder.parent.parent.parent == root
              and (folder.parent.name, folder.name) == tuple(run)):
            common[folder.parent.parent.name] = folder
    found = {**old, **common}
    return [found[day] for day in sorted(found) if start <= day <= end]


def read_manifest(day_dir) -> dict:
    return json.loads((Path(day_dir) / "manifest.json").read_text())


def iter_items(day_dir):
    """Every STAC Item of a day, in file-name order."""
    for path in sorted((Path(day_dir) / "items").glob("*.json")):
        yield json.loads(path.read_text())


def find_beam_days(product_dir, start: str, end: str, beams=None, product_type="grd") -> list:
    """``(beam, run folder)`` of every day and beam folder, in day then beam order.

    RCM matchups are ``<product_dir>/<YYYY-MM-DD>/<product_type>/<beam>/`` (one folder per beam
    mnemonic, e.g. ``sc50md``, ``3m32``; most of them hold no Item). ``beams`` are case-blind
    ``fnmatch`` patterns (default: every beam); ``start`` and ``end`` are inclusive. Only the
    days in range are listed, which matters on a tree with years of days.
    """
    patterns = [b.lower() for b in beams] if beams else None
    root = Path(product_dir)
    with os.scandir(root) as entries:
        days = sorted(e.name for e in entries if DAY.match(e.name) and start <= e.name <= end)
    found = []
    for day in days:
        kind = root / day / product_type
        if not kind.is_dir():
            continue
        with os.scandir(kind) as entries:
            names = sorted(e.name for e in entries if e.is_dir())
        for beam in names:
            if patterns and not any(fnmatch.fnmatchcase(beam.lower(), p) for p in patterns):
                continue
            if (kind / beam / "manifest.json").is_file():
                found.append((beam, kind / beam))
    return found

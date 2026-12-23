"""SWOT KaRIn L2 LR WindWave 2 km cells; one product per release (D0, D2...)."""

from soba_reference_repo.references.base import Reference

SWOT = Reference(
    name="swot",
    kind="swot",
    prefixes=("SWOT", "PODA"),
    release_prefix="PODAAC-SWOT-KARIN-L2-WINDWAVE-",
)

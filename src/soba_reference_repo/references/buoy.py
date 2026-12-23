"""In situ wave buoys (CMEMS in situ wave collection, CERSAT daily files)."""

from soba_reference_repo.references.base import Reference

BUOY = Reference(
    name="buoy",
    kind="buoy",
    prefixes=("INSITU_",),
)

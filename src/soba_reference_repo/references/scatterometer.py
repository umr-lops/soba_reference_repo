"""KNMI L2B scatterometer wind vector cells (HSCAT on HY-2, ASCAT on MetOp)."""

from soba_reference_repo.references.base import Reference

SCATTEROMETER = Reference(
    name="scat",
    kind="scat",
    prefixes=("KNMI",),
    sections={"KNMI-HSCAT-HY2-25km": "HSCAT-25km", "KNMI-ASCAT-METOP-25KM": "ASCAT-25km",
              "KNMI-ASCAT-METOP-12.5km": "ASCAT-12.5km", "KNMI-ASCAT-METOP-5.7KM": "ASCAT-5.7km"},
    titles={
        "HSCAT-25km": "KNMI HSCAT HY-2B/C/D 25 km (KNMI-HSCAT-HY2-25km)",
        "ASCAT-25km": "KNMI ASCAT MetOp-A/B 25 km (KNMI-ASCAT-METOP-25KM)",
        "ASCAT-12.5km": "KNMI ASCAT MetOp-A/B/C 12.5 km coastal (KNMI-ASCAT-METOP-12.5km)",
        "ASCAT-5.7km": "KNMI ASCAT MetOp-B 5.7 km (KNMI-ASCAT-METOP-5.7KM)",
    },
)

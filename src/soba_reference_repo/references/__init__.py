"""The references of the SOBA datasets, and what the pipeline needs to know of each.

Each reference is one ``Reference`` in its own module (``swot.py``, ``scatterometer.py``,
``altimeter.py``, ``buoy.py``). The stages ask this registry rather than carrying their own
tables:

- ``of_name("altimeter")``: the reference of a curation recipe;
- ``kind_of_product(product)``: the ``source <kind>`` of a <refproductname> (``"alti"``);
- ``section_of(product)``: (reference, section) of a product in the IW / RCM documents.

A new reference is a module here, added to ``REFERENCES``; its product names go in
``spec.REF_PRODUCTS``, its matchup fields in ``coalign/products.py`` (WV) or ``coalign/iw.py``,
its document profile in ``reports.grd_catalogue.PROFILES``.
"""

from __future__ import annotations

from soba_reference_repo.references.altimeter import ALTIMETER
from soba_reference_repo.references.base import Reference
from soba_reference_repo.references.buoy import BUOY
from soba_reference_repo.references.scatterometer import SCATTEROMETER
from soba_reference_repo.references.swot import SWOT

REFERENCES = (SWOT, SCATTEROMETER, ALTIMETER, BUOY)
# (prefix, kind) of every product name start, first match wins.
KIND_PREFIXES = tuple((prefix, r.kind) for r in REFERENCES for prefix in r.prefixes)

__all__ = ["ALTIMETER", "BUOY", "KIND_PREFIXES", "REFERENCES", "Reference", "SCATTEROMETER",
           "SWOT", "kind_of_product", "of_kind", "of_name", "of_product", "section_of"]


def of_name(name) -> Reference | None:
    """The reference of a curation recipe ``reference`` (``"altimeter"``)."""
    return next((r for r in REFERENCES if r.name == name), None)


def of_kind(kind) -> Reference | None:
    """The reference of a ``source <kind>`` (``"alti"``)."""
    return next((r for r in REFERENCES if r.kind == kind), None)


def of_product(product: str) -> Reference | None:
    """The reference a <refproductname> belongs to."""
    return next((r for r in REFERENCES if r.owns(product)), None)


def kind_of_product(product: str) -> str | None:
    """The ``source <kind>`` of a <refproductname> (``"alti"``), None if no reference owns it."""
    reference = of_product(product)
    return reference.kind if reference else None


def section_of(product: str) -> tuple[Reference, str] | None:
    """(reference, section) of a product in the IW / RCM documents, None if it has none."""
    for reference in REFERENCES:
        section = reference.section(product)
        if section:
            return reference, section
    return None

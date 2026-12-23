"""What the pipeline needs to know of one reference (SWOT, altimeters, scatterometers, buoys)."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True, eq=False)
class Reference:
    """One reference: its names in the recipes, the files and the documents, declared once."""

    name: str                 # ``reference`` of the soba_curate_dataset recipes: "altimeter"
    kind: str                 # ``source <kind>`` global attribute, report family: "alti"
    prefixes: tuple           # how its <refproductname>s start: ("CMEM", "CCI-", "C3S-")
    # Sections of the IW / RCM documents: product -> section, and section -> title.
    sections: dict = field(default_factory=dict)
    titles: dict = field(default_factory=dict)
    # Products named <release_prefix><release> (SWOT): the section is the release.
    release_prefix: str | None = None

    def owns(self, product: str) -> bool:
        """Whether a <refproductname> is one of this reference's products."""
        return product.startswith(self.prefixes)

    def section(self, product: str) -> str | None:
        """The section of the IW / RCM documents that ``product`` goes in, if any."""
        if self.release_prefix and product.startswith(self.release_prefix):
            return product[len(self.release_prefix):] or None
        return self.sections.get(product)

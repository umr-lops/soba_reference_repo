"""Reference products: which STAC point fields become reference parameters and ``ref_flag``.

The spec calls the parameter columns ``ref_param[_1,2,...N]`` and says their names differ per
dataset (for example ``windspeed_scat``, ``winddirection_scat``), so each is named after its
dataset. Only what a benchmark needs is kept: wind speed and direction for scatterometers,
significant wave height for altimeters and SWOT.

One entry per ``reference_product`` written by ``soba_matchups`` in a day manifest. Adding a
product is one entry here, nothing else changes.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Reference:
    """How one STAC reference product maps onto the catalogue."""

    name: str  # <refproductname> of the file name (spec section 1.1)
    params: tuple  # ((catalogue column, STAC point field), ...) in column order
    flag: str | None  # STAC point field copied to ref_flag; None = the product has none (null)


_SCAT = (("windspeed_scat", "wind_speed"), ("winddirection_scat", "wind_direction_to"))
_ASCAT_FLAG = "quality_flag"

REFERENCES = {
    "KNMI_HSCAT_HY2B_25KM": Reference("KNMI-HSCAT-HY2-25km", _SCAT, _ASCAT_FLAG),
    "KNMI_HSCAT_HY2C_25KM": Reference("KNMI-HSCAT-HY2-25km", _SCAT, _ASCAT_FLAG),
    "KNMI_ASCAT_METOPB_12P5KM": Reference("KNMI-ASCAT-METOP-12.5km", _SCAT, _ASCAT_FLAG),
    "KNMI_ASCAT_METOPC_12P5KM": Reference("KNMI-ASCAT-METOP-12.5km", _SCAT, _ASCAT_FLAG),
    "KNMI_ASCAT_METOPB_25KM": Reference("KNMI-ASCAT-METOP-25KM", _SCAT, _ASCAT_FLAG),
    "KNMI_ASCAT_METOPB_5P7KM": Reference("KNMI-ASCAT-METOP-5.7KM", _SCAT, _ASCAT_FLAG),
    "CMEMS_WAV_L3_ALTI_VAVH": Reference(
        "CMEMS-WAV-L3-ALTI-TAC", (("swh_alti", "VAVH"),), None
    ),
    "ESACCI_SEASTATE_L2P_V5": Reference(
        "CCI-SEA-STATE-ALTI-L2-V5", (("swh_alti", "swh"),), "swh_quality_level",
    ),
    # C3S wave L2P interim: the CCI Sea State files of the C3S service, same variables.
    # The name is not in the spec yet.
    "C3S_WAVE_L2P_INTERIM": Reference(
        "C3S-WAVE-L2P-INTERIM", (("swh_alti", "swh"),), "swh_quality_level",
    ),
    # Spec 1.5.0: the SWOT name carries the release of the run (D0, D2), as the matchups do.
    "PODAAC_SWOT_KARIN_L2_WINDWAVE_D0": Reference(
        "PODAAC-SWOT-KARIN-L2-WINDWAVE-D0", (("swh_swot", "swh_karin"),), "swh_karin_qual",
    ),
    "PODAAC_SWOT_KARIN_L2_WINDWAVE_D2": Reference(
        "PODAAC-SWOT-KARIN-L2-WINDWAVE-D2", (("swh_swot", "swh_karin"),), "swh_karin_qual",
    ),
}


def reference_for(product: str) -> Reference:
    """The mapping of a STAC ``reference_product``; unknown products fail loudly."""
    if product not in REFERENCES:
        raise ValueError(f"no catalogue mapping for reference product {product!r}; "
                         f"known: {sorted(REFERENCES)}")
    return REFERENCES[product]


def product_name(reference: Reference, reference_version: str | None = None) -> str:
    """``<refproductname>`` of the file name.

    SWOT is named after the release of the run (``...-D0``, ``...-D2``, spec 1.5.0), not after
    the processing (PGD0 / PID0) of each granule, so ``reference_version`` no longer matters.
    """
    return reference.name

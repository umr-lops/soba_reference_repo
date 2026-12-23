"""Altimeter 1 Hz significant wave heights (ESA CCI Sea State, CMEMS L3, C3S)."""

from soba_reference_repo.references.base import Reference

ALTIMETER = Reference(
    name="altimeter",
    kind="alti",
    prefixes=("CMEM", "CCI-", "C3S-"),
    sections={"CCI-SEA-STATE-ALTI-L2-V5": "CCI", "CMEMS-WAV-L3-ALTI-TAC": "CMEMS",
              "C3S-WAVE-L2P-INTERIM": "C3S"},
    titles={"CCI": "ESA CCI Sea State v5 L2P (CCI-SEA-STATE-ALTI-L2-V5)",
            "CMEMS": "CMEMS L3 NRT VAVH (CMEMS-WAV-L3-ALTI-TAC)",
            "C3S": "C3S wave L2P interim (C3S-WAVE-L2P-INTERIM)"},
)

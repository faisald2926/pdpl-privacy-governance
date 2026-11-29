"""Company builders. Each module exposes ``META`` (DbMeta) and ``build(db)``."""

from __future__ import annotations

from . import manara_schools, masar_fintech, nawras_telecom, qafila_logistics, rawabi_retail, shifa_clinic

# Build / load order. Split (train/test) is declared in each module's META.
COMPANIES = [rawabi_retail, shifa_clinic, masar_fintech, nawras_telecom, manara_schools, qafila_logistics]

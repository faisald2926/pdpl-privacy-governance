"""Static reference lists (names, places, products, medical terms...).

All lists are generic vocabulary: common given names and family names, public
geography and generic product/medical terms. Combinations produced by the
generator are random and fictional.
"""

from __future__ import annotations


def parse_table(block: str, n: int | None = None) -> list[tuple[str, ...]]:
    """Parse a ``a|b|c`` multi-line block into tuples (blank lines and # comments skipped)."""
    out: list[tuple[str, ...]] = []
    for raw in block.strip().splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        parts = tuple(p.strip() for p in line.split("|"))
        if n is not None and len(parts) != n:
            raise ValueError(f"expected {n} fields: {line!r}")
        out.append(parts)
    return out

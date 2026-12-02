"""Plain-text daily brief built from one or more digests."""
from __future__ import annotations

from typing import Iterable, List

from app.services.intel.schema import IntelDigest, SourceStatus


def format_brief(digests: Iterable[IntelDigest], max_items: int = 5) -> str:
    digests: List[IntelDigest] = list(digests)
    if not digests:
        return "TradeCraft research brief — nothing to report"

    lines = [f"TradeCraft research brief — {digests[0].as_of.isoformat()}"]
    for digest in digests:
        count = len(digest.fused)
        plural = "" if count == 1 else "s"
        lines.append("")
        lines.append(f"{digest.query} — {count} item{plural} ({digest.window_days}d)")

        degraded = [
            f"{source}: {status.value}"
            for source, status in digest.source_status.items()
            if status is not SourceStatus.OK
        ]
        if degraded:
            lines.append("  sources: " + ", ".join(degraded))

        for fused in digest.fused[:max_items]:
            marker = "" if fused.in_window else " [older]"
            lines.append(
                f"  - {fused.item.title[:100]} ({','.join(fused.sources)}){marker}"
            )
        if count == 0:
            lines.append("  no evidence in window")
    return "\n".join(lines)

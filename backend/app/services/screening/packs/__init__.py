"""Screener presets built on the platform's own bars and financials."""
from __future__ import annotations

from typing import Dict, List, Optional

from app.services.screening.packs.base import PackResult, ScreenPack
from app.services.screening.packs.canslim import CanslimPack
from app.services.screening.packs.pead import PeadPack
from app.services.screening.packs.stockbee import StockbeeBurstPack
from app.services.screening.packs.vcp import VcpPack

PACKS: List[ScreenPack] = [VcpPack(), StockbeeBurstPack(), PeadPack(), CanslimPack()]
_BY_SLUG: Dict[str, ScreenPack] = {pack.slug: pack for pack in PACKS}


def list_packs() -> List[Dict[str, str]]:
    return [
        {"slug": pack.slug, "title": pack.title, "description": pack.description}
        for pack in PACKS
    ]


def get_pack(slug: str) -> Optional[ScreenPack]:
    return _BY_SLUG.get(slug)


__all__ = ["PACKS", "PackResult", "ScreenPack", "get_pack", "list_packs"]

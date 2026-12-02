"""arXiv — keyless Atom feed."""
from __future__ import annotations

import time
import xml.etree.ElementTree as StdlibET
from datetime import datetime

from defusedxml import ElementTree as ET
from defusedxml.common import DefusedXmlException

from app.services.intel.schema import IntelItem, SourceResult, SourceStatus
from app.services.intel.sources.base import SourceAdapter

_NS = {"atom": "http://www.w3.org/2005/Atom"}
_ParseError = (StdlibET.ParseError, DefusedXmlException)


def _parse_ts(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


class ArxivAdapter(SourceAdapter):
    name = "arxiv"
    reliability = 0.90
    requires_auth = False

    def __init__(self, client, base_url: str = "https://export.arxiv.org/api") -> None:
        self.client = client
        self.base_url = base_url.rstrip("/")

    def search(self, query: str, *, since: datetime, limit: int) -> SourceResult:
        started = time.perf_counter()
        params = {
            "search_query": f"all:{query}",
            "sortBy": "submittedDate",
            "sortOrder": "descending",
            "max_results": max(1, min(limit, 50)),
        }
        try:
            response = self.client.get(f"{self.base_url}/query", params=params)
        except Exception as exc:
            return SourceResult(
                source=self.name, status=SourceStatus.ERROR, error=str(exc),
                latency_ms=int((time.perf_counter() - started) * 1000),
            )
        latency = int((time.perf_counter() - started) * 1000)
        if response.status_code == 429:
            return SourceResult(
                source=self.name, status=SourceStatus.RATE_LIMITED, degraded=True,
                error="429 rate limited", latency_ms=latency,
            )
        if response.status_code >= 400:
            return SourceResult(
                source=self.name, status=SourceStatus.ERROR,
                error=f"HTTP {response.status_code}", latency_ms=latency,
            )

        try:
            root = ET.fromstring(response.text)
        except _ParseError as exc:
            return SourceResult(
                source=self.name, status=SourceStatus.ERROR,
                error=f"invalid Atom: {exc}", latency_ms=latency,
            )

        items = []
        for entry in root.findall("atom:entry", _NS):
            link = (entry.findtext("atom:id", default="", namespaces=_NS) or "").strip()
            published = _parse_ts(
                (entry.findtext("atom:published", default="", namespaces=_NS) or "").strip()
            )
            if published is not None and published < since.replace(
                tzinfo=published.tzinfo
            ):
                continue
            author = (
                entry.findtext("atom:author/atom:name", default="", namespaces=_NS) or ""
            ).strip()
            items.append(
                IntelItem(
                    source=self.name,
                    source_id=link.rsplit("/", 1)[-1],
                    url=link,
                    title=" ".join(
                        (entry.findtext("atom:title", default="", namespaces=_NS) or "").split()
                    ),
                    snippet=" ".join(
                        (entry.findtext("atom:summary", default="", namespaces=_NS) or "").split()
                    ),
                    author=author,
                    published_at=published,
                )
            )
        return SourceResult(
            source=self.name, status=SourceStatus.OK, items=items, latency_ms=latency
        )

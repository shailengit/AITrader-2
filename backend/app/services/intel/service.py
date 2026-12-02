"""Fan out a query to every available source, then fuse the rankings."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, time, timedelta, timezone
from typing import Dict, Iterable, List, Optional

from app.services.intel.fusion import mark_window, reciprocal_rank_fusion, sort_with_window
from app.services.intel.health import SourceHealth
from app.services.intel.schema import (
    IntelDigest,
    SourceResult,
    SourceStatus,
)
from app.services.intel.sources.base import SourceAdapter

_HEALTHY = {
    SourceStatus.OK,
    SourceStatus.PARTIAL,
    # "Not applicable" (e.g. StockTwits on a topic) is not a network failure.
    SourceStatus.DISABLED,
}


class IntelService:
    def __init__(
        self,
        adapters: Iterable[SourceAdapter],
        health: Optional[SourceHealth] = None,
        max_workers: int = 4,
    ) -> None:
        self.adapters: List[SourceAdapter] = list(adapters)
        self.health = health or SourceHealth()
        self.max_workers = max_workers

    def _safe_search(
        self, adapter: SourceAdapter, query: str, since: datetime, limit: int
    ) -> SourceResult:
        try:
            return adapter.search(query, since=since, limit=limit)
        except Exception as exc:  # an adapter must never take down the fanout
            return SourceResult(
                source=adapter.name, status=SourceStatus.ERROR, error=str(exc)
            )

    def search(
        self,
        query: str,
        *,
        as_of: Optional[date] = None,
        window_days: int = 30,
        limit_per_source: int = 15,
    ) -> IntelDigest:
        as_of = as_of or date.today()
        since = datetime.combine(
            as_of - timedelta(days=window_days), time.min, tzinfo=timezone.utc
        )

        skipped: Dict[str, SourceStatus] = {}
        runnable: List[SourceAdapter] = []
        for adapter in self.adapters:
            if self.health.is_available(adapter.name):
                runnable.append(adapter)
            else:
                skipped[adapter.name] = SourceStatus.DISABLED

        results: List[SourceResult] = []
        if runnable:
            workers = max(1, min(self.max_workers, len(runnable)))
            with ThreadPoolExecutor(max_workers=workers) as pool:
                futures = [
                    pool.submit(self._safe_search, adapter, query, since, limit_per_source)
                    for adapter in runnable
                ]
                results = [future.result() for future in futures]

        by_name = {result.source: result for result in results}
        for result in results:
            self.health.record(result.source, ok=result.status in _HEALTHY)

        fused = reciprocal_rank_fusion(results)
        mark_window(fused, as_of=as_of, window_days=window_days)
        ordered = sort_with_window(fused)

        # Preserve adapter order so the digest is deterministic.
        status: Dict[str, SourceStatus] = {}
        for adapter in self.adapters:
            if adapter.name in by_name:
                status[adapter.name] = by_name[adapter.name].status
            elif adapter.name in skipped:
                status[adapter.name] = skipped[adapter.name]

        return IntelDigest(
            query=query,
            as_of=as_of,
            window_days=window_days,
            fused=ordered,
            source_status=status,
        )


def default_adapters() -> List[SourceAdapter]:
    """Keyless sources only; keyed sources stay behind explicit env flags."""
    import httpx

    from app.services.intel.sources.arxiv import ArxivAdapter
    from app.services.intel.sources.github import GitHubAdapter
    from app.services.intel.sources.hackernews import HackerNewsAdapter
    from app.services.intel.sources.stocktwits import StockTwitsAdapter

    client = httpx.Client(timeout=15.0, follow_redirects=True)
    return [
        HackerNewsAdapter(client),
        ArxivAdapter(client),
        GitHubAdapter(client),
        StockTwitsAdapter(client),
    ]

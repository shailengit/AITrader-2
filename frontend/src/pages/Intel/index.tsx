import { useState } from 'react';
import { request } from '@/lib/api';
import { Badge, Button, Card, Input } from '@/components/ui';

interface IntelItem {
  source: string;
  source_id: string;
  url: string;
  title: string;
  snippet: string;
  author: string;
  published_at: string | null;
}

interface FusedItem {
  item: IntelItem;
  score: number;
  in_window: boolean;
  sources: string[];
}

interface Digest {
  query: string;
  as_of: string;
  window_days: number;
  schema_version: string;
  fused: FusedItem[];
  source_status: Record<string, string>;
  query_id: string | null;
  stored: boolean;
}

const STATUS_VARIANT: Record<string, 'emerald' | 'amber' | 'zinc' | 'red'> = {
  ok: 'emerald',
  partial: 'amber',
  rate_limited: 'amber',
  disabled: 'zinc',
  error: 'red',
};

const WINDOWS = [7, 30, 90];

function statusLabel(status: string) {
  return status.replace('_', ' ');
}

export default function Intel() {
  const [query, setQuery] = useState('NVDA');
  const [windowDays, setWindowDays] = useState(30);
  const [digest, setDigest] = useState<Digest | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');

  const search = async () => {
    const text = query.trim();
    if (!text) return;
    setLoading(true);
    setError('');
    try {
      const result = await request<Digest>('/intel/search', {
        method: 'POST',
        body: { query: text, window_days: windowDays, limit_per_source: 15 },
      });
      setDigest(result);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Research run failed');
      setDigest(null);
    } finally {
      setLoading(false);
    }
  };

  return (
    <div style={{ maxWidth: 1280, margin: '0 auto', padding: '32px 24px' }}>
      <div style={{ marginBottom: 8 }}>
        <h1 style={{ fontSize: 28, fontWeight: 700 }}>Research Desk</h1>
        <p style={{ color: 'var(--muted)', fontSize: 14, marginTop: 4 }}>
          Grounded fanout across Hacker News, arXiv, GitHub and StockTwits. Every source reports
          its own status — an empty result is never presented as “no news”.
        </p>
      </div>

      <Card style={{ padding: 24, marginTop: 24, display: 'flex', gap: 16, alignItems: 'flex-end' }}>
        <Input
          label="Topic or ticker"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          onKeyDown={(e) => e.key === 'Enter' && search()}
          placeholder="e.g. NVDA, AI capex, GPU demand"
          style={{ flex: 1 }}
        />
        <div>
          <div style={{ color: 'var(--muted)', fontSize: 12, textTransform: 'uppercase', letterSpacing: '0.05em', marginBottom: 8 }}>
            Window
          </div>
          <div style={{ display: 'flex', gap: 8 }}>
            {WINDOWS.map((days) => (
              <Button
                key={days}
                variant={windowDays === days ? 'primary' : 'secondary'}
                size="sm"
                onClick={() => setWindowDays(days)}
              >
                {days}d
              </Button>
            ))}
          </div>
        </div>
        <Button onClick={search} disabled={loading || !query.trim()}>
          {loading ? 'Researching…' : 'Search'}
        </Button>
      </Card>

      {error && (
        <Card style={{ padding: 16, marginTop: 16, borderColor: 'var(--bad, #ef4444)' }}>
          <span style={{ color: 'var(--bad, #ef4444)', fontSize: 14 }}>{error}</span>
        </Card>
      )}

      {loading && (
        <div style={{ marginTop: 24, color: 'var(--muted)', fontSize: 14 }}>
          Fanning out to {Object.keys(digest?.source_status ?? {}).length || 4} sources…
        </div>
      )}

      {digest && !loading && (
        <div style={{ marginTop: 24, display: 'grid', gap: 16 }}>
          <Card style={{ padding: 20 }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 16, flexWrap: 'wrap' }}>
              <div>
                <div style={{ fontSize: 16, fontWeight: 600 }}>{digest.query}</div>
                <div style={{ color: 'var(--muted)', fontSize: 13, marginTop: 2 }}>
                  as of {digest.as_of} · {digest.window_days}-day window · schema {digest.schema_version}
                </div>
              </div>
              <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
                {Object.entries(digest.source_status).map(([source, status]) => (
                  <Badge key={source} variant={STATUS_VARIANT[status] ?? 'zinc'} size="sm">
                    {source}: {statusLabel(status)}
                  </Badge>
                ))}
              </div>
            </div>
            {!digest.stored && (
              <div style={{ color: 'var(--muted)', fontSize: 12, marginTop: 8 }}>
                Not persisted (research store unavailable) — results are live only.
              </div>
            )}
          </Card>

          {digest.fused.length === 0 ? (
            <Card style={{ padding: 32, textAlign: 'center', color: 'var(--muted)' }}>
              No evidence in the window. The source statuses above show what was actually reachable.
            </Card>
          ) : (
            <div style={{ display: 'grid', gap: 8 }}>
              {digest.fused.map((fused, index) => (
                <Card key={fused.item.url} hover style={{ padding: 16 }}>
                  <div style={{ display: 'flex', gap: 12, alignItems: 'baseline' }}>
                    <span style={{ color: 'var(--muted)', fontSize: 12, width: 24, textAlign: 'right' }}>
                      {index + 1}
                    </span>
                    <div style={{ flex: 1, minWidth: 0 }}>
                      <a
                        href={fused.item.url}
                        target="_blank"
                        rel="noreferrer"
                        style={{ color: 'var(--foreground)', fontWeight: 600, fontSize: 15, textDecoration: 'none' }}
                      >
                        {fused.item.title}
                      </a>
                      {fused.item.snippet && (
                        <div style={{ color: 'var(--muted)', fontSize: 13, marginTop: 4, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                          {fused.item.snippet}
                        </div>
                      )}
                      <div style={{ display: 'flex', gap: 8, marginTop: 8, flexWrap: 'wrap', alignItems: 'center' }}>
                        {fused.sources.map((source) => (
                          <Badge key={source} variant="blue" size="sm">{source}</Badge>
                        ))}
                        {!fused.in_window && (
                          <Badge variant="amber" size="sm">outside window</Badge>
                        )}
                        {fused.item.published_at && (
                          <span style={{ color: 'var(--subtle)', fontSize: 12 }}>
                            {new Date(fused.item.published_at).toLocaleDateString()}
                          </span>
                        )}
                      </div>
                    </div>
                    <span style={{ color: 'var(--muted)', fontSize: 12, fontFamily: 'var(--font-mono, monospace)' }}>
                      {fused.score.toFixed(4)}
                    </span>
                  </div>
                </Card>
              ))}
            </div>
          )}
        </div>
      )}
    </div>
  );
}

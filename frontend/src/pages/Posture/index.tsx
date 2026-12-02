import { useEffect, useState } from 'react';
import { request } from '@/lib/api';
import { Badge, Button, Card } from '@/components/ui';

interface Posture {
  as_of: string;
  breadth_score: number;
  pct_above_ma20: number;
  pct_above_ma50: number;
  pct_above_ma200: number;
  uptrend_ratio: number;
  ftd_date: string | null;
  ftd_status: string;
  distribution_count: number;
  distribution_status: string;
  top_risk: number;
  top_status: string;
  universe_size: number;
}

interface PackInfo {
  slug: string;
  title: string;
  description: string;
}

interface PackHit {
  ticker: string;
  score: number;
  reasons: string[];
  metrics: Record<string, number>;
}

interface PackRun {
  pack: string;
  as_of: string;
  universe_size: number;
  n_hits: number;
  results: PackHit[];
  stored?: boolean;
}

const RISK_VARIANT: Record<string, 'emerald' | 'amber' | 'red' | 'zinc'> = {
  LOW: 'emerald',
  NORMAL: 'emerald',
  ELEVATED: 'amber',
  CAUTION: 'amber',
  HIGH: 'red',
  SEVERE: 'red',
};

function Stat({ label, value, sub }: { label: string; value: string; sub?: string }) {
  return (
    <Card style={{ padding: 20, minWidth: 160 }}>
      <div style={{ color: 'var(--muted)', fontSize: 12, textTransform: 'uppercase', letterSpacing: '0.05em' }}>
        {label}
      </div>
      <div style={{ fontSize: 24, fontWeight: 700, marginTop: 6 }}>{value}</div>
      {sub && <div style={{ color: 'var(--muted)', fontSize: 13, marginTop: 4 }}>{sub}</div>}
    </Card>
  );
}

export default function Posture() {
  const [posture, setPosture] = useState<Posture | null>(null);
  const [cached, setCached] = useState<boolean | null>(null);
  const [packs, setPacks] = useState<PackInfo[]>([]);
  const [runs, setRuns] = useState<Record<string, PackRun>>({});
  const [loading, setLoading] = useState(false);
  const [packLoading, setPackLoading] = useState('');
  const [error, setError] = useState('');

  useEffect(() => {
    request<{ cached: boolean; posture: Posture }>('/posture/today')
      .then((res) => {
        setPosture(res.posture);
        setCached(res.cached);
      })
      .catch((err) => setError(err instanceof Error ? err.message : 'Posture unavailable'));
    request<{ packs: PackInfo[] }>('/screener/packs')
      .then((res) => setPacks(res.packs))
      .catch(() => setPacks([]));
  }, []);

  const refresh = async () => {
    setLoading(true);
    setError('');
    try {
      const res = await request<{ posture: Posture }>('/posture/compute', {
        // A full-universe build reads hundreds of tickers; keep the interactive run small.
        query: { universe_limit: 150 },
      });
      setPosture(res.posture);
      setCached(false);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Refresh failed');
    } finally {
      setLoading(false);
    }
  };

  const runPack = async (slug: string) => {
    setPackLoading(slug);
    setError('');
    try {
      const res = await request<PackRun>(`/screener/packs/${slug}/run`, {
        method: 'POST',
        body: { universe_limit: 120 },
      });
      setRuns((prev) => ({ ...prev, [slug]: res }));
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Pack run failed');
    } finally {
      setPackLoading('');
    }
  };

  return (
    <div style={{ maxWidth: 1280, margin: '0 auto', padding: '32px 24px' }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', flexWrap: 'wrap', gap: 16 }}>
        <div>
          <h1 style={{ fontSize: 28, fontWeight: 700 }}>Market Posture</h1>
          <p style={{ color: 'var(--muted)', fontSize: 14, marginTop: 4 }}>
            Breadth, follow-through, distribution days and top risk — then run a screener pack against the tape.
          </p>
        </div>
        <Button variant="secondary" onClick={refresh} disabled={loading}>
          {loading ? 'Recomputing…' : 'Recompute (150 tickers)'}
        </Button>
      </div>

      {error && (
        <Card style={{ padding: 16, marginTop: 16 }}>
          <span style={{ color: 'var(--bad, #ef4444)', fontSize: 14 }}>{error}</span>
        </Card>
      )}

      {posture && (
        <>
          <div style={{ display: 'flex', gap: 12, flexWrap: 'wrap', marginTop: 24 }}>
            <Stat label="Breadth" value={`${posture.breadth_score.toFixed(0)}`}
              sub={`MA20 ${posture.pct_above_ma20.toFixed(0)}% · MA50 ${posture.pct_above_ma50.toFixed(0)}% · MA200 ${posture.pct_above_ma200.toFixed(0)}%`} />
            <Stat label="Uptrend ratio" value={`${posture.uptrend_ratio.toFixed(0)}%`}
              sub="above a rising MA50" />
            <Stat label="Distribution" value={`${posture.distribution_count} days`}
              sub={posture.distribution_status} />
            <Stat label="Top risk" value={`${posture.top_risk.toFixed(0)}`}
              sub={posture.top_status} />
            <Stat label="Follow-through" value={posture.ftd_status}
              sub={posture.ftd_date ?? 'no confirmed FTD'} />
          </div>

          <div style={{ display: 'flex', gap: 8, marginTop: 12, flexWrap: 'wrap' }}>
            <Badge variant="zinc" size="sm">as of {posture.as_of}</Badge>
            <Badge variant={RISK_VARIANT[posture.distribution_status] ?? 'zinc'} size="sm">
              distribution: {posture.distribution_status}
            </Badge>
            <Badge variant={RISK_VARIANT[posture.top_status] ?? 'zinc'} size="sm">
              top: {posture.top_status}
            </Badge>
            <Badge variant={cached ? 'blue' : 'emerald'} size="sm">
              {cached ? 'cached' : 'fresh'} · {posture.universe_size} tickers
            </Badge>
          </div>
        </>
      )}

      <h2 style={{ fontSize: 20, fontWeight: 600, marginTop: 40 }}>Screener packs</h2>
      <div style={{ display: 'grid', gap: 12, marginTop: 16 }}>
        {packs.map((pack) => {
          const run = runs[pack.slug];
          return (
            <Card key={pack.slug} style={{ padding: 20 }}>
              <div style={{ display: 'flex', justifyContent: 'space-between', gap: 16, flexWrap: 'wrap' }}>
                <div>
                  <div style={{ fontWeight: 600 }}>{pack.title}</div>
                  <div style={{ color: 'var(--muted)', fontSize: 13, marginTop: 4 }}>{pack.description}</div>
                </div>
                <Button size="sm" variant="secondary" onClick={() => runPack(pack.slug)}
                  disabled={packLoading === pack.slug}>
                  {packLoading === pack.slug ? 'Running…' : 'Run'}
                </Button>
              </div>

              {run && (
                <div style={{ marginTop: 16 }}>
                  <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', marginBottom: 8 }}>
                    <Badge variant="blue" size="sm">{run.n_hits} hits</Badge>
                    <Badge variant="zinc" size="sm">from {run.universe_size} tickers</Badge>
                    {run.stored === false && <Badge variant="amber" size="sm">not saved</Badge>}
                  </div>
                  {run.results.length === 0 ? (
                    <div style={{ color: 'var(--muted)', fontSize: 14 }}>
                      No name passes this pack in the current tape.
                    </div>
                  ) : (
                    <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 14 }}>
                      <thead>
                        <tr style={{ color: 'var(--muted)', textAlign: 'left' }}>
                          <th style={{ padding: '6px 4px' }}>Ticker</th>
                          <th style={{ padding: '6px 4px' }}>Score</th>
                          <th style={{ padding: '6px 4px' }}>Why</th>
                        </tr>
                      </thead>
                      <tbody>
                        {run.results.slice(0, 25).map((hit) => (
                          <tr key={hit.ticker} style={{ borderTop: '1px solid var(--border)' }}>
                            <td style={{ padding: '6px 4px', fontWeight: 600 }}>{hit.ticker}</td>
                            <td style={{ padding: '6px 4px', fontFamily: 'var(--font-mono, monospace)' }}>
                              {hit.score.toFixed(1)}
                            </td>
                            <td style={{ padding: '6px 4px', color: 'var(--muted)' }}>
                              {hit.reasons.join(' · ')}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  )}
                </div>
              )}
            </Card>
          );
        })}
      </div>
    </div>
  );
}

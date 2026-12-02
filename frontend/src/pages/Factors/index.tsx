import { useEffect, useMemo, useState } from 'react';
import { request } from '@/lib/api';
import { Badge, Button, Card, Input } from '@/components/ui';

interface FactorInfo {
  name: string;
  family: string;
  direction: number;
  description: string;
}

interface IcRow {
  ic_mean: number;
  ic_std: number;
  icir: number;
  n: number;
  direction: number;
  family: string;
}

interface IcResponse {
  as_of: string;
  horizon: number;
  universe_size: number;
  factors: Record<string, IcRow>;
}

function todayIso() {
  return new Date().toISOString().slice(0, 10);
}

export default function Factors() {
  const [catalog, setCatalog] = useState<FactorInfo[]>([]);
  const [tickers, setTickers] = useState('');
  const [asOf, setAsOf] = useState(todayIso());
  const [horizon, setHorizon] = useState(5);
  const [limit, setLimit] = useState(100);
  const [ic, setIc] = useState<IcResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');

  useEffect(() => {
    request<{ factors: FactorInfo[] }>('/factors')
      .then((res) => setCatalog(res.factors))
      .catch(() => setCatalog([]));
  }, []);

  const runIc = async () => {
    setLoading(true);
    setError('');
    try {
      const list = tickers
        .split(',')
        .map((t) => t.trim().toUpperCase())
        .filter(Boolean);
      const res = await request<IcResponse>('/factors/ic', {
        method: 'POST',
        body: {
          as_of: asOf,
          horizon,
          universe_limit: limit,
          tickers: list.length ? list : undefined,
        },
      });
      setIc(res);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'IC run failed');
      setIc(null);
    } finally {
      setLoading(false);
    }
  };

  const rows = useMemo(() => {
    if (!ic) return [];
    return Object.entries(ic.factors)
      .map(([name, row]) => ({ name, ...row }))
      .sort((a, b) => Math.abs(b.ic_mean) - Math.abs(a.ic_mean));
  }, [ic]);

  return (
    <div style={{ maxWidth: 1280, margin: '0 auto', padding: '32px 24px' }}>
      <h1 style={{ fontSize: 28, fontWeight: 700 }}>Factors</h1>
      <p style={{ color: 'var(--muted)', fontSize: 14, marginTop: 4 }}>
        16 factors computed from OHLCV, scored against forward returns by per-date Spearman IC.
        A factor is worth keeping only if its IC is stable, not just large.
      </p>

      <Card style={{ padding: 24, marginTop: 24, display: 'flex', gap: 16, alignItems: 'flex-end', flexWrap: 'wrap' }}>
        <Input
          label="Tickers (optional)"
          placeholder={`top ${limit} by market cap`}
          value={tickers}
          onChange={(e) => setTickers(e.target.value)}
          style={{ flex: 1, minWidth: 260 }}
        />
        <Input label="As of" type="date" value={asOf} onChange={(e) => setAsOf(e.target.value)} style={{ width: 180 }} />
        <div>
          <div style={{ color: 'var(--muted)', fontSize: 12, textTransform: 'uppercase', letterSpacing: '0.05em', marginBottom: 8 }}>
            Horizon
          </div>
          <div style={{ display: 'flex', gap: 8 }}>
            {[5, 10, 20].map((h) => (
              <Button key={h} size="sm" variant={horizon === h ? 'primary' : 'secondary'} onClick={() => setHorizon(h)}>
                {h}d
              </Button>
            ))}
          </div>
        </div>
        <Input label="Universe" type="number" value={limit}
          onChange={(e) => setLimit(Number(e.target.value))} style={{ width: 110 }} />
        <Button onClick={runIc} disabled={loading}>
          {loading ? 'Running IC…' : 'Run IC bench'}
        </Button>
      </Card>

      <div style={{ color: 'var(--subtle)', fontSize: 12, marginTop: 8 }}>
        The bench loads up to {limit} tickers and can take a minute. Fewer tickers = faster.
      </div>

      {error && (
        <Card style={{ padding: 16, marginTop: 16 }}>
          <span style={{ color: 'var(--bad, #ef4444)', fontSize: 14 }}>{error}</span>
        </Card>
      )}

      {ic && (
        <Card style={{ padding: 20, marginTop: 24 }}>
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 12 }}>
            <div style={{ fontWeight: 600 }}>IC results</div>
            <div style={{ display: 'flex', gap: 8 }}>
              <Badge variant="blue" size="sm">as of {ic.as_of}</Badge>
              <Badge variant="zinc" size="sm">{ic.horizon}d horizon</Badge>
              <Badge variant="zinc" size="sm">{ic.universe_size} tickers</Badge>
            </div>
          </div>

          {rows.length === 0 ? (
            <div style={{ color: 'var(--muted)', marginTop: 16 }}>
              Not enough overlapping history to score the factors.
            </div>
          ) : (
            <table style={{ width: '100%', borderCollapse: 'collapse', marginTop: 16, fontSize: 14 }}>
              <thead>
                <tr style={{ color: 'var(--muted)', textAlign: 'left' }}>
                  <th style={{ padding: '8px 4px' }}>Factor</th>
                  <th style={{ padding: '8px 4px' }}>Family</th>
                  <th style={{ padding: '8px 4px' }}>IC mean</th>
                  <th style={{ padding: '8px 4px' }}>IC std</th>
                  <th style={{ padding: '8px 4px' }}>ICIR</th>
                  <th style={{ padding: '8px 4px' }}>n</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((row) => (
                  <tr key={row.name} style={{ borderTop: '1px solid var(--border)' }}>
                    <td style={{ padding: '8px 4px', fontWeight: 600 }}>
                      {row.name}
                      {row.direction < 0 && (
                        <span style={{ color: 'var(--muted)', fontWeight: 400 }}> (inverted)</span>
                      )}
                    </td>
                    <td style={{ padding: '8px 4px' }}>
                      <Badge variant="purple" size="sm">{row.family}</Badge>
                    </td>
                    <td style={{ padding: '8px 4px', fontFamily: 'var(--font-mono, monospace)',
                      color: row.ic_mean > 0 ? 'var(--good, #34d399)' : row.ic_mean < 0 ? 'var(--bad, #f87171)' : undefined }}>
                      {row.ic_mean.toFixed(4)}
                    </td>
                    <td style={{ padding: '8px 4px', fontFamily: 'var(--font-mono, monospace)' }}>{row.ic_std.toFixed(4)}</td>
                    <td style={{ padding: '8px 4px', fontFamily: 'var(--font-mono, monospace)' }}>{row.icir.toFixed(3)}</td>
                    <td style={{ padding: '8px 4px', color: 'var(--muted)' }}>{row.n}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </Card>
      )}

      <h2 style={{ fontSize: 20, fontWeight: 600, marginTop: 40 }}>Catalog</h2>
      <Card style={{ padding: 20, marginTop: 12 }}>
        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(280px, 1fr))', gap: 12 }}>
          {catalog.map((factor) => (
            <div key={factor.name} style={{ border: '1px solid var(--border)', borderRadius: 8, padding: 12 }}>
              <div style={{ display: 'flex', justifyContent: 'space-between', gap: 8 }}>
                <span style={{ fontWeight: 600, fontSize: 14 }}>{factor.name}</span>
                <Badge variant="zinc" size="sm">{factor.family}</Badge>
              </div>
              <div style={{ color: 'var(--muted)', fontSize: 13, marginTop: 6 }}>{factor.description}</div>
              <div style={{ color: 'var(--subtle)', fontSize: 12, marginTop: 6 }}>
                {factor.direction > 0 ? 'higher is bullish' : 'lower is bullish'}
              </div>
            </div>
          ))}
        </div>
      </Card>
    </div>
  );
}

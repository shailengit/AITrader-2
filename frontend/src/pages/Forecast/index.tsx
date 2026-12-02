import { useEffect, useMemo, useState } from 'react';
import {
  CartesianGrid,
  ComposedChart,
  Legend,
  Line,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import { request } from '@/lib/api';
import { Badge, Button, Card, Input } from '@/components/ui';

interface ForecastResult {
  ticker: string;
  as_of: string;
  model: string;
  device: string;
  run_id: string | null;
  stored: boolean;
  cached: boolean;
  last_close: number;
  direction_prob: number;
  horizon: number;
  paths: number[][];
  point: number[];
  p05: number[];
  p50: number[];
  p95: number[];
  latency_ms: number;
  error?: string;
}

interface ModelInfo {
  name: string;
  available: boolean;
  description: string;
  reason?: string;
}

interface AccuracyStats {
  n: number;
  hit_rate: number;
  coverage: number;
  inside_band_rate: number;
  mae_pct: number;
}

interface OutcomeRow {
  ticker: string;
  as_of_date: string;
  model: string;
  horizon: number;
  seed: number | null;
  direction_hit: boolean | null;
  mae_pct: number | null;
  inside_band: boolean | null;
  band_coverage: number | null;
  realized_return: number | null;
}

interface AccuracyResponse {
  summary: Record<string, AccuracyStats>;
  recent: OutcomeRow[];
}

function todayIso() {
  return new Date().toISOString().slice(0, 10);
}

export default function Forecast() {
  const [ticker, setTicker] = useState('AAPL');
  const [asOf, setAsOf] = useState(todayIso());
  const [horizon, setHorizon] = useState(20);
  const [model, setModel] = useState('naive');
  const [models, setModels] = useState<ModelInfo[]>([]);
  const [accuracy, setAccuracy] = useState<AccuracyResponse | null>(null);
  const [result, setResult] = useState<ForecastResult | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');

  const loadAccuracy = () => {
    request<AccuracyResponse>('/forecast/accuracy', { query: { limit: 20 } })
      .then(setAccuracy)
      .catch(() => setAccuracy(null));
  };

  useEffect(() => {
    request<{ models: ModelInfo[] }>('/forecast/models')
      .then((res) => setModels(res.models))
      .catch(() => setModels([]));
    loadAccuracy();
  }, []);

  const kronosAvailable = models.some((m) => m.name.startsWith('kronos') && m.available);

  const chartData = useMemo(() => {
    if (!result) return [];
    const rows = [{ step: 0, p05: result.last_close, p50: result.last_close, p95: result.last_close }];
    for (let i = 0; i < result.horizon; i += 1) {
      rows.push({
        step: i + 1,
        p05: result.p05[i],
        p50: result.p50[i],
        p95: result.p95[i],
      });
    }
    return rows;
  }, [result]);

  const run = async () => {
    const symbol = ticker.trim().toUpperCase();
    if (!symbol) return;
    setLoading(true);
    setError('');
    try {
      const res = await request<ForecastResult>('/forecast/run', {
        method: 'POST',
        body: { ticker: symbol, as_of: asOf, horizon, model },
      });
      if (res.error) {
        setError(res.error);
        setResult(null);
      } else {
        setResult(res);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Forecast failed');
      setResult(null);
    } finally {
      setLoading(false);
    }
  };

  return (
    <div style={{ maxWidth: 1280, margin: '0 auto', padding: '32px 24px' }}>
      <h1 style={{ fontSize: 28, fontWeight: 700 }}>Forecast</h1>
      <p style={{ color: 'var(--muted)', fontSize: 14, marginTop: 4 }}>
        Sampled forward paths from a drift baseline or the Kronos foundation model. The band is the
        5th–95th percentile across paths; the line is the median.
      </p>

      <Card style={{ padding: 24, marginTop: 24, display: 'flex', gap: 16, alignItems: 'flex-end', flexWrap: 'wrap' }}>
        <Input label="Ticker" value={ticker} onChange={(e) => setTicker(e.target.value)} style={{ width: 140 }} />
        <Input label="As of" type="date" value={asOf} onChange={(e) => setAsOf(e.target.value)} style={{ width: 180 }} />
        <div>
          <div style={{ color: 'var(--muted)', fontSize: 12, textTransform: 'uppercase', letterSpacing: '0.05em', marginBottom: 8 }}>
            Horizon
          </div>
          <div style={{ display: 'flex', gap: 8 }}>
            {[10, 20, 40].map((h) => (
              <Button key={h} size="sm" variant={horizon === h ? 'primary' : 'secondary'} onClick={() => setHorizon(h)}>
                {h}d
              </Button>
            ))}
          </div>
        </div>
        <div>
          <div style={{ color: 'var(--muted)', fontSize: 12, textTransform: 'uppercase', letterSpacing: '0.05em', marginBottom: 8 }}>
            Model
          </div>
          <div style={{ display: 'flex', gap: 8 }}>
            {['naive', 'kronos'].map((name) => (
              <Button
                key={name}
                size="sm"
                variant={model === name ? 'primary' : 'secondary'}
                onClick={() => setModel(name)}
                disabled={name === 'kronos' && !kronosAvailable}
                title={name === 'kronos' && !kronosAvailable ? 'Set ENABLE_KRONOS=1 and install weights' : undefined}
              >
                {name === 'kronos' ? 'Kronos' : 'Drift'}
              </Button>
            ))}
          </div>
        </div>
        <Button onClick={run} disabled={loading || !ticker.trim()}>
          {loading ? 'Forecasting…' : 'Run forecast'}
        </Button>
      </Card>

      {error && (
        <Card style={{ padding: 16, marginTop: 16 }}>
          <span style={{ color: 'var(--bad, #ef4444)', fontSize: 14 }}>{error}</span>
        </Card>
      )}

      {result && (
        <>
          <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', marginTop: 20, alignItems: 'center' }}>
            <Badge variant="blue" size="sm">{result.model}</Badge>
            <Badge variant="zinc" size="sm">{result.device || 'n/a'} · {result.horizon}d</Badge>
            <Badge variant={result.direction_prob >= 0.5 ? 'emerald' : 'red'} size="sm">
              P(up) {(result.direction_prob * 100).toFixed(1)}%
            </Badge>
            <Badge variant={result.cached ? 'zinc' : 'emerald'} size="sm">
              {result.cached ? 'cached' : `${result.latency_ms} ms`}
            </Badge>
            <Badge variant={result.stored ? 'emerald' : 'amber'} size="sm">
              {result.stored ? 'saved' : 'not saved'}
            </Badge>
            <span style={{ color: 'var(--muted)', fontSize: 13 }}>
              last close {result.last_close.toFixed(2)} · {result.paths.length} paths
            </span>
          </div>

          <Card style={{ padding: 20, marginTop: 16, height: 420 }}>
            <ResponsiveContainer width="100%" height="100%">
              <ComposedChart data={chartData} margin={{ top: 8, right: 16, bottom: 8, left: 8 }}>
                <CartesianGrid stroke="var(--border)" strokeDasharray="3 3" />
                <XAxis dataKey="step" stroke="var(--muted)" tick={{ fontSize: 12 }} />
                <YAxis
                  domain={['auto', 'auto']}
                  stroke="var(--muted)"
                  tick={{ fontSize: 12 }}
                  tickFormatter={(value: number) => value.toFixed(0)}
                />
                <Tooltip
                  contentStyle={{ background: 'var(--surface-overlay)', border: '1px solid var(--border)' }}
                  formatter={(value, name) => [Number(value ?? 0).toFixed(2), String(name ?? '')]}
                />
                <Legend />
                <Line type="monotone" dataKey="p95" name="p95" stroke="var(--accent)" strokeOpacity={0.45} strokeDasharray="4 4" dot={false} />
                <Line type="monotone" dataKey="p05" name="p05" stroke="var(--accent)" strokeOpacity={0.45} strokeDasharray="4 4" dot={false} />
                <Line type="monotone" dataKey="p50" name="median" stroke="var(--accent)" strokeWidth={2} dot={false} />
              </ComposedChart>
            </ResponsiveContainer>
          </Card>

          <Card style={{ padding: 20, marginTop: 16 }}>
            <div style={{ fontSize: 13, color: 'var(--muted)' }}>
              A forecast is a sampled distribution, not a prediction. Nothing in the strategy engine
              consumes it unless you explicitly enable the provider.
            </div>
          </Card>
        </>
      )}

      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginTop: 40 }}>
        <h2 style={{ fontSize: 20, fontWeight: 600 }}>Accuracy</h2>
        <Button size="sm" variant="secondary" onClick={loadAccuracy}>Refresh</Button>
      </div>
      <Card style={{ padding: 20, marginTop: 12 }}>
        {!accuracy || Object.keys(accuracy.summary).length === 0 ? (
          <div style={{ color: 'var(--muted)', fontSize: 14 }}>
            No evaluated forecasts yet. Run{' '}
            <code style={{ background: 'var(--surface-overlay)', padding: '2px 6px', borderRadius: 4 }}>
              scripts/forecast_validate.py
            </code>{' '}
            to score models against realized prices; results appear here.
          </div>
        ) : (
          <>
            <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 14 }}>
              <thead>
                <tr style={{ color: 'var(--muted)', textAlign: 'left' }}>
                  <th style={{ padding: '6px 4px' }}>Model</th>
                  <th style={{ padding: '6px 4px' }}>n</th>
                  <th style={{ padding: '6px 4px' }}>Direction hit</th>
                  <th style={{ padding: '6px 4px' }}>Band coverage</th>
                  <th style={{ padding: '6px 4px' }}>Final in band</th>
                  <th style={{ padding: '6px 4px' }}>Median error</th>
                </tr>
              </thead>
              <tbody>
                {Object.entries(accuracy.summary)
                  .sort(([a], [b]) => a.localeCompare(b))
                  .map(([modelName, stats]) => (
                    <tr key={modelName} style={{ borderTop: '1px solid var(--border)' }}>
                      <td style={{ padding: '6px 4px', fontWeight: 600 }}>{modelName}</td>
                      <td style={{ padding: '6px 4px' }}>{stats.n}</td>
                      <td style={{ padding: '6px 4px', fontFamily: 'var(--font-mono, monospace)' }}>
                        {(stats.hit_rate * 100).toFixed(1)}%
                      </td>
                      <td style={{ padding: '6px 4px', fontFamily: 'var(--font-mono, monospace)' }}>
                        {(stats.coverage * 100).toFixed(1)}%
                      </td>
                      <td style={{ padding: '6px 4px', fontFamily: 'var(--font-mono, monospace)' }}>
                        {(stats.inside_band_rate * 100).toFixed(1)}%
                      </td>
                      <td style={{ padding: '6px 4px', fontFamily: 'var(--font-mono, monospace)' }}>
                        {(stats.mae_pct * 100).toFixed(2)}%
                      </td>
                    </tr>
                  ))}
              </tbody>
            </table>
            <div style={{ color: 'var(--subtle)', fontSize: 12, marginTop: 10 }}>
              A 90% band should cover about 90% of realized paths; a direction hit rate near 50%
              means no edge. Treat small n as noise.
            </div>
          </>
        )}
      </Card>
    </div>
  );
}

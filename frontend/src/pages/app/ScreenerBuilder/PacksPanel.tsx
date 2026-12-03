import { useEffect, useState } from 'react';
import { Loader2, Play, PackageSearch } from 'lucide-react';
import { request } from '@/lib/api';

/**
 * Preset screener packs (VCP, Stockbee burst, PEAD, CANSLIM).
 *
 * Packs are independent of the filter builder above: they evaluate a capped
 * universe with their own rules and return ranked hits. Results are persisted
 * server-side (`screener_pack_run`), so a run survives a page reload.
 */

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
  run_id?: string;
  stored?: boolean;
}

const card: React.CSSProperties = {
  padding: 20,
  borderRadius: 12,
  border: '1px solid var(--border)',
  backgroundColor: 'var(--surface)',
  marginBottom: 24,
};

const label: React.CSSProperties = {
  display: 'block',
  fontSize: 11,
  fontWeight: 600,
  color: 'var(--muted)',
  textTransform: 'uppercase',
  letterSpacing: '0.05em',
  marginBottom: 4,
};

function fmtMetric(value: number): string {
  if (value == null || !isFinite(value)) return '—';
  if (Math.abs(value) >= 100) return value.toFixed(0);
  if (Math.abs(value) >= 1) return value.toFixed(2);
  return value.toFixed(3);
}

export default function PacksPanel() {
  const [packs, setPacks] = useState<PackInfo[]>([]);
  const [slug, setSlug] = useState('');
  const [asOf, setAsOf] = useState('');
  const [universeLimit, setUniverseLimit] = useState(100);
  const [run, setRun] = useState<PackRun | null>(null);
  const [running, setRunning] = useState(false);
  const [error, setError] = useState('');

  useEffect(() => {
    request<{ packs: PackInfo[] }>('/screener/packs')
      .then((res) => {
        setPacks(res.packs ?? []);
        if (res.packs?.length) setSlug((current) => current || res.packs[0].slug);
      })
      .catch((err) => setError(err instanceof Error ? err.message : 'Packs unavailable'));
  }, []);

  const selected = packs.find((p) => p.slug === slug);

  async function runPack() {
    if (!slug) return;
    setRunning(true);
    setError('');
    try {
      const body: Record<string, unknown> = { universe_limit: universeLimit };
      if (asOf) body.as_of = asOf;
      const result = await request<PackRun>(`/screener/packs/${slug}/run`, {
        method: 'POST',
        body,
        timeoutMs: 180_000,
      });
      setRun(result);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Pack run failed');
      setRun(null);
    } finally {
      setRunning(false);
    }
  }

  return (
    <div style={card}>
      <div style={{ display: 'flex', alignItems: 'flex-start', justifyContent: 'space-between', gap: 16, marginBottom: 14 }}>
        <div>
          <div style={{ display: 'flex', alignItems: 'center', gap: 8, fontSize: 14, fontWeight: 700 }}>
            <PackageSearch size={16} />
            Preset Screener Packs
          </div>
          <div style={{ fontSize: 11.5, color: 'var(--subtle)', marginTop: 3 }}>
            Independent of the filters above — each pack applies its own rules to a capped universe.
          </div>
        </div>
      </div>

      <div style={{ display: 'flex', flexWrap: 'wrap', gap: 8, marginBottom: 14 }}>
        {packs.map((pack) => {
          const active = pack.slug === slug;
          return (
            <button
              key={pack.slug}
              onClick={() => setSlug(pack.slug)}
              title={pack.description}
              style={{
                padding: '6px 12px',
                borderRadius: 999,
                border: `1px solid ${active ? 'var(--accent)' : 'var(--border)'}`,
                backgroundColor: active ? 'var(--accent-glow)' : 'transparent',
                color: active ? 'var(--accent)' : 'var(--muted)',
                fontSize: 12,
                fontWeight: 600,
                cursor: 'pointer',
              }}
            >
              {pack.title}
            </button>
          );
        })}
      </div>

      {selected && (
        <div style={{ fontSize: 12, color: 'var(--muted)', marginBottom: 14 }}>{selected.description}</div>
      )}

      <div style={{ display: 'flex', alignItems: 'flex-end', gap: 12, flexWrap: 'wrap', marginBottom: 14 }}>
        <div>
          <label style={label}>As-Of Date</label>
          <input
            type="date"
            value={asOf}
            max={new Date().toISOString().split('T')[0]}
            onChange={(e) => setAsOf(e.target.value)}
            style={{
              padding: '8px 10px', borderRadius: 6, border: '1px solid var(--border)',
              backgroundColor: 'var(--input-bg, var(--surface-raised))', color: 'var(--foreground)', fontSize: 13,
            }}
          />
        </div>
        <div>
          <label style={label}>Universe</label>
          <select
            value={universeLimit}
            onChange={(e) => setUniverseLimit(Number(e.target.value))}
            style={{
              padding: '8px 10px', borderRadius: 6, border: '1px solid var(--border)',
              backgroundColor: 'var(--input-bg, var(--surface-raised))', color: 'var(--foreground)', fontSize: 13,
            }}
          >
            {[50, 100, 200, 400].map((n) => (
              <option key={n} value={n}>Top {n}</option>
            ))}
          </select>
        </div>
        <button
          onClick={runPack}
          disabled={running || !slug}
          style={{
            display: 'flex', alignItems: 'center', gap: 6,
            padding: '8px 18px', borderRadius: 8, border: '1px solid var(--accent)',
            backgroundColor: running ? 'var(--accent-glow)' : 'var(--accent)',
            color: running ? 'var(--accent)' : 'var(--accent-contrast, #0b0d12)',
            fontSize: 13, fontWeight: 700,
            cursor: running ? 'default' : 'pointer',
          }}
        >
          {running ? <Loader2 size={15} className="animate-spin" /> : <Play size={15} />}
          {running ? 'Running…' : 'Run pack'}
        </button>
        <div style={{ fontSize: 11, color: 'var(--subtle)', paddingBottom: 9 }}>
          A larger universe takes longer; the run is stored server-side.
        </div>
      </div>

      {error && (
        <div style={{ fontSize: 12.5, color: 'var(--bad)', marginBottom: 10 }}>{error}</div>
      )}

      {run && (
        <>
          <div style={{ display: 'flex', alignItems: 'baseline', gap: 10, marginBottom: 10 }}>
            <div style={{ fontSize: 13, fontWeight: 700 }}>
              {run.n_hits} hit{run.n_hits === 1 ? '' : 's'}
            </div>
            <div style={{ fontSize: 11.5, color: 'var(--subtle)' }}>
              {run.universe_size} names scanned · as of {run.as_of}
              {run.stored ? ` · stored ${run.run_id?.slice(0, 8)}` : ' · not stored'}
            </div>
          </div>
          {run.results.length === 0 ? (
            <div style={{ padding: '24px 8px', textAlign: 'center', fontSize: 12.5, color: 'var(--subtle)' }}>
              No names passed this pack's rules on that date.
            </div>
          ) : (
            <div style={{ overflowX: 'auto' }}>
              <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 12.5 }}>
                <thead>
                  <tr>
                    {['Ticker', 'Score', 'Why it hit', 'Metrics'].map((h) => (
                      <th key={h} style={{
                        textAlign: 'left', fontSize: 10, textTransform: 'uppercase',
                        letterSpacing: '0.08em', color: 'var(--subtle)',
                        padding: '8px 10px', borderBottom: '1px solid var(--border)',
                      }}>{h}</th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {run.results.slice(0, 50).map((hit) => (
                    <tr key={hit.ticker}>
                      <td style={{ padding: '10px', borderBottom: '1px solid var(--border)', fontWeight: 700 }}>
                        {hit.ticker}
                      </td>
                      <td style={{ padding: '10px', borderBottom: '1px solid var(--border)' }}>
                        {fmtMetric(hit.score)}
                      </td>
                      <td style={{ padding: '10px', borderBottom: '1px solid var(--border)', color: 'var(--muted)' }}>
                        {hit.reasons.join(' · ') || '—'}
                      </td>
                      <td style={{ padding: '10px', borderBottom: '1px solid var(--border)', color: 'var(--muted)' }}>
                        <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6 }}>
                          {Object.entries(hit.metrics ?? {}).slice(0, 4).map(([key, value]) => (
                            <span key={key} style={{
                              fontSize: 10.5, padding: '2px 7px', borderRadius: 999,
                              background: 'var(--surface-raised)', border: '1px solid var(--border)',
                            }}>
                              {key}: {fmtMetric(value)}
                            </span>
                          ))}
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
              {run.results.length > 50 && (
                <div style={{ fontSize: 11, color: 'var(--subtle)', padding: '8px 10px' }}>
                  Showing the top 50 of {run.results.length}.
                </div>
              )}
            </div>
          )}
        </>
      )}
    </div>
  );
}

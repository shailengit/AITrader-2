import { useState } from 'react';
import { request } from '@/lib/api';
import { Badge, Button, Card, Input } from '@/components/ui';

interface SetupHit {
  ticker: string;
  setup: string;
  score: number;
  trigger_price: number;
  metadata: Record<string, number>;
}

interface ScanResponse {
  scan_id: string | null;
  stored: boolean;
  as_of: string;
  universe_size: number;
  n_candidates: number;
  setups: SetupHit[];
}

interface OrbState {
  or_high: number;
  or_low: number;
  triggered: boolean;
  trigger_price: number | null;
  trigger_time: string | null;
}

interface ExitPlan {
  stop_mode: string;
  stop_price: number;
  targets: number[];
  risk_per_share: number;
  flat_by: string;
}

interface PlanResponse {
  ticker: string;
  session_date: string;
  triggered: boolean;
  reason: string | null;
  flat_by: string;
  state: OrbState | null;
  plan: ExitPlan | null;
  atr?: number;
}

interface RiskDecision {
  approved: boolean;
  reasons: string[];
  checks: Record<string, boolean>;
}

function todayIso() {
  return new Date().toISOString().slice(0, 10);
}

export default function Intraday() {
  const [asOf, setAsOf] = useState(todayIso());
  const [tickers, setTickers] = useState('');
  const [scan, setScan] = useState<ScanResponse | null>(null);
  const [plans, setPlans] = useState<Record<string, PlanResponse>>({});
  const [loading, setLoading] = useState(false);
  const [planning, setPlanning] = useState('');
  const [error, setError] = useState('');

  const [qty, setQty] = useState(100);
  const [equity, setEquity] = useState(100000);
  const [cash, setCash] = useState(50000);
  const [decision, setDecision] = useState<RiskDecision | null>(null);

  const runScan = async () => {
    setLoading(true);
    setError('');
    setPlans({});
    setDecision(null);
    try {
      const list = tickers
        .split(',')
        .map((t) => t.trim().toUpperCase())
        .filter(Boolean);
      const result = await request<ScanResponse>('/intraday/scan', {
        method: 'POST',
        body: { as_of: asOf, tickers: list.length ? list : undefined },
      });
      setScan(result);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Scan failed');
      setScan(null);
    } finally {
      setLoading(false);
    }
  };

  const loadPlan = async (ticker: string) => {
    setPlanning(ticker);
    setError('');
    try {
      const result = await request<PlanResponse>('/intraday/plan', {
        method: 'POST',
        body: { ticker, session_date: asOf, interval: '5m' },
      });
      setPlans((prev) => ({ ...prev, [ticker]: result }));
      setDecision(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Plan failed');
    } finally {
      setPlanning('');
    }
  };

  const checkRisk = async (plan: PlanResponse) => {
    if (!plan.plan || plan.state?.trigger_price == null) return;
    try {
      const result = await request<RiskDecision>('/intraday/risk/check', {
        method: 'POST',
        body: {
          ticket: {
            ticker: plan.ticker,
            qty,
            entry: plan.state.trigger_price,
            stop: plan.plan.stop_price,
            target: plan.plan.targets[0],
          },
          state: { equity, cash },
          now: plan.state.trigger_time ?? '10:15',
        },
      });
      setDecision(result);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Risk check failed');
    }
  };

  return (
    <div style={{ maxWidth: 1280, margin: '0 auto', padding: '32px 24px' }}>
      <h1 style={{ fontSize: 28, fontWeight: 700 }}>Intraday Desk</h1>
      <p style={{ color: 'var(--muted)', fontSize: 14, marginTop: 4 }}>
        Daily setups, opening-range triggers on completed 5-minute bars, an exit plan with R targets,
        a fail-closed risk gate, and a bootstrap replay of the stop/target pair.
      </p>

      <Card style={{ padding: 24, marginTop: 24, display: 'flex', gap: 16, alignItems: 'flex-end', flexWrap: 'wrap' }}>
        <Input
          label="Session date"
          type="date"
          value={asOf}
          onChange={(e) => setAsOf(e.target.value)}
          style={{ width: 180 }}
        />
        <Input
          label="Tickers (optional, comma separated)"
          placeholder="default: top 200 by market cap"
          value={tickers}
          onChange={(e) => setTickers(e.target.value)}
          style={{ flex: 1, minWidth: 260 }}
        />
        <Button onClick={runScan} disabled={loading}>
          {loading ? 'Scanning…' : 'Scan setups'}
        </Button>
      </Card>

      {error && (
        <Card style={{ padding: 16, marginTop: 16 }}>
          <span style={{ color: 'var(--bad, #ef4444)', fontSize: 14 }}>{error}</span>
        </Card>
      )}

      {scan && (
        <Card style={{ padding: 20, marginTop: 24 }}>
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 12 }}>
            <div style={{ fontWeight: 600 }}>
              {scan.n_candidates} candidates from {scan.universe_size} tickers
            </div>
            <div style={{ display: 'flex', gap: 8 }}>
              <Badge variant="blue" size="sm">as of {scan.as_of}</Badge>
              <Badge variant={scan.stored ? 'emerald' : 'amber'} size="sm">
                {scan.stored ? 'saved' : 'not saved'}
              </Badge>
            </div>
          </div>

          {scan.setups.length === 0 ? (
            <div style={{ color: 'var(--muted)', marginTop: 16 }}>
              No setups fired on this session.
            </div>
          ) : (
            <table style={{ width: '100%', borderCollapse: 'collapse', marginTop: 16, fontSize: 14 }}>
              <thead>
                <tr style={{ color: 'var(--muted)', textAlign: 'left' }}>
                  <th style={{ padding: '8px 4px' }}>Ticker</th>
                  <th style={{ padding: '8px 4px' }}>Setup</th>
                  <th style={{ padding: '8px 4px' }}>Score</th>
                  <th style={{ padding: '8px 4px' }}>Trigger</th>
                  <th style={{ padding: '8px 4px' }} />
                </tr>
              </thead>
              <tbody>
                {scan.setups.map((hit) => (
                  <tr key={`${hit.ticker}-${hit.setup}`} style={{ borderTop: '1px solid var(--border)' }}>
                    <td style={{ padding: '8px 4px', fontWeight: 600 }}>{hit.ticker}</td>
                    <td style={{ padding: '8px 4px' }}>
                      <Badge variant="purple" size="sm">{hit.setup}</Badge>
                    </td>
                    <td style={{ padding: '8px 4px', fontFamily: 'var(--font-mono, monospace)' }}>
                      {(hit.score * 100).toFixed(2)}%
                    </td>
                    <td style={{ padding: '8px 4px' }}>${hit.trigger_price.toFixed(2)}</td>
                    <td style={{ padding: '8px 4px', textAlign: 'right' }}>
                      <Button size="sm" variant="secondary" onClick={() => loadPlan(hit.ticker)}
                        disabled={planning === hit.ticker}>
                        {planning === hit.ticker ? 'Planning…' : 'Plan ORB'}
                      </Button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </Card>
      )}

      {Object.values(plans).map((plan) => (
        <Card key={plan.ticker} style={{ padding: 20, marginTop: 16 }}>
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 12 }}>
            <div style={{ fontWeight: 600 }}>{plan.ticker} · {plan.session_date}</div>
            <div style={{ display: 'flex', gap: 8 }}>
              {plan.state && (
                <Badge variant="zinc" size="sm">
                  OR {plan.state.or_low.toFixed(2)}–{plan.state.or_high.toFixed(2)}
                </Badge>
              )}
              <Badge variant={plan.triggered ? 'emerald' : 'amber'} size="sm">
                {plan.triggered ? `triggered ${plan.state?.trigger_time}` : (plan.reason ?? 'no trigger')}
              </Badge>
            </div>
          </div>

          {plan.plan && plan.state?.trigger_price != null ? (
            <div style={{ marginTop: 16, display: 'grid', gap: 12 }}>
              <div style={{ display: 'flex', gap: 24, flexWrap: 'wrap', fontSize: 14 }}>
                <span>Entry <strong>${plan.state.trigger_price.toFixed(2)}</strong></span>
                <span>Stop <strong>${plan.plan.stop_price.toFixed(2)}</strong> ({plan.plan.stop_mode})</span>
                <span>Targets <strong>{plan.plan.targets.map((t) => `$${t.toFixed(2)}`).join(' / ')}</strong></span>
                <span>Risk/share <strong>${plan.plan.risk_per_share.toFixed(2)}</strong></span>
                <span>Flat by <strong>{plan.plan.flat_by}</strong></span>
              </div>

              <div style={{ display: 'flex', gap: 16, alignItems: 'flex-end', flexWrap: 'wrap' }}>
                <Input label="Shares" type="number" value={qty}
                  onChange={(e) => setQty(Number(e.target.value))} style={{ width: 110 }} />
                <Input label="Equity" type="number" value={equity}
                  onChange={(e) => setEquity(Number(e.target.value))} style={{ width: 150 }} />
                <Input label="Cash" type="number" value={cash}
                  onChange={(e) => setCash(Number(e.target.value))} style={{ width: 150 }} />
                <Button variant="secondary" onClick={() => checkRisk(plan)}>Check risk</Button>
              </div>

              {decision && (
                <div style={{ borderTop: '1px solid var(--border)', paddingTop: 12 }}>
                  <Badge variant={decision.approved ? 'emerald' : 'red'} size="sm">
                    {decision.approved ? 'approved' : `blocked: ${decision.reasons.join(', ')}`}
                  </Badge>
                  <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', marginTop: 8 }}>
                    {Object.entries(decision.checks).map(([name, ok]) => (
                      <Badge key={name} variant={ok ? 'zinc' : 'red'} size="sm">{name}</Badge>
                    ))}
                  </div>
                </div>
              )}
            </div>
          ) : (
            <div style={{ color: 'var(--muted)', marginTop: 12, fontSize: 14 }}>
              No completed bar closed outside the opening range inside the entry window.
            </div>
          )}
        </Card>
      ))}
    </div>
  );
}

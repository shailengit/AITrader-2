import { useEffect, useState } from 'react';
import { request } from '@/lib/api';
import { Badge, Button, Card, Input } from '@/components/ui';

interface Report {
  agent: string;
  content: string;
  evidence_ids: string[];
}

interface Dashboard {
  ticker: string;
  as_of: string;
  sentiment_score: number;
  trend_prediction: string;
  operation_advice: string;
  decision_type: string;
  confidence: string;
  guardrail_reason: string;
  core_conclusion: string;
  data_perspective: string;
  intelligence: string;
  battle_plan: {
    ideal_buy: number | null;
    secondary_buy: number | null;
    stop_loss: number | null;
    take_profit: number | null;
  };
  evidence_ids: string[];
  stale: boolean;
}

interface DeskResult {
  ticker: string;
  as_of: string;
  reports: Report[];
  memo: string;
  dashboard: Dashboard;
  grounded: boolean;
  budget: Record<string, number>;
  run_id: string | null;
  stored: boolean;
  error?: string;
}

interface DecisionRow {
  id: string;
  ticker: string;
  as_of_date: string;
  sentiment_score: number;
  trend_prediction: string;
  operation_advice: string;
  decision_type: string;
  confidence: string;
  guardrail_reason: string;
  hit: boolean | null;
  alpha: number | null;
}

interface LessonRow {
  id: string;
  ticker: string;
  lesson_text: string;
  as_of_date: string;
  tags: string[];
}

const DECISION_VARIANT: Record<string, 'emerald' | 'amber' | 'red' | 'zinc'> = {
  BUY: 'emerald',
  HOLD: 'amber',
  WATCH: 'zinc',
  SELL: 'red',
};

function todayIso() {
  return new Date().toISOString().slice(0, 10);
}

export default function Desk() {
  const [ticker, setTicker] = useState('AAPL');
  const [asOf, setAsOf] = useState(todayIso());
  const [rounds, setRounds] = useState(0);
  const [result, setResult] = useState<DeskResult | null>(null);
  const [decisions, setDecisions] = useState<DecisionRow[]>([]);
  const [lessons, setLessons] = useState<LessonRow[]>([]);
  const [running, setRunning] = useState(false);
  const [settling, setSettling] = useState('');
  const [error, setError] = useState('');

  const loadLists = () => {
    request<{ decisions: DecisionRow[] }>('/decisions', { query: { limit: 25 } })
      .then((res) => setDecisions(res.decisions))
      .catch(() => setDecisions([]));
    request<{ lessons: LessonRow[] }>('/memory/lessons', { query: { limit: 25 } })
      .then((res) => setLessons(res.lessons))
      .catch(() => setLessons([]));
  };

  useEffect(loadLists, []);

  const run = async () => {
    const symbol = ticker.trim().toUpperCase();
    if (!symbol) return;
    setRunning(true);
    setError('');
    try {
      const res = await request<DeskResult>('/desk/run', {
        method: 'POST',
        body: { ticker: symbol, as_of: asOf, rounds },
      });
      setResult(res);
      loadLists();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Desk run failed');
      setResult(null);
    } finally {
      setRunning(false);
    }
  };

  const settle = async (id: string) => {
    setSettling(id);
    setError('');
    try {
      await request(`/decisions/${id}/settle`, { method: 'POST' });
      loadLists();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Settlement failed');
    } finally {
      setSettling('');
    }
  };

  return (
    <div style={{ maxWidth: 1280, margin: '0 auto', padding: '32px 24px' }}>
      <h1 style={{ fontSize: 28, fontWeight: 700 }}>Analyst Desk</h1>
      <p style={{ color: 'var(--muted)', fontSize: 14, marginTop: 4 }}>
        Specialists, an optional bull/bear debate, a memo, and a guarded decision. Every cited figure
        must appear in the evidence bundle.
      </p>

      <Card style={{ padding: 24, marginTop: 24, display: 'flex', gap: 16, alignItems: 'flex-end', flexWrap: 'wrap' }}>
        <Input label="Ticker" value={ticker} onChange={(e) => setTicker(e.target.value)}
          style={{ width: 140 }} />
        <Input label="As of" type="date" value={asOf} onChange={(e) => setAsOf(e.target.value)}
          style={{ width: 180 }} />
        <div>
          <div style={{ color: 'var(--muted)', fontSize: 12, textTransform: 'uppercase', letterSpacing: '0.05em', marginBottom: 8 }}>
            Debate rounds
          </div>
          <div style={{ display: 'flex', gap: 8 }}>
            {[0, 1, 2].map((n) => (
              <Button key={n} size="sm" variant={rounds === n ? 'primary' : 'secondary'}
                onClick={() => setRounds(n)}>
                {n}
              </Button>
            ))}
          </div>
        </div>
        <Button onClick={run} disabled={running || !ticker.trim()}>
          {running ? 'Running desk…' : 'Run desk'}
        </Button>
      </Card>

      {error && (
        <Card style={{ padding: 16, marginTop: 16 }}>
          <span style={{ color: 'var(--bad, #ef4444)', fontSize: 14 }}>{error}</span>
        </Card>
      )}

      {result && !result.error && (
        <div style={{ display: 'grid', gap: 16, marginTop: 24 }}>
          <Card style={{ padding: 20 }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', flexWrap: 'wrap', gap: 12 }}>
              <div style={{ fontWeight: 600 }}>{result.ticker} decision · {result.as_of}</div>
              <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
                <Badge variant={DECISION_VARIANT[result.dashboard.decision_type] ?? 'zinc'} size="sm">
                  {result.dashboard.decision_type} · {result.dashboard.sentiment_score}
                </Badge>
                <Badge variant="zinc" size="sm">{result.dashboard.confidence}</Badge>
                <Badge variant={result.grounded ? 'emerald' : 'red'} size="sm">
                  {result.grounded ? 'grounded' : 'ungrounded'}
                </Badge>
                <Badge variant={result.stored ? 'blue' : 'amber'} size="sm">
                  {result.stored ? 'saved' : 'not saved'}
                </Badge>
              </div>
            </div>
            <p style={{ marginTop: 12, fontSize: 14 }}>{result.dashboard.core_conclusion}</p>
            <div style={{ display: 'flex', gap: 20, flexWrap: 'wrap', marginTop: 8, fontSize: 13, color: 'var(--muted)' }}>
              <span>Entry {result.dashboard.battle_plan.ideal_buy ?? '—'}</span>
              <span>Stop {result.dashboard.battle_plan.stop_loss ?? '—'}</span>
              <span>Target {result.dashboard.battle_plan.take_profit ?? '—'}</span>
              <span>Evidence {result.dashboard.evidence_ids.join(', ') || '—'}</span>
            </div>
            {result.dashboard.guardrail_reason && (
              <div style={{ marginTop: 8, fontSize: 13, color: 'var(--muted)' }}>
                Guardrail: {result.dashboard.guardrail_reason}
              </div>
            )}
          </Card>

          <Card style={{ padding: 20 }}>
            <div style={{ fontWeight: 600, marginBottom: 8 }}>Memo</div>
            <div style={{ whiteSpace: 'pre-wrap', fontSize: 14, lineHeight: 1.6 }}>{result.memo}</div>
          </Card>

          <Card style={{ padding: 20 }}>
            <div style={{ fontWeight: 600, marginBottom: 12 }}>Desk reports</div>
            <div style={{ display: 'grid', gap: 10 }}>
              {result.reports.map((report, index) => (
                <div key={`${report.agent}-${index}`} style={{ borderTop: index ? '1px solid var(--border)' : 'none', paddingTop: index ? 10 : 0 }}>
                  <Badge variant="purple" size="sm">{report.agent}</Badge>
                  <div style={{ fontSize: 14, marginTop: 6 }}>{report.content}</div>
                </div>
              ))}
            </div>
            <div style={{ color: 'var(--subtle)', fontSize: 12, marginTop: 12 }}>
              {result.budget?.steps ?? 0} LLM steps · {result.budget?.tokens ?? 0} tokens · {result.budget?.elapsed ?? 0}s
            </div>
          </Card>
        </div>
      )}

      <h2 style={{ fontSize: 20, fontWeight: 600, marginTop: 40 }}>Recent decisions</h2>
      <Card style={{ padding: 20, marginTop: 12 }}>
        {decisions.length === 0 ? (
          <div style={{ color: 'var(--muted)', fontSize: 14 }}>No decisions recorded yet.</div>
        ) : (
          <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 14 }}>
            <thead>
              <tr style={{ color: 'var(--muted)', textAlign: 'left' }}>
                <th style={{ padding: '6px 4px' }}>Ticker</th>
                <th style={{ padding: '6px 4px' }}>As of</th>
                <th style={{ padding: '6px 4px' }}>Call</th>
                <th style={{ padding: '6px 4px' }}>Score</th>
                <th style={{ padding: '6px 4px' }}>Conf.</th>
                <th style={{ padding: '6px 4px' }}>Outcome</th>
                <th style={{ padding: '6px 4px' }} />
              </tr>
            </thead>
            <tbody>
              {decisions.map((row) => (
                <tr key={row.id} style={{ borderTop: '1px solid var(--border)' }}>
                  <td style={{ padding: '6px 4px', fontWeight: 600 }}>{row.ticker}</td>
                  <td style={{ padding: '6px 4px' }}>{row.as_of_date}</td>
                  <td style={{ padding: '6px 4px' }}>
                    <Badge variant={DECISION_VARIANT[row.decision_type] ?? 'zinc'} size="sm">
                      {row.decision_type}
                    </Badge>
                  </td>
                  <td style={{ padding: '6px 4px', fontFamily: 'var(--font-mono, monospace)' }}>{row.sentiment_score}</td>
                  <td style={{ padding: '6px 4px' }}>{row.confidence}</td>
                  <td style={{ padding: '6px 4px' }}>
                    {row.hit == null ? (
                      <span style={{ color: 'var(--muted)' }}>open</span>
                    ) : (
                      <Badge variant={row.hit ? 'emerald' : 'red'} size="sm">
                        {row.hit ? 'hit' : 'miss'} {row.alpha != null ? `· α ${(row.alpha * 100).toFixed(1)}%` : ''}
                      </Badge>
                    )}
                  </td>
                  <td style={{ padding: '6px 4px', textAlign: 'right' }}>
                    {row.hit == null && (
                      <Button size="sm" variant="secondary" onClick={() => settle(row.id)}
                        disabled={settling === row.id}>
                        {settling === row.id ? 'Settling…' : 'Settle'}
                      </Button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Card>

      <h2 style={{ fontSize: 20, fontWeight: 600, marginTop: 40 }}>Lessons</h2>
      <Card style={{ padding: 20, marginTop: 12 }}>
        {lessons.length === 0 ? (
          <div style={{ color: 'var(--muted)', fontSize: 14 }}>
            No lessons yet. They appear after decisions are settled.
          </div>
        ) : (
          <div style={{ display: 'grid', gap: 10 }}>
            {lessons.map((lesson) => (
              <div key={lesson.id} style={{ fontSize: 14 }}>
                <Badge variant="zinc" size="sm">{lesson.ticker} · {lesson.as_of_date}</Badge>
                <div style={{ marginTop: 4 }}>{lesson.lesson_text}</div>
              </div>
            ))}
          </div>
        )}
      </Card>
    </div>
  );
}

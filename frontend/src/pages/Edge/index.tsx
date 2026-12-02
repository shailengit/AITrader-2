import { useEffect, useState } from 'react';
import { request } from '@/lib/api';
import { Badge, Button, Card, Input, Textarea, Toggle } from '@/components/ui';

interface Criterion {
  key: string;
  label: string;
  weight: number;
}

interface CheckResult {
  label: string;
  weight: number;
  passed: boolean;
}

interface ReviewResult {
  verdict: string;
  score: number;
  failed: string[];
  checks: Record<string, CheckResult>;
}

interface Candidate {
  hypothesis_id: string;
  ticker?: string;
  source?: string;
  draft: { hypothesis?: string };
  review: ReviewResult;
}

const VERDICT_VARIANT: Record<string, 'emerald' | 'amber' | 'red'> = {
  PASS: 'emerald',
  REVISE: 'amber',
  REJECT: 'red',
};

export default function Edge() {
  const [criteria, setCriteria] = useState<Criterion[]>([]);
  const [candidates, setCandidates] = useState<Candidate[]>([]);
  const [result, setResult] = useState<ReviewResult | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  const [hypothesis, setHypothesis] = useState('');
  const [lookaheadSafe, setLookaheadSafe] = useState(false);
  const [dataReady, setDataReady] = useState(true);
  const [entryRule, setEntryRule] = useState('');
  const [exitRule, setExitRule] = useState('');
  const [stopLoss, setStopLoss] = useState('');
  const [sizing, setSizing] = useState('');
  const [costBps, setCostBps] = useState('');
  const [capacityNote, setCapacityNote] = useState('');
  const [oosPlan, setOosPlan] = useState('');

  const loadPipeline = () => {
    request<{ candidates: Candidate[] }>('/edge/pipeline', { query: { limit: 20 } })
      .then((res) => setCandidates(res.candidates))
      .catch(() => setCandidates([]));
  };

  useEffect(() => {
    request<{ criteria: Criterion[] }>('/edge/criteria')
      .then((res) => setCriteria(res.criteria))
      .catch(() => setCriteria([]));
    loadPipeline();
  }, []);

  const review = async () => {
    setBusy(true);
    setError('');
    try {
      const draft = {
        hypothesis,
        lookahead_safe: lookaheadSafe,
        data_ready: dataReady,
        entry_rule: entryRule,
        exit_rule: exitRule,
        stop_loss: stopLoss.trim() === '' ? null : Number(stopLoss),
        sizing,
        cost_bps: costBps.trim() === '' ? null : Number(costBps),
        capacity_note: capacityNote,
        oos_plan: oosPlan,
      };
      const res = await request<ReviewResult>('/edge/review', {
        method: 'POST',
        body: { draft },
      });
      setResult(res);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Review failed');
      setResult(null);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div style={{ maxWidth: 1280, margin: '0 auto', padding: '32px 24px' }}>
      <h1 style={{ fontSize: 28, fontWeight: 700 }}>Edge Research</h1>
      <p style={{ color: 'var(--muted)', fontSize: 14, marginTop: 4 }}>
        Eight deterministic criteria. Lookahead safety, entry/exit and risk are critical — failing
        any of them is a reject, not a revise.
      </p>

      <Card style={{ padding: 20, marginTop: 24 }}>
        <div style={{ fontWeight: 600, marginBottom: 12 }}>Criteria</div>
        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(240px, 1fr))', gap: 8 }}>
          {criteria.map((criterion) => (
            <div key={criterion.key} style={{ display: 'flex', justifyContent: 'space-between', gap: 8, border: '1px solid var(--border)', borderRadius: 8, padding: '10px 12px', fontSize: 13 }}>
              <span>{criterion.label}</span>
              <span style={{ color: 'var(--muted)', fontFamily: 'var(--font-mono, monospace)' }}>{criterion.weight}</span>
            </div>
          ))}
        </div>
      </Card>

      <h2 style={{ fontSize: 20, fontWeight: 600, marginTop: 40 }}>Review a draft</h2>
      <Card style={{ padding: 20, marginTop: 12, display: 'grid', gap: 16 }}>
        <Textarea label="Hypothesis" value={hypothesis} onChange={(e) => setHypothesis(e.target.value)}
          placeholder="A falsifiable statement about what should happen and why." />
        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(240px, 1fr))', gap: 12 }}>
          <Toggle checked={lookaheadSafe} onChange={setLookaheadSafe}
            label="Lookahead safe" description="Signals use only data available at decision time." />
          <Toggle checked={dataReady} onChange={setDataReady}
            label="Data ready" description="Point-in-time data exists for the universe." />
        </div>
        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(260px, 1fr))', gap: 12 }}>
          <Input label="Entry rule" value={entryRule} onChange={(e) => setEntryRule(e.target.value)} />
          <Input label="Exit rule" value={exitRule} onChange={(e) => setExitRule(e.target.value)} />
          <Input label="Stop loss (fraction)" type="number" value={stopLoss}
            onChange={(e) => setStopLoss(e.target.value)} placeholder="0.08" />
          <Input label="Sizing" value={sizing} onChange={(e) => setSizing(e.target.value)} />
          <Input label="Cost bps" type="number" value={costBps}
            onChange={(e) => setCostBps(e.target.value)} placeholder="5" />
          <Input label="Capacity note" value={capacityNote}
            onChange={(e) => setCapacityNote(e.target.value)} />
        </div>
        <Textarea label="Out-of-sample plan" value={oosPlan} onChange={(e) => setOosPlan(e.target.value)}
          placeholder="What is held out, and what will not be tuned on it." />
        <div>
          <Button onClick={review} disabled={busy || !hypothesis.trim()}>
            {busy ? 'Reviewing…' : 'Review draft'}
          </Button>
        </div>

        {error && <span style={{ color: 'var(--bad, #ef4444)', fontSize: 14 }}>{error}</span>}

        {result && (
          <div style={{ borderTop: '1px solid var(--border)', paddingTop: 16 }}>
            <div style={{ display: 'flex', gap: 8, alignItems: 'center', flexWrap: 'wrap' }}>
              <Badge variant={VERDICT_VARIANT[result.verdict] ?? 'zinc'} size="sm">{result.verdict}</Badge>
              <Badge variant="zinc" size="sm">score {result.score}</Badge>
              {result.failed.length > 0 && (
                <span style={{ color: 'var(--muted)', fontSize: 13 }}>
                  missing: {result.failed.join(', ')}
                </span>
              )}
            </div>
            <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', marginTop: 12 }}>
              {Object.entries(result.checks).map(([key, check]) => (
                <Badge key={key} variant={check.passed ? 'zinc' : 'red'} size="sm">
                  {check.label}
                </Badge>
              ))}
            </div>
          </div>
        )}
      </Card>

      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginTop: 40 }}>
        <h2 style={{ fontSize: 20, fontWeight: 600 }}>Pipeline</h2>
        <Button size="sm" variant="secondary" onClick={loadPipeline}>Refresh</Button>
      </div>
      <Card style={{ padding: 20, marginTop: 12 }}>
        {candidates.length === 0 ? (
          <div style={{ color: 'var(--muted)', fontSize: 14 }}>
            No open hypotheses to review. Capture one on the Hypotheses page first.
          </div>
        ) : (
          <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 14 }}>
            <thead>
              <tr style={{ color: 'var(--muted)', textAlign: 'left' }}>
                <th style={{ padding: '6px 4px' }}>Ticker</th>
                <th style={{ padding: '6px 4px' }}>Hypothesis</th>
                <th style={{ padding: '6px 4px' }}>Verdict</th>
                <th style={{ padding: '6px 4px' }}>Score</th>
                <th style={{ padding: '6px 4px' }}>Missing</th>
              </tr>
            </thead>
            <tbody>
              {candidates.map((candidate) => (
                <tr key={candidate.hypothesis_id} style={{ borderTop: '1px solid var(--border)' }}>
                  <td style={{ padding: '6px 4px', fontWeight: 600 }}>{candidate.ticker ?? '—'}</td>
                  <td style={{ padding: '6px 4px', color: 'var(--muted)' }}>
                    {(candidate.draft.hypothesis ?? '').slice(0, 90)}
                  </td>
                  <td style={{ padding: '6px 4px' }}>
                    <Badge variant={VERDICT_VARIANT[candidate.review.verdict] ?? 'zinc'} size="sm">
                      {candidate.review.verdict}
                    </Badge>
                  </td>
                  <td style={{ padding: '6px 4px', fontFamily: 'var(--font-mono, monospace)' }}>
                    {candidate.review.score}
                  </td>
                  <td style={{ padding: '6px 4px', color: 'var(--muted)' }}>
                    {candidate.review.failed.join(', ') || '—'}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Card>
    </div>
  );
}

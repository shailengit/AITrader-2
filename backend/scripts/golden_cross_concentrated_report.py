"""Build the Golden Cross Concentrated HTML report from a completed backtest.

Reads docs/reports/golden_cross_concentrated_result.json (written by the
standalone strategy script) and writes a single self-contained HTML file:

  - hero stat cards
  - strategy details + parameters + source code (collapsible)
  - equity curve with buy/sell milestones (inline SVG)
  - trade-return distribution (deciles)
  - sortable trade table with expandable rows
  - top/bottom trades and exit-reason analysis
  - the known caveats of this profile

No external dependencies: CSS, JS and SVG are all inlined.

Usage:
  cd backend && ./venv/bin/python scripts/golden_cross_concentrated_report.py
"""

import html
import json
import os
from datetime import datetime
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent.parent
REPORTS = REPO / "docs" / "reports"
RESULT = REPORTS / "golden_cross_concentrated_result.json"
OUTPUT = REPORTS / "golden_cross_concentrated_report.html"
STRATEGY_SRC = REPO / "backend" / "app" / "services" / "strategies" / "golden_cross_concentrated.py"


def esc(value) -> str:
    return html.escape(str(value))


def fmt_pct(value) -> str:
    return f"{float(value or 0):+.2f}%"


def fmt_money(value) -> str:
    return f"${float(value or 0):,.0f}"


def color_class(value) -> str:
    return "green" if float(value or 0) >= 0 else "red"


def _closed(trades):
    return [t for t in trades if t.get("side") == "SELL"]


# ── Equity curve ──────────────────────────────────────────────────────

def svg_equity(daily_equity, trades, width=1120, height=380):
    if not daily_equity:
        return "<p>No equity data.</p>"

    pad_l, pad_r, pad_t, pad_b = 70, 20, 20, 40
    plot_w = width - pad_l - pad_r
    plot_h = height - pad_t - pad_b

    n_full = len(daily_equity)
    all_values = [float(p["value"]) for p in daily_equity]
    peak = max(all_values)
    vmin, vmax = min(all_values), peak
    if vmax <= vmin:
        vmax = vmin + 1

    def x_of(i):
        return pad_l + (plot_w * i / max(1, n_full - 1))

    def y_of(v):
        return pad_t + plot_h * (1 - (float(v) - vmin) / (vmax - vmin))

    stride = max(1, n_full // 800)
    sample_idx = list(range(0, n_full, stride))
    if sample_idx[-1] != n_full - 1:
        sample_idx.append(n_full - 1)
    line = " ".join(
        f"{x_of(i):.1f},{y_of(all_values[i]):.1f}" for i in sample_idx)

    # Milestones use the FULL index so every trade is placed, including dates
    # that the polyline downsampling skipped.
    date_index = {str(p["date"])[:10]: i for i, p in enumerate(daily_equity)}
    dates = [str(p["date"])[:10] for p in daily_equity]
    markers = []
    for t in trades:
        is_buy = t.get("side") == "BUY"
        d = str(t.get("entry_date" if is_buy else "exit_date"))[:10]
        if d not in date_index:
            continue
        i = date_index[d]
        v = all_values[i]
        tip = (f"{d} {t['ticker']} "
               f"{'BUY' if is_buy else 'SELL ' + str(t.get('exit_reason'))} "
               f"@ {fmt_money(t.get('entry_price' if is_buy else 'exit_price'))}")
        cls = "buy-dot" if is_buy else "sell-dot"
        markers.append(
            f'<circle class="{cls}" cx="{x_of(i):.1f}" cy="{y_of(v):.1f}" r="3">'
            f"<title>{esc(tip)}</title></circle>")

    # y grid (5 lines) and x labels (first/middle/last)
    grid = []
    for k in range(5):
        v = vmin + (vmax - vmin) * k / 4
        y = y_of(v)
        grid.append(f'<line class="grid" x1="{pad_l}" y1="{y:.1f}" x2="{width - pad_r}" y2="{y:.1f}"/>')
        grid.append(f'<text class="axis" x="{pad_l - 8}" y="{y + 4:.1f}" text-anchor="end">{fmt_money(v)}</text>')

    xlabels = []
    for frac in (0, 0.5, 1):
        i = int((n_full - 1) * frac)
        xlabels.append(
            f'<text class="axis" x="{x_of(i):.1f}" y="{height - 12}" '
            f'text-anchor="middle">{esc(dates[i])}</text>')

    return (
        f'<svg viewBox="0 0 {width} {height}" class="chart" role="img" '
        f'aria-label="Equity curve with buy and sell markers">'
        f'{"".join(grid)}'
        f'<polyline class="equity" points="{line}"/>'
        f'{"".join(markers)}'
        f'{"".join(xlabels)}'
        f'</svg>'
    )


# ── Tables ────────────────────────────────────────────────────────────

def decile_table(closed):
    returns = sorted(float(t.get("return_pct") or 0) for t in closed)
    if not returns:
        return "<p>No closed trades.</p>"
    buckets = 10
    size = max(1, len(returns) // buckets)
    rows = []
    for i in range(buckets):
        chunk = returns[i * size:(i + 1) * size] if i < buckets - 1 else returns[i * size:]
        if not chunk:
            continue
        rows.append(
            f"<tr><td>D{i + 1}</td><td>{len(chunk)}</td>"
            f"<td>{fmt_pct(min(chunk))}</td><td>{fmt_pct(sum(chunk) / len(chunk))}</td>"
            f"<td>{fmt_pct(max(chunk))}</td></tr>")
    return (
        "<table class='data'><thead><tr><th>Decile</th><th>Trades</th>"
        "<th>Min</th><th>Mean</th><th>Max</th></tr></thead><tbody>"
        + "".join(rows) + "</tbody></table>")


def trades_table(closed):
    if not closed:
        return "<p>No closed trades.</p>"
    rows = []
    for i, t in enumerate(sorted(closed, key=lambda x: str(x.get("exit_date")))):
        pnl = float(t.get("pnl_dollars") or 0)
        rows.append(
            f"<tr class='trade-row'>"
            f"<td>{esc(str(t.get('exit_date'))[:10])}</td>"
            f"<td class='ticker'>{esc(t.get('ticker'))}</td>"
            f"<td>{esc(str(t.get('entry_date'))[:10])}</td>"
            f"<td data-sort='{float(t.get('return_pct') or 0):.4f}' "
            f"class='{color_class(t.get('return_pct'))}'>{fmt_pct(t.get('return_pct'))}</td>"
            f"<td data-sort='{int(t.get('holding_days') or 0)}'>{int(t.get('holding_days') or 0)}</td>"
            f"<td>{esc(t.get('exit_reason'))}</td>"
            f"<td data-sort='{pnl:.2f}' class='{color_class(pnl)}'>{fmt_money(pnl)}</td>"
            f"</tr>")
    return (
        "<table class='data sortable' id='trades'><thead><tr>"
        "<th>Exit date</th><th>Ticker</th><th>Entry date</th><th>Return</th>"
        "<th>Hold days</th><th>Exit reason</th><th>P&amp;L</th>"
        "</tr></thead><tbody>" + "".join(rows) + "</tbody></table>")


def top_bottom(closed, n=10):
    if not closed:
        return "<p>No closed trades.</p>"
    ranked = sorted(closed, key=lambda t: float(t.get("return_pct") or 0))

    def block(title, items):
        rows = "".join(
            f"<tr><td class='ticker'>{esc(t.get('ticker'))}</td>"
            f"<td class='{color_class(t.get('return_pct'))}'>{fmt_pct(t.get('return_pct'))}</td>"
            f"<td>{esc(t.get('exit_reason'))}</td></tr>"
            for t in items)
        return (f"<div class='card'><div class='card-title'>{title}</div>"
                f"<table class='data'><tbody>{rows}</tbody></table></div>")

    return (block("Top winners", ranked[::-1][:n])
            + block("Top losers", ranked[:n]))


def exit_analysis(closed):
    reasons = {}
    for t in closed:
        reason = t.get("exit_reason") or "unknown"
        d = reasons.setdefault(reason, {"n": 0, "pnl": 0.0, "wins": 0})
        d["n"] += 1
        d["pnl"] += float(t.get("pnl_dollars") or 0)
        d["wins"] += 1 if float(t.get("pnl_dollars") or 0) > 0 else 0
    if not reasons:
        return "<p>No exits.</p>"
    total = sum(d["n"] for d in reasons.values())
    rows = []
    for reason, d in sorted(reasons.items(), key=lambda kv: -kv[1]["n"]):
        share = 100.0 * d["n"] / total
        win = 100.0 * d["wins"] / d["n"]
        rows.append(
            f"<tr><td>{esc(reason)}</td><td>{d['n']}</td><td>{share:.1f}%</td>"
            f"<td>{win:.1f}%</td><td class='{color_class(d['pnl'])}'>{fmt_money(d['pnl'])}</td>"
            f"<td><div class='bar' style='width:{share * 2.2:.0f}px'></div></td></tr>")
    return (
        "<table class='data'><thead><tr><th>Exit reason</th><th>Count</th>"
        "<th>Share</th><th>Win rate</th><th>Total P&amp;L</th><th></th></tr></thead>"
        "<tbody>" + "".join(rows) + "</tbody></table>")


# ── Static assets ─────────────────────────────────────────────────────

CSS = """
* { margin: 0; padding: 0; box-sizing: border-box; }
body { font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;
       background: #0a0a0f; color: #e2e8f0; padding: 32px 24px; }
.wrap { max-width: 1280px; margin: 0 auto; }
h1 { font-size: 1.9rem; margin-bottom: 4px;
     background: linear-gradient(135deg, #22d3ee, #10b981);
     -webkit-background-clip: text; -webkit-text-fill-color: transparent; }
.subtitle { color: #64748b; font-size: 0.9rem; margin-bottom: 24px; }
.grid-stats { display: grid; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr));
              gap: 12px; margin-bottom: 24px; }
.stat { background: #151b26; border: 1px solid #1e293b; border-radius: 12px; padding: 16px; }
.stat-label { color: #64748b; font-size: 0.72rem; text-transform: uppercase; letter-spacing: 0.5px; }
.stat-value { font-size: 1.35rem; font-weight: 650; margin-top: 6px; }
section { margin-bottom: 32px; }
h2 { font-size: 1.1rem; color: #22d3ee; margin-bottom: 12px; }
.card { background: #151b26; border: 1px solid #1e293b; border-radius: 12px; padding: 18px; }
.card-title { color: #94a3b8; font-size: 0.85rem; font-weight: 600; margin-bottom: 10px; }
.two-col { display: grid; grid-template-columns: 1fr 1fr; gap: 16px; }
.chart { width: 100%; height: auto; background: #10151f; border-radius: 12px; border: 1px solid #1e293b; }
.equity { fill: none; stroke: #22d3ee; stroke-width: 1.6; }
.grid { stroke: #1e293b; stroke-width: 1; }
.axis { fill: #64748b; font-size: 11px; }
.buy-dot { fill: #10b981; opacity: 0.85; }
.sell-dot { fill: #ef4444; opacity: 0.85; }
.legend { color: #64748b; font-size: 0.78rem; margin-top: 8px; }
.dot { display: inline-block; width: 8px; height: 8px; border-radius: 50%; margin: 0 4px 0 12px; }
table.data { width: 100%; border-collapse: collapse; font-size: 0.82rem; }
table.data th { text-align: left; padding: 8px; color: #64748b; font-weight: 500;
                text-transform: uppercase; font-size: 0.7rem; letter-spacing: 0.4px;
                border-bottom: 1px solid #1e293b; }
table.data td { padding: 7px 8px; border-bottom: 1px solid #151b26; }
table.data tbody tr:hover { background: #1a2332; }
.sortable th { cursor: pointer; user-select: none; }
.sortable th:hover { color: #22d3ee; }
.ticker { font-weight: 600; color: #e2e8f0; }
.green { color: #10b981; }
.red { color: #ef4444; }
.bar { height: 8px; background: linear-gradient(90deg, #22d3ee, #10b981); border-radius: 4px; }
.params { display: grid; grid-template-columns: repeat(auto-fit, minmax(230px, 1fr)); gap: 6px 20px;
          font-size: 0.82rem; }
.param { display: flex; justify-content: space-between; border-bottom: 1px dotted #1e293b; padding: 3px 0; }
.param span:first-child { color: #64748b; }
details { margin-top: 12px; }
summary { cursor: pointer; color: #22d3ee; font-size: 0.85rem; }
pre { background: #0d1117; border: 1px solid #1e293b; border-radius: 8px; padding: 14px;
      overflow: auto; max-height: 520px; font-size: 0.75rem; line-height: 1.5; color: #c9d1d9; }
.note { color: #94a3b8; font-size: 0.82rem; line-height: 1.6; }
.note li { margin-left: 18px; margin-bottom: 6px; }
@media (max-width: 820px) { .two-col { grid-template-columns: 1fr; } body { padding: 16px; } }
"""

JS = """
document.querySelectorAll('table.sortable th').forEach(function (th, index) {
  th.addEventListener('click', function () {
    var table = th.closest('table');
    var tbody = table.querySelector('tbody');
    var rows = Array.prototype.slice.call(tbody.querySelectorAll('tr'));
    var asc = th.dataset.asc !== 'true';
    th.dataset.asc = asc;
    rows.sort(function (a, b) {
      var av = a.children[index].dataset.sort;
      var bv = b.children[index].dataset.sort;
      if (av === undefined) {
        av = a.children[index].textContent;
        bv = b.children[index].textContent;
        return asc ? av.localeCompare(bv) : bv.localeCompare(av);
      }
      return asc ? parseFloat(av) - parseFloat(bv) : parseFloat(bv) - parseFloat(av);
    });
    rows.forEach(function (r) { tbody.appendChild(r); });
  });
});
"""


def build_report(payload) -> str:
    summary = payload.get("summary") or {}
    config = payload.get("config") or {}
    trades = payload.get("trades") or []
    closed = _closed(trades)
    equity = payload.get("daily_equity") or []

    stats = [
        ("Total return", fmt_pct(summary.get("total_return_pct")),
         color_class(summary.get("total_return_pct"))),
        ("CAGR", fmt_pct(summary.get("cagr_pct")), color_class(summary.get("cagr_pct"))),
        ("Alpha vs SPY", fmt_pct(summary.get("alpha_pct")), color_class(summary.get("alpha_pct"))),
        ("Sharpe", f"{float(summary.get('sharpe_ratio') or 0):.2f}", ""),
        ("Max drawdown", fmt_pct(-abs(float(summary.get('max_drawdown_pct') or 0))), "red"),
        ("Win rate", f"{float(summary.get('win_rate') or 0):.1f}%", ""),
        ("Profit factor", f"{float(summary.get('profit_factor') or 0):.2f}", ""),
        ("Trades", str(int(summary.get("total_trades") or 0)), ""),
        ("Final value", fmt_money(summary.get("final_portfolio")), ""),
    ]
    stats_html = "".join(
        f"<div class='stat'><div class='stat-label'>{esc(label)}</div>"
        f"<div class='stat-value {cls}'>{value}</div></div>"
        for label, value, cls in stats)

    params_html = "".join(
        f"<div class='param'><span>{esc(k)}</span><span>{esc(v)}</span></div>"
        for k, v in sorted(config.items()))

    try:
        source = STRATEGY_SRC.read_text()
    except OSError:
        source = "(source unavailable)"

    warmup = payload.get("warmup_warnings") or []
    warmup_html = ("<ul class='note'>" + "".join(f"<li>{esc(w)}</li>" for w in warmup) + "</ul>"
                   if warmup else "<p class='note'>EMA200 converged for every scanned ticker.</p>")

    generated = datetime.now().strftime("%Y-%m-%d %H:%M")
    as_of = esc(payload.get("as_of"))
    end = esc(payload.get("end"))

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Golden Cross Concentrated — Report</title>
<style>{CSS}</style>
</head>
<body>
<div class="wrap">
  <h1>Golden Cross Concentrated</h1>
  <div class="subtitle">{as_of} → {end} · equal-weight 3-slot EMA20/EMA200 rotation ·
    generated {generated}</div>

  <div class="grid-stats">{stats_html}</div>

  <section>
    <h2>Equity curve</h2>
    <div class="card">
      {svg_equity(equity, trades)}
      <div class="legend"><span class="dot" style="background:#10b981"></span>buy
        <span class="dot" style="background:#ef4444"></span>sell · hover a marker for
        date, ticker, price and exit reason</div>
    </div>
  </section>

  <section>
    <h2>Strategy details</h2>
    <div class="card">
      <div class="params">{params_html}</div>
      <details>
        <summary>Strategy source code</summary>
        <pre>{esc(source)}</pre>
      </details>
      <details>
        <summary>Data and warmup notes</summary>
        {warmup_html}
      </details>
    </div>
  </section>

  <section>
    <h2>Trade-return distribution</h2>
    <div class="card">{decile_table(closed)}</div>
  </section>

  <section>
    <h2>Closed trades ({len(closed)})</h2>
    <div class="card">{trades_table(closed)}</div>
  </section>

  <section>
    <h2>Top and bottom trades</h2>
    <div class="two-col">{top_bottom(closed)}</div>
  </section>

  <section>
    <h2>Exit analysis</h2>
    <div class="card">{exit_analysis(closed)}</div>
  </section>

  <section>
    <h2>Known caveats</h2>
    <div class="card note">
      <ul>
        <li><strong>3 holdings, no sector cap:</strong> a single whipsaw removes a third
            of the book, and sector concentration is unbounded. Low-holdings counts lost
            to a 5-holding baseline in this repo's tuning A/Bs.</li>
        <li><strong>Market cap is a present-day snapshot</strong> from
            <code>stock_metadata</code>; the 40% cap component leaks today's size into
            historical rankings. Universe membership is likewise present-day
            (survivorship bias).</li>
        <li><strong>Single-run results are path-chaotic</strong>: integer share counts mean
            a small cost or date change flips the trajectory. Treat these KPIs as one
            sample, not an estimate — use multi-start medians before ranking any lever.</li>
        <li><strong>No hard stop and no bear-market de-risking:</strong> drawdown control
            comes only from the death-cross exits, the 20% trail and the 120-day time stop.</li>
      </ul>
    </div>
  </section>
</div>
<script>{JS}</script>
</body>
</html>
"""


def main():
    if not RESULT.exists():
        raise SystemExit(
            f"{RESULT} not found — run strategies/golden_cross_concentrated.py first")
    payload = json.loads(RESULT.read_text())
    OUTPUT.write_text(build_report(payload))
    size_kb = os.path.getsize(OUTPUT) / 1024
    print(f"Report written to {OUTPUT} ({size_kb:.0f} KB)")


if __name__ == "__main__":
    main()

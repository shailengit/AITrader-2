# Golden Cross Concentrated — Strategy Spec

Status: Phase 1 approved 2026-11-26; risk levers revised in Phase 4 after the
lever screen (see "Final profile" below).
Implementation: `backend/app/services/strategies/golden_cross_concentrated.py`
Wrapper: `strategies/golden_cross_concentrated.py`

## Intent

A concentrated EMA20/EMA200 golden-cross rotation: three slots, equal weight,
max 2 per sector and 50% exposure in a SPY<SMA200 regime. Trend entries are
ranked by causal crossover strength and market cap, and exits are
death-cross-first with a 30% trail.

The risk levers were revised in Phase 4: the originally specified profile
(no sector cap, no bear mode, 20% trail, 120-day time stop) produced a
+5.41% total return and −136.62% alpha. The measured risk set restores the
edge while keeping the 3-slot, equal-weight core.

## Decisions (with the reasoning that produced them)

| Topic | Decision | Notes |
|---|---|---|
| Entry | Golden cross: EMA20 crosses above EMA200 on the signal bar | Slow line is EMA, never SMA (validated 6/6 on this stack). Entry only on the exact cross bar — no "already above" entries. |
| Speed | `fast_span=20`, `slow_span=200`, EMA | Fast span is measured, not assumed; 20 is the reference default that beat 10 in both slow-line contexts. |
| Volatility filter | 14-day daily-return std ≤ 5% | The only risk control selected. Excludes extreme-instability names. |
| Volume filter | OFF | A 1.0x cross-day filter cost 12–26pp median CAGR on DailyGoldenCross; kept as a lever, off by default. |
| Score | `0.60 × angle_norm + 0.40 × cap_norm` | `angle_norm = 1/(1+e^(-100·angle))`; `cap_norm` normalized against the WHOLE universe. Causal angle window: `cross_idx-3 .. cross_idx`. |
| Ranking | Composite score descending | Ties broken by ticker for determinism. |
| Holdings | **3** | Deliberate choice. Measured downside: the MQR tuning A/B (`9557d70`) found low-holdings counts lose to the 5-holding baseline; one whipsaw removes a third of the book. Recorded as an accepted risk, not an oversight. |
| Sizing | Equal weight, 1/3 each | Adapter change required: it sized by score only. `sizing_method="equal"` added; live runner reads `sizing_pcts=[1/3,1/3,1/3]`. |
| Sector cap | 2 | **Revised in Phase 4** (originally off). Part of the measured risk set. |
| Bear mode | `bear_exposure=0.50` | **Revised in Phase 4** (originally 1.00/off). SPY < SMA200 halves new-entry exposure. |
| Exit priority | `strategy_exit` → `take_profit` → `trailing_stop` → `time_stop` | Death cross and death-cross warning come first. |
| Death-cross warning | `spread_pct < 0.005` and close < fast EMA | Reference default; re-tuned on the EMA20/EMA200 pair. |
| Take profit | 30% | The measured exit-A/B winner (`50ed063` rejected raising it). |
| Trailing stop | 30% | **Revised in Phase 4** (originally 20%). Measured with `protect_winners`; the wider trail lets winners run without early stops. |
| Time stop | 60 days | **Revised in Phase 4** (originally 120). Part of the measured exit set. |
| Hard stop | 0 (disabled) | As specified; parent reference also disables it. |
| Min hold | 7 days | Reference default. |
| Protect winners | ON | Keep a holding that leaves the top-3 while still above entry, so winners run. |
| Re-score holdings | ON | Rotation compares current spread + cap, not the entry score. |
| Cost | 5 bps per side | Costless runs overstated this stack by ~5–7pp CAGR. |
| Universe | All per-ticker tables except ETFs, `vix`, and metadata/financials | `get_all_tickers` already excludes VIX. |

## Indicator warmup (non-negotiable)

- EMA200 needs ~830 bars to converge; an `ewm` value exists from bar 1, so an
  unconverged EMA is indistinguishable from a converged one.
- Load from a fixed early floor (`2008-01-01`) or `first_date − 1300 calendar
  days`, whichever is earlier, with `LIMIT 8000`.
- Any date with fewer than 830 bars behind it is skipped, and a bounded warning
  is recorded and surfaced with the run.

## Implementation route

Independent `Strategy` subclass (user decision), not a subclass of
`DailyGoldenCrossRotation`. Consequence: signal, exit, scoring and precompute
logic are duplicated. Mitigation:

1. All SQL uses bound parameters (`:as_of`, `:load_start`); no date is
   interpolated.
2. A parity test monkeypatches the universe to a few tickers and asserts this
   class and `DailyGoldenCrossRotation` (under identical config) produce
   identical `precompute_signals` output and identical `should_exit` verdicts.
   The copies cannot drift silently.

## Phase 3 verification (2026-11-26)

- Both files parse; the wrapper delegates to `StrategyBacktestAdapter` and has
  no simulation loop (`grep` checks as specified by the skill).
- 8 tests pass, including signal/exit parity with `DailyGoldenCrossRotation`
  under an identical config, and live-path vs precomputed-path agreement.
- Full-period run (2020-01-01 → 2026-11-25, $100k, 5 bps/side):
  total return **+5.41%**, CAGR **0.77%**, alpha **−136.62%**, Sharpe **0.15**,
  max DD **51.25%**, win rate **23.9%**, profit factor **0.95**, 230 trades.
- **The reference class, configured identically, reproduces these numbers
  exactly** (+5.41 / 0.77 / −136.62 / 51.25 / 230 trades). The implementation is
  therefore correct; the poor result is a property of this profile.
- Equal sizing is deploying capital: 97.6% of days have 3 holdings, mean cash
  share 2.5%. The result is not an artefact of idle cash.
- Warmup: 209 of 1503 tickers have <830 bars at the 2020 start and are skipped
  (13.9%) — expected for recent listings, and reported by the run.
- Report: `docs/reports/golden_cross_concentrated_report.html`.

**Conclusion:** do not deploy this profile as-is. The one-run result is still a
single path; see Phase 4 for the lever screen.

## Phase 4 lever screen (2026-11-26)

Signals precomputed once over 2018-01-01→2026-07-08 and shared by every run.
Three starts (2018/2020/2022), medians of per-year metrics. The committed
`docs/reports/summary.json` (+340%, CAGR 25.5%) is **stale**: it predates the
lookahead fix `817817e` (2026-10-03) and is not a benchmark. The post-fix
sidecar (`daily_golden_cross.meta.json`) records CAGR 20.15%.

Reference default at its own config, same period: total +258.79%, CAGR 21.66%,
alpha +107.08, Sharpe 0.97, max DD 36.82%, PF 1.50. The edge is real.

| Config (3 holdings unless noted) | CAGR% | Alpha% | Sharpe | MaxDD% | PF |
|---|---|---|---|---|---|
| baseline (specified profile) | −1.73 | −161.80 | 0.04 | 51.25 | 0.92 |
| + bear 0.50 | 2.97 | −105.34 | 0.25 | 37.16 | 1.03 |
| + 5 holdings | 4.08 | −110.23 | 0.29 | 38.25 | 1.06 |
| + sector cap 2 | −0.28 | −140.90 | 0.11 | 54.17 | 0.93 |
| + 30% trail | 1.01 | −134.87 | 0.16 | 48.56 | 0.96 |
| + score-squared sizing | −10.51 | −203.21 | −0.15 | 62.85 | 0.82 |
| ref_combo (all measured levers) | 18.15 | +59.95 | 0.82 | 36.41 | 1.60 |
| ref_equal (measured levers, equal weight) | 16.58 | +53.36 | **0.87** | **27.91** | **1.65** |

Findings:

1. **No single lever fixes it.** The best single change is 5 holdings at CAGR
   4.08% — still far below SPY.
2. **Score-squared sizing alone is harmful** (−10.51% CAGR). It only works
   inside the measured risk set, which cuts drawdown and changes which names
   survive. Sizing and risk control are coupled; do not adopt one without the
   other.
3. **The edge is the combination**: bear mode + sector cap + 30% trail + 60-day
   time stop + score-squared. With all of them, 3 holdings still reaches 18.15%
   CAGR and Sharpe 0.82 (the 5-holding reference reaches 21.66% and 0.97), so
   the concentration costs about 3.5pp of CAGR rather than destroying the edge.
4. The 2022 start is materially weaker than 2018/2020 for every config — the
   edge is regime-dependent, as expected for a trend strategy.

**Equal-weight result:** `ref_equal` keeps the edge — median CAGR 16.58% vs
18.15% for score-squared, but **Sharpe 0.87 vs 0.82, max DD 27.91% vs 36.41%,
PF 1.65 vs 1.60**, and it wins at the 2020 start (22.35% vs 19.06%). Equal
weight trades ~1.6pp of median CAGR for substantially better risk metrics, so
the original equal-weight choice is retained.

**Decision recorded:** adopt the measured risk set (bear 0.50, sector cap 2,
30% trail, 60-day time stop) as the defaults, keep 3 holdings and equal weight
(`ref_equal`).

### 6-start confirmation (2018/2019/2020/2021/2022/2023, end 2026-07-08)

| Config | CAGR% | Alpha% | Sharpe | MaxDD% | Win% | PF | Trades/yr |
|---|---|---|---|---|---|---|---|
| **ref_equal (final)** | **20.20** | 60.58 | **1.02** | **27.79** | 29.7 | **1.70** | 44.5 |
| ref_full (5 slots, score-squared) | 18.88 | 68.72 | 0.88 | 36.30 | 30.4 | 1.48 | 71.8 |

`ref_equal` wins on CAGR, Sharpe, max drawdown and profit factor, and trades
less. `ref_full` has a higher median alpha but a far wider dispersion: it wins
the 2018/2019 starts on alpha and loses the 2021/2023 starts outright (−11.5
and −42.5 vs SPY). The concentrated equal-weight profile is the better
risk-adjusted choice and is what ships.

**Final profile:** 3 holdings, equal weight (1/3), sector cap 2, bear 0.50,
30% trail, 30% take profit, 60-day time stop, 7-day min hold, no hard stop,
causal 60/40 angle+cap score, 5 bps/side.

## Known data caveats

- `stock_metadata.market_cap` is a **present-day snapshot**. The 40% cap
  component therefore leaks today's size into historical rankings. This is
  inherited from the reference and not fixable without point-in-time cap data.
- Universe membership is also present-day (survivorship bias).
- Market cap is guarded for NULL (`None` → 0.0); sector defaults to "Unknown".

## Measurement protocol (Phase 4)

- Never rank levers from one run: integer share counts make a single path
  chaotic (0.06%/yr cost moved CAGR 4.4 pts).
- Use ≥6 fixed starts or a 100-run batch; compare **medians**.
- Compare against SPY (alpha), not raw return.
- Run each config variant in a fresh subprocess to avoid module-cache
  contamination.

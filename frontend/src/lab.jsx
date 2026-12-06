import React, { useEffect, useState } from "react";
import {
  Activity,
  ChartNoAxesCombined,
  ChevronRight,
  Play,
  SlidersHorizontal,
} from "lucide-react";
import {
  api,
  post,
  useLoad,
  Intro,
  Metric,
  Status,
  Sources,
  pct,
  cash,
  day,
  fmt,
  Table,
} from "./ui";
import { Chart } from "./chart";
import { Cohorts } from "./cohort";
export function Lab() {
  const [showIL, setShowIL] = useState(false);
  const pools = useLoad(() => api("/api/pools/trending"), []);
  const [address, setAddress] = useState(""),
    [mode, setMode] = useState("preset"),
    [custom, setCustom] = useState("");
  const [form, setForm] = useState({
    timeframe: "hour",
    range_pct: 20,
    capital_usd: 10000,
    fee_bps: 30,
    slippage_bps: 10,
  });
  const [job, setJob] = useState(null);
  useEffect(() => {
    if (pools.data?.rows.length) {
      const p =
        pools.data.rows.find((r) => r.tvl_usd > 0) || pools.data.rows[0];
      setAddress(p.address);
      setJob({ ...form, pool_address: p.address });
    }
  }, [pools.data]);
  const replay = useLoad(
    () => (job ? api("/api/backtest/lp", post(job)) : Promise.resolve(null)),
    [job],
  );
  const d = replay.data;
  const field = (k, v) => setForm((prev) => ({ ...prev, [k]: v }));
  const selected = mode === "custom" ? custom.trim() : address;
  const dirty =
    (job && Object.keys(form).some((k) => job[k] !== form[k])) ||
    (job && selected !== job.pool_address);
  return (
    <>
      <Intro
        section="RESEARCH DESK / LIQUIDITY"
        title="LP strategy lab"
        description="Replay a Solana pool. Measure what fees earned against what divergence cost."
      >
        <div className="modeltag">
          <Activity size={14} /> Historical simulation
        </div>
      </Intro>
      <div className="metrics">
        <Metric
          label="Ending NAV"
          value={cash(d?.end_nav_usd)}
          detail="Concentrated position"
        />
        <Metric
          label="Net vs. HODL"
          value={cash(d?.net_vs_hodl_usd)}
          detail="After entry and exit costs"
          tone={d?.net_vs_hodl_usd >= 0 ? "green" : "pink"}
        />
        <Metric
          label="Estimated fees"
          value={cash(d?.fee_income_usd)}
          detail="Cumulative LP income"
          tone="green"
        />
        <Metric
          label="Time in range"
          value={pct(d?.pct_time_in_range)}
          detail="Estimated active share"
        />
      </div>
      <div className="labgrid">
        <div className="stack">
          <section className="panel chartpanel">
            <div className="panelhead">
              <div>
                <div className="eyebrow">PERFORMANCE</div>
                <h2>{showIL ? "Impermanent loss" : "Equity curve"}</h2>
              </div>
              <div className="seg chartmode" aria-label="Chart measure">
                <button aria-pressed={!showIL} onClick={() => setShowIL(false)}>
                  NAV
                </button>
                <button aria-pressed={showIL} onClick={() => setShowIL(true)}>
                  IL
                </button>
              </div>
            </div>
            <div className="poolline">
              <b>{d?.pool.name || "Pool replay"}</b>
              {d && (
                <>
                  <ChevronRight size={13} />
                  <span>{d.pool.dex}</span>
                </>
              )}
            </div>
            <Status state={replay} />
            {d ? (
              <Chart key={String(showIL)} curve={d.curve} showIL={showIL} />
            ) : (
              <div className="emptychart">
                <ChartNoAxesCombined size={36} />
                <span>
                  {replay.busy
                    ? "Valuing historical positions…"
                    : "Select a pool to load its curve"}
                </span>
              </div>
            )}
            {d && (
              <div className="chartfooter">
                <span>
                  {day(d.curve[0].ts)} — {day(d.last_mark)} UTC
                </span>
                <b>{d.candles} bars</b>
              </div>
            )}
          </section>
          {d && (
            <section className="panel">
              <div className="panelhead">
                <div>
                  <div className="eyebrow">ATTRIBUTION</div>
                  <h2>Risk & execution</h2>
                </div>
              </div>
              <Table
                heads={["Measure", "Concentrated LP", "Full-range LP"]}
                rows={[
                  [
                    "Final portfolio value",
                    cash(d.end_nav_usd),
                    cash(d.cp_nav_usd),
                  ],
                  [
                    "Matched-inventory IL",
                    pct(d.clmm_il_pct),
                    pct(d.cp_il_pct),
                  ],
                  [
                    "Estimated fees",
                    cash(d.fee_income_usd),
                    cash(d.cp_fee_income_usd),
                  ],
                  ["Matched-inventory IL drag", cash(d.il_drag_usd), "—"],
                  [
                    "50/50 HODL ending value",
                    cash(d.hodl_usd),
                    cash(d.hodl_usd),
                  ],
                  [
                    "LP concentration",
                    fmt(d.concentration_factor) + "×",
                    "1.00×",
                  ],
                  ["Maximum drawdown", pct(d.max_drawdown_pct), "—"],
                  ["Annualized Sharpe-like", fmt(d.sharpe_like), "—"],
                  ["Realized-window fee APR", pct(d.fee_apr_pct), "—"],
                  [
                    "Entry / exit cost",
                    cash(d.entry_cost_usd) + " / " + cash(d.exit_cost_usd),
                    "—",
                  ],
                ]}
              />
              <p className="footnote">
                Entry {d.p0.toPrecision(5)} → exit {d.pt.toPrecision(5)} quote
                per base. Range {d.lower.toPrecision(5)}–
                {d.upper.toPrecision(5)}. Fee estimates use {d.tvl_basis} TVL
                and candle-range occupancy. {d.zero_volume_bars} zero-volume
                bars. Terminal coverage: {d.coverage.replaceAll("_", " ")}.
              </p>
              <Sources data={d} />
            </section>
          )}
          <Cohorts />
        </div>
        <form
          className="panel controls"
          onSubmit={(e) => {
            e.preventDefault();
            setJob({ ...form, pool_address: selected });
          }}
        >
          <div className="panelhead">
            <div>
              <div className="eyebrow">CONFIGURATION</div>
              <h2>Strategy inputs</h2>
            </div>
            <SlidersHorizontal size={18} />
          </div>
          <div className="seg">
            {["preset", "custom"].map((v) => (
              <button
                type="button"
                key={v}
                aria-pressed={v === mode}
                onClick={() => setMode(v)}
              >
                {v === "preset" ? "Trending pools" : "Custom address"}
              </button>
            ))}
          </div>
          <Status state={pools} />
          {mode === "preset" ? (
            <label>
              Solana pool
              <select
                value={address}
                onChange={(e) => setAddress(e.target.value)}
              >
                {pools.data?.rows.map((p) => (
                  <option key={p.address} value={p.address}>
                    {p.name} · {p.dex}
                  </option>
                ))}
              </select>
            </label>
          ) : (
            <label>
              Solana pool address
              <input
                value={custom}
                onChange={(e) => setCustom(e.target.value)}
                required
                placeholder="Base58 pool address"
              />
            </label>
          )}
          <label>
            Candle interval
            <select
              value={form.timeframe}
              onChange={(e) => field("timeframe", e.target.value)}
            >
              <option value="hour">Hourly · up to 7 days</option>
              <option value="day">Daily · up to 90 days</option>
            </select>
          </label>
          <label>
            Initial capital · USD
            <input
              type="number"
              min=".01"
              max="1000000000"
              step="any"
              required
              value={form.capital_usd}
              onChange={(e) =>
                field(
                  "capital_usd",
                  e.target.value === "" ? "" : Number(e.target.value),
                )
              }
            />
          </label>
          <label className="rangelabel">
            <span>
              Liquidity range <b>±{form.range_pct}%</b>
            </span>
            <input
              aria-label="Liquidity range"
              type="range"
              min="5"
              max="100"
              value={form.range_pct}
              onChange={(e) => field("range_pct", Number(e.target.value))}
            />
            <small>
              ±5% <i /> ±100%
            </small>
          </label>
          <div className="twocol">
            {[
              ["fee_bps", "LP fee · bps"],
              ["slippage_bps", "Slippage · bps"],
            ].map(([k, n]) => (
              <label key={k}>
                {n}
                <input
                  required
                  type="number"
                  min="0"
                  max="1000"
                  step="any"
                  value={form[k]}
                  onChange={(e) =>
                    field(
                      k,
                      e.target.value === "" ? "" : Number(e.target.value),
                    )
                  }
                />
              </label>
            ))}
          </div>
          <button className="primary" disabled={!selected || replay.busy}>
            <Play size={15} />
            {replay.busy ? "Running replay…" : "Run backtest"}
          </button>
          {dirty && <small className="hint">Run to apply edited inputs.</small>}
        </form>
      </div>
    </>
  );
}

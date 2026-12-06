import React, { useState } from "react";
import {
  api,
  post,
  useLoad,
  Intro,
  Status,
  Metric,
  Sources,
  Table,
  pct,
  fmt,
  cash,
} from "./ui";
import { ArrowRight, ExternalLink } from "lucide-react";
const SOL = "So11111111111111111111111111111111111111112";
export function Comparator() {
  const [mint, setMint] = useState(SOL),
    [query, setQuery] = useState({ mint: SOL });
  const s = useLoad(
    () => api("/api/pools/compare?token=" + encodeURIComponent(query.mint)),
    [query],
  );
  return (
    <>
      <Intro
        section="RESEARCH DESK / VENUES"
        title="Pool comparison"
        description="Compare fee density and seven-day divergence across pools for one Solana mint."
      />
      <form
        className="panel inlineform"
        onSubmit={(e) => {
          e.preventDefault();
          setQuery({ mint: mint.trim() });
        }}
      >
        <label>
          Token mint
          <input
            required
            value={mint}
            onChange={(e) => setMint(e.target.value)}
          />
        </label>
        <button className="primary" disabled={s.busy}>
          Compare pools <ArrowRight size={15} />
        </button>
      </form>
      <section className="panel">
        <div className="panelhead">
          <div>
            <div className="eyebrow">POOL UNIVERSE</div>
            <h2>Venue comparison</h2>
          </div>
        </div>
        <Status state={s} />
        {s.data && (
          <>
            <Table
              heads={[
                "Pair / venue",
                "TVL",
                "24h volume",
                "Fee · bps",
                "Fee APR¹",
                "7d CP IL",
              ]}
              rows={s.data.rows.map((r) => [
                <div>
                  <b>{r.name}</b>
                  <small>{r.dex}</small>
                </div>,
                cash(r.tvl_usd),
                cash(r.volume_usd),
                fmt(r.fee_bps) + " · " + r.fee_source,
                pct(r.fee_apr_pct),
                r.issue ? <small>{r.issue}</small> : pct(r.il_pct),
              ])}
            />
            <p className="footnote">
              ¹ Simple annualization of one day’s pool turnover. IL uses the
              same seven completed UTC days across pairs. Each pool retains its
              own quote asset.
            </p>
            <Sources data={s.data} />
          </>
        )}
      </section>
    </>
  );
}
export function Funding() {
  const [fee, setFee] = useState(5),
    [query, setQuery] = useState({ fee: 5 });
  const s = useLoad(
      () => api("/api/funding/basis?taker_bps=" + query.fee),
      [query],
    ),
    d = s.data;
  return (
    <>
      <Intro
        section="RESEARCH DESK / DERIVATIVES"
        title="Funding & basis"
        description="Measure venue-to-venue funding divergence and the cost of carrying a hedge."
      />
      <form
        className="panel inlineform"
        onSubmit={(e) => {
          e.preventDefault();
          setQuery({ fee });
        }}
      >
        <label>
          Taker fee per leg · bps
          <input
            type="number"
            required
            min="0"
            max="100"
            step=".1"
            value={fee}
            onChange={(e) => setFee(e.target.value)}
          />
        </label>
        <button className="primary" disabled={s.busy}>
          Refresh desk <ArrowRight size={15} />
        </button>
      </form>
      <Status state={s} />
      {d && (
        <>
          {d.issues.map((i) => (
            <p className="notice" key={i}>
              {i}
            </p>
          ))}
          <div className="metrics flexmetrics">
            {d.pairs.map((p) => (
              <Metric
                key={p.asset}
                label={p.asset + " · annualized divergence"}
                value={pct(p.apr_pct)}
                detail={
                  "Long " +
                  p.long +
                  " / Short " +
                  p.short +
                  " · " +
                  fmt(p.breakeven_days) +
                  "d fee recovery"
                }
                tone="green"
              />
            ))}
          </div>
          <section className="panel">
            <div className="panelhead">
              <div>
                <div className="eyebrow">PERPETUAL MARKETS</div>
                <h2>Cross-venue tape</h2>
              </div>
              <span className="pill">{d.rows.length} contracts</span>
            </div>
            <Table
              heads={[
                "Contract / venue",
                "Mark / index",
                "Basis · bps",
                "Funding APR",
                "Interval",
                "Fee recovery¹",
                "OI · USD",
                "Spread %",
              ]}
              rows={d.rows.map((r) => [
                <div>
                  <b>{r.symbol}</b>
                  <small>
                    {r.venue} · {r.source}
                  </small>
                </div>,
                <div>
                  {fmt(r.mark)}
                  <small>{fmt(r.index)}</small>
                </div>,
                fmt(r.basis_bps),
                pct(r.funding_apr_pct),
                r.hours + "h · " + r.interval_note,
                fmt(r.breakeven_days) + " d",
                cash(r.open_interest),
                fmt(r.spread_pct, 3),
              ])}
            />
            <p className="footnote">
              ¹ Long spot / short perp. Four taker fills. Positive funding pays
              shorts. Index is the spot proxy. Rates can reset before costs are
              recovered.
            </p>
            <Sources data={d} />
          </section>
        </>
      )}
    </>
  );
}
function localKey() {
  let k = localStorage.getItem("tq_workspace");
  if (!k) {
    const bytes = crypto.getRandomValues(new Uint8Array(24));
    k = Array.from(bytes, (x) => x.toString(16).padStart(2, "0")).join("");
    localStorage.setItem("tq_workspace", k);
  }
  return k;
}
function Alerts() {
  const [key, setKey] = useState(localKey),
    [rev, setRev] = useState(0),
    [msg, setMsg] = useState(""),
    [saving, setSaving] = useState(false);
  const [rule, setRule] = useState({
    metric: "equity_basis_bps",
    target: "NVDAX",
    op: "gte",
    threshold: 50,
    channel: "desk",
  });
  const headers = { Authorization: "Bearer " + key };
  const list = useLoad(() => api("/api/alerts", { headers }), [key, rev]);
  async function remove(id) {
    try {
      await api("/api/alerts/" + id, { method: "DELETE", headers });
      setRev((x) => x + 1);
      setMsg("Rule removed.");
    } catch (e) {
      setMsg(e.message);
    }
  }
  function field(k, v) {
    setRule({ ...rule, [k]: v });
  }
  async function submit(e) {
    e.preventDefault();
    setSaving(true);
    setMsg("");
    try {
      await api("/api/alerts", post(rule, headers));
      setMsg("Rule saved.");
      setRev(rev + 1);
    } catch (err) {
      setMsg(err.message);
    } finally {
      setSaving(false);
    }
  }
  return (
    <section className="panel">
      <div className="panelhead">
        <div>
          <div className="eyebrow">MONITORING</div>
          <h2>Alert rules</h2>
        </div>
      </div>
      <details className="workspace">
        <summary>Use a Pro workspace token</summary>
        <form
          onSubmit={(e) => {
            e.preventDefault();
            setKey(e.target.elements.token.value);
            setMsg("Workspace selected for this session.");
          }}
        >
          <input
            name="token"
            type="password"
            required
            minLength="32"
            placeholder="Workspace token"
            aria-label="Pro workspace token"
          />
          <button>Open workspace</button>
        </form>
      </details>
      <form className="alertform" onSubmit={submit}>
        <label>
          Metric
          <select
            value={rule.metric}
            onChange={(e) =>
              setRule({
                ...rule,
                metric: e.target.value,
                target: {
                  equity_basis_bps: "NVDAX",
                  funding_basis_bps: "binance_futures/SOLUSDT",
                  clmm_il_pct: "",
                }[e.target.value],
              })
            }
          >
            <option value="equity_basis_bps">Equity basis · bps</option>
            <option value="funding_basis_bps">Perp basis · bps</option>
            <option value="clmm_il_pct">CLMM IL · %</option>
          </select>
        </label>
        <label>
          {rule.metric === "clmm_il_pct"
            ? "Pool address · ±20% hourly"
            : rule.metric === "funding_basis_bps"
              ? "Venue / contract"
              : "Equity token symbol"}
          <input
            required
            value={rule.target}
            onChange={(e) => field("target", e.target.value)}
          />
        </label>
        <div className="twocol">
          <label>
            Condition
            <select
              value={rule.op}
              onChange={(e) => field("op", e.target.value)}
            >
              <option value="gte">At or above</option>
              <option value="lte">At or below</option>
            </select>
          </label>
          <label>
            Threshold
            <input
              type="number"
              step="any"
              required
              value={rule.threshold}
              onChange={(e) =>
                field(
                  "threshold",
                  e.target.value === "" ? "" : Number(e.target.value),
                )
              }
            />
          </label>
        </div>
        <label>
          Delivery
          <select
            value={rule.channel}
            onChange={(e) => field("channel", e.target.value)}
          >
            <option value="desk">Private desk</option>
            <option value="webhook">Webhook · Pro</option>
            <option value="telegram">Telegram · Pro</option>
          </select>
        </label>
        <button className="primary" disabled={saving}>
          Save rule
        </button>
        <span role="status" className="hint">
          {msg}
        </span>
      </form>
      <Status state={list} />
      {list.data?.rows.map((r) => (
        <div className="rule" key={r.id}>
          <button className="removerule" onClick={() => remove(r.id)}>
            Remove
          </button>
          <b>{r.target}</b>
          <small>
            {r.metric} {r.op === "lte" ? "≤" : "≥"} {r.threshold} · {r.channel}{" "}
            ·{" "}
            {r.checked
              ? r.active
                ? "triggered"
                : "watching"
              : "awaiting evaluation"}
          </small>
        </div>
      ))}
      {list.data?.events.map((e) => (
        <div className="rule" key={e.id}>
          Rule #{e.alert_id} · {fmt(e.value)} · {e.status}
        </div>
      ))}
    </section>
  );
}
function Blink() {
  const [account, setAccount] = useState(""),
    [msg, setMsg] = useState(""),
    [busy, setBusy] = useState(false);
  async function simulate(e) {
    e.preventDefault();
    setBusy(true);
    try {
      const d = await api("/api/actions/rebalance", post({ account }));
      setMsg(d.message);
    } catch (err) {
      setMsg(err.message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <section className="panel">
      <div className="panelhead">
        <div>
          <div className="eyebrow">SOLANA ACTION</div>
          <h2>Hedge SOL exposure</h2>
        </div>
      </div>
      <div className="blinkbody">
        <p>
          Prepare a 0.01 SOL → USDC swap at 50 bps maximum slippage. Inspect the
          simulation, then open a compatible wallet to review the transaction.
        </p>
        <form onSubmit={simulate}>
          <label>
            Wallet public key
            <input
              value={account}
              required
              onChange={(e) => setAccount(e.target.value)}
              placeholder="Solana public address"
            />
          </label>
          <button className="outline" disabled={busy}>
            {busy ? "Simulating…" : "Simulate hedge"}
          </button>
          <span className="hint" role="status">
            {msg}
          </span>
        </form>
        <a href={"solana-action:" + location.origin + "/api/actions/rebalance"}>
          Open wallet action <ExternalLink size={12} />
        </a>
      </div>
    </section>
  );
}
export function Equities() {
  const s = useLoad(() => api("/api/rwa/liquidity"), []);
  return (
    <>
      <Intro
        section="RESEARCH DESK / REAL-WORLD ASSETS"
        title="Equity liquidity"
        description="Inspect tokenized stock liquidity, issuer basis and size-dependent execution drag."
      />
      <section className="panel">
        <div className="panelhead">
          <div>
            <div className="eyebrow">SOLANA xSTOCKS</div>
            <h2>Liquidity monitor</h2>
          </div>
        </div>
        <Status state={s} />
        {s.data && (
          <>
            <Table
              heads={[
                "Asset",
                "DEX price",
                "Issuer ref.",
                "Issuer basis · bps",
                "Market basis · bps",
                "Pool TVL",
                "24h pool vol.",
                "$1k impact",
                "$10k impact",
                "$50k impact",
              ]}
              rows={s.data.rows.map((r) => [
                <div>
                  <b>{r.symbol}</b>
                  <small>{r.dex || "No pool"}</small>
                </div>,
                cash(r.price),
                r.reference == null ? (
                  <small>{r.issues.join(" · ") || "Unavailable"}</small>
                ) : (
                  cash(r.reference)
                ),
                fmt(r.basis_bps),
                fmt(r.market_basis_bps),
                cash(r.tvl_usd),
                cash(r.volume_usd),
                ...["1000", "10000", "50000"].map((k) => pct(r.impacts[k])),
              ])}
            />
            <p className="footnote">
              Depth is a balanced constant-product estimate for the highest-TVL
              indexed pool. Market basis uses the same token’s CoinGecko
              aggregate. Issuer basis requires an indicative xStocks quote.
            </p>
            <Sources data={s.data} />
          </>
        )}
      </section>
      <div className="split">
        <Alerts />
        <Blink />
      </div>
    </>
  );
}

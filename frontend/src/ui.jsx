import React, { useEffect, useState } from "react";
import {
  Activity,
  ArrowUpRight,
  ChevronDown,
  Database,
  Terminal,
} from "lucide-react";

export const fmt = (n, d = 2) =>
  typeof n === "number" && Number.isFinite(n)
    ? n.toLocaleString("en-US", {
        maximumFractionDigits: d,
        minimumFractionDigits: d,
      })
    : "—";
export const cash = (n) =>
  n == null ? "—" : (n < 0 ? "−" : "") + "$" + fmt(Math.abs(n));
export const pct = (n) => (n == null ? "—" : fmt(n) + "%");
export const day = (ts) =>
  new Date(ts * 1000).toISOString().slice(5, 16).replace("T", " ");
export async function api(path, options = {}) {
  const r = await fetch(path, options);
  if (r.status === 204) return null;
  const d = await r.json();
  if (!r.ok)
    throw Error(
      d.message ||
        (typeof d.detail === "string" ? d.detail : d.detail?.[0]?.msg) ||
        "Data unavailable",
    );
  return d;
}
export const post = (body, more = {}) => ({
  method: "POST",
  headers: { "Content-Type": "application/json", ...more },
  body: JSON.stringify(body),
});
export function useLoad(load, deps) {
  const [state, set] = useState({ busy: true });
  useEffect(() => {
    let active = true;
    set({ busy: true });
    load()
      .then((data) => active && set({ data }))
      .catch((e) => active && set({ error: e.message }));
    return () => {
      active = false;
    };
  }, deps);
  return state;
}
export function Status({ state }) {
  if (state.busy)
    return (
      <div role="status" className="status">
        <Activity size={16} className="pulse" /> Reading market data…
      </div>
    );
  if (state.error)
    return (
      <div role="alert" className="status error">
        <Terminal size={16} />
        {state.error}
      </div>
    );
  return null;
}
export function Credit() {
  return (
    <a
      className="credit"
      href="https://www.coingecko.com/en/api"
      target="_blank"
      rel="noreferrer"
    >
      <Database size={13} /> Data by CoinGecko API <ArrowUpRight size={12} />
    </a>
  );
}
export function Sources({ data }) {
  return data?.sources?.length ? (
    <details className="sources">
      <summary>
        <Database size={13} /> Source observations{" "}
        <span>{data.sources.length}</span>
        <ChevronDown size={14} />
      </summary>
      {data.sources.map((s, i) => (
        <div key={i}>
          <b>
            {s.provider} · {s.status}
          </b>{" "}
          {s.observed_at} <code>{s.endpoint}</code>
        </div>
      ))}
    </details>
  ) : null;
}
export function Intro({ section, title, description, children }) {
  return (
    <section className="intro">
      <div>
        <div className="eyebrow">
          <span className="line" /> {section}
        </div>
        <h1>{title}</h1>
        <p>{description}</p>
      </div>
      {children}
    </section>
  );
}
export function Table({
  heads,
  rows,
  empty = "No qualifying observations in this window.",
}) {
  return (
    <div className="tablewrap">
      <table>
        <thead>
          <tr>
            {heads.map((h) => (
              <th key={h}>{h}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((r, i) => (
            <tr key={i}>
              {r.map((c, j) => (
                <td key={j}>{c}</td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
      {!rows.length && <div className="status">{empty}</div>}
    </div>
  );
}
export function Metric({ label, value, detail, tone }) {
  return (
    <div className="metric">
      <small>{label}</small>
      <strong className={tone || ""}>{value}</strong>
      <span>{detail}</span>
    </div>
  );
}

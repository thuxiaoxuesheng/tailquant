import React, { useState, useRef, useEffect } from "react";
import { day, fmt, cash, pct } from "./ui";
const navSeries = [
  ["clmm_usd", "Concentrated LP", "#bced7b"],
  ["cp_usd", "Full-range LP", "#69c6bf"],
  ["hodl_usd", "50/50 HODL", "#9c9ebd"],
];
const ilSeries = [
  ["clmm_il_pct", "Concentrated IL", "#bced7b"],
  ["cp_il_pct", "Full-range IL", "#69c6bf"],
];
export function Chart({ curve, showIL }) {
  const series = showIL ? ilSeries : navSeries;
  const formatValue = showIL ? pct : cash;
  const [hover, setHover] = useState(null);
  const [hidden, setHidden] = useState([]);
  const visible = series.filter(([k]) => !hidden.includes(k));
  const vals = curve.flatMap((p) => visible.map(([k]) => p[k]));
  const min = Math.min(...vals),
    max = Math.max(...vals),
    pad = (max - min) * 0.1 || Math.max(max * 0.01, 1);
  const lo = showIL ? min - pad : Math.max(0, min - pad),
    hi = max + pad;
  const container = useRef(null);
  const [width, setWidth] = useState(800);
  useEffect(() => {
    const observer = new ResizeObserver(([entry]) =>
      setWidth(Math.max(250, entry.contentRect.width)),
    );
    observer.observe(container.current);
    return () => observer.disconnect();
  }, []);
  const W = width,
    H = W < 500 ? 200 : 270,
    l = W < 500 ? 51 : 70,
    r = 12,
    t = 15,
    b = 30;
  const x = (i) => l + (i * (W - l - r)) / (curve.length - 1);
  const y = (n) => t + ((hi - n) * (H - t - b)) / (hi - lo);
  const at = hover == null ? null : Math.min(hover, curve.length - 1);
  return (
    <div ref={container}>
      <div className="legend">
        {series.map(([k, n, color]) => (
          <button
            key={k}
            aria-pressed={!hidden.includes(k)}
            style={{ opacity: hidden.includes(k) ? 0.45 : 1 }}
            onClick={() => {
              if (!hidden.includes(k) && visible.length === 1) return;
              setHidden(
                hidden.includes(k)
                  ? hidden.filter((v) => v !== k)
                  : [...hidden, k],
              );
            }}
          >
            <i style={{ background: color }} />
            {n}
          </button>
        ))}
      </div>
      <svg
        className="chart"
        viewBox={`0 0 ${W} ${H}`}
        role="img"
        aria-label={
          showIL
            ? "Historical matched-inventory impermanent loss in percent"
            : "Historical portfolio values in US dollars"
        }
        onPointerMove={(e) => {
          const rect = e.currentTarget.getBoundingClientRect();
          setHover(
            Math.max(
              0,
              Math.min(
                curve.length - 1,
                Math.round(
                  ((((e.clientX - rect.left) / rect.width) * W - l) /
                    (W - l - r)) *
                    (curve.length - 1),
                ),
              ),
            ),
          );
        }}
        onPointerLeave={() => setHover(null)}
      >
        <defs>
          <linearGradient id="navFill" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stopColor="#bced7b" stopOpacity=".16" />
            <stop offset="100%" stopColor="#bced7b" stopOpacity="0" />
          </linearGradient>
        </defs>
        {Array.from({ length: 5 }, (_, i) => {
          const v = lo + ((hi - lo) * i) / 4;
          return (
            <g key={i}>
              <line
                x1={l}
                x2={W - r}
                y1={y(v)}
                y2={y(v)}
                stroke="#303938"
                strokeDasharray="3 5"
              />
              <text x={l - 9} y={y(v) + 4} textAnchor="end">
                {showIL ? fmt(v, 1) + "%" : fmt(v, v < 1 ? 2 : 0)}
              </text>
            </g>
          );
        })}
        {Array.from({ length: W < 500 ? 3 : 4 }, (_, i) => {
          const lastTick = W < 500 ? 2 : 3;
          const j = Math.round(((curve.length - 1) * i) / lastTick);
          return (
            <g key={i}>
              <line x1={x(j)} x2={x(j)} y1={t} y2={H - b} stroke="#232c2a" />
              <text
                x={x(j)}
                y={H - 5}
                textAnchor={
                  i === 0 ? "start" : i === lastTick ? "end" : "middle"
                }
              >
                {day(curve[j].ts)}
              </text>
            </g>
          );
        })}
        {[...visible].reverse().map(([k, n, color]) => {
          const pts = curve.map((v, i) => x(i) + "," + y(v[k])).join(" ");
          return (
            <g key={k}>
              {k === "clmm_usd" && (
                <polygon
                  points={`${l},${H - b} ${pts} ${W - r},${H - b}`}
                  fill="url(#navFill)"
                />
              )}
              <polyline
                points={pts}
                fill="none"
                stroke={color}
                strokeWidth={k === "clmm_usd" ? 2.8 : 1.8}
                strokeDasharray={k === "hodl_usd" ? "6 4" : undefined}
                strokeLinejoin="round"
              />
            </g>
          );
        })}
        {at !== null && (
          <g>
            <line x1={x(at)} x2={x(at)} y1={t} y2={H - b} stroke="#91a38b" />
            {visible.map(([k, n, color]) => (
              <circle
                key={k}
                cx={x(at)}
                cy={y(curve[at][k])}
                r="4"
                fill={color}
              />
            ))}
          </g>
        )}
      </svg>
      <div className="chartnote">
        {at !== null
          ? day(curve[at].ts) +
            " UTC  ·  " +
            visible
              .map(([k, n]) => n + " " + formatValue(curve[at][k]))
              .join("   /   ")
          : showIL
            ? "Matched-inventory IL (%)  /  UTC candle closes"
            : "USD NAV  /  UTC candle closes"}
      </div>
    </div>
  );
}

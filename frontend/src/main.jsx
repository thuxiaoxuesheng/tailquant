import React, { useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import {
  Activity,
  ChartCandlestick,
  GitCompareArrows,
  Landmark,
  Radio,
  Clock3,
} from "lucide-react";
import { Lab } from "./lab";
import { Funding, Comparator, Equities } from "./desks";
import { Credit } from "./ui";
import "./style.css";
const tabs = [
  ["lab", "LP backtester", ChartCandlestick, Lab],
  ["compare", "Pool comparator", GitCompareArrows, Comparator],
  ["funding", "Funding & basis", Activity, Funding],
  ["equities", "Equities & alerts", Landmark, Equities],
];
function current() {
  return tabs.find((t) => t[0] === location.hash.slice(1)) || tabs[0];
}
function App() {
  const [tab, setTab] = useState(current),
    [now, setNow] = useState(new Date());
  useEffect(() => {
    const timer = setInterval(() => setNow(new Date()), 1000),
      nav = () => setTab(current());
    window.addEventListener("hashchange", nav);
    return () => {
      clearInterval(timer);
      window.removeEventListener("hashchange", nav);
    };
  }, []);
  const View = tab[3];
  return (
    <>
      <header>
        <div className="frame mast">
          <a href="#lab" className="brand">
            <img src="/icon.svg" alt="" />
            Tail<span>Quant</span>
          </a>
          <span className="brandtype">Research terminal</span>
          <div className="headerend">
            <span className="network">
              <i />
              Solana mainnet
            </span>
            <Credit />
          </div>
        </div>
      </header>
      <nav>
        <div className="frame tabbar">
          {tabs.map(([id, label, Icon]) => (
            <a
              className={tab[0] === id ? "selected" : ""}
              aria-current={tab[0] === id ? "page" : undefined}
              key={id}
              href={"#" + id}
            >
              <Icon size={16} />
              {label}
            </a>
          ))}
        </div>
      </nav>
      <main className="frame">
        <View />
      </main>
      <footer className="frame">
        <span>
          <Radio size={14} /> TailQuant research terminal
        </span>
        <Credit />
        <time>
          <Clock3 size={13} />
          {now.toISOString().slice(11, 19)} UTC
        </time>
      </footer>
    </>
  );
}
createRoot(document.getElementById("root")).render(<App />);

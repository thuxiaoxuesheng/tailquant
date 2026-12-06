import React, { useState } from "react";
import { api, useLoad, cash, day, Status, Table } from "./ui";
export function Cohorts() {
  const list = useLoad(() => api("/api/cohorts"), []),
    [job, setJob] = useState(null);
  const report = useLoad(
    () =>
      job
        ? api("/api/cohorts/" + encodeURIComponent(job.id) + "?hours=1")
        : Promise.resolve(null),
    [job],
  );
  return (
    <section className="panel">
      <div className="panelhead">
        <div>
          <div className="eyebrow">SURVIVORSHIP CONTROL</div>
          <h2>Frozen pool cohorts</h2>
        </div>
      </div>
      <p className="footnote">
        A forward test keeps every pool observed at capture, including missing
        exit marks. Each member starts with $10,000.
      </p>
      <Status state={list} />
      {list.data && (
        <Table
          heads={["Captured UTC", "Members", "First 1h exit UTC", "Replay"]}
          rows={list.data.rows.map((r) => [
            day(r.captured),
            r.count,
            day(r.first_exit),
            <button
              className="cohortbtn"
              disabled={r.first_exit > Date.now() / 1000 || report.busy}
              onClick={() => setJob({ id: r.id })}
            >
              {r.first_exit > Date.now() / 1000
                ? "Window open"
                : "Run 1h replay"}
            </button>,
          ])}
          empty="No frozen cohort yet. Capture one with the cohort CLI in the README."
        />
      )}
      <Status state={report} />
      {report.data && (
        <>
          <p className="footnote">
            Portfolio PnL: {cash(report.data.portfolio_pnl_usd)} ·{" "}
            {report.data.members} original members
          </p>
          <Table
            heads={["Member", "Outcome", "Net PnL"]}
            rows={report.data.rows.map((r) => [
              r.name,
              r.reason || r.status,
              cash(r.pnl),
            ])}
          />
        </>
      )}
    </section>
  );
}

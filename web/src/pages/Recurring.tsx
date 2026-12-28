import { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import type { EChartsCoreOption } from "echarts/core";
import { api, type Projection, type Series } from "../api";
import { label, money, shortDate } from "../format";
import Chart, { fmtUsd, useColors, type Colors } from "../components/Chart";

const KIND_LABEL: Record<string, string> = { income: "Income", bill: "Bill", subscription: "Subscription", transfer: "Transfer", recurring: "Recurring" };
const kindColor = (c: Colors, kind: string) =>
  kind === "income" ? c.good : kind === "transfer" ? c.accent : kind === "subscription" ? c.series[3] : c.warn;

function projectionOption(p: Projection, c: Colors): EChartsCoreOption {
  const balanceOn = new Map(p.points.map((x) => [x.date, x.balance_usd]));
  const byDay = new Map<string, Projection["events"]>();
  for (const e of p.events) byDay.set(e.date, [...(byDay.get(e.date) ?? []), e]);
  const kinds = [...new Set(p.events.map((e) => e.kind))];
  return {
    tooltip: {
      trigger: "axis",
      formatter: (ps: { axisValue: string }[]) => {
        const d = ps[0].axisValue;
        const evs = byDay.get(d) ?? [];
        return `${shortDate(d)}: ${fmtUsd(balanceOn.get(d) ?? 0)}` +
          evs.map((e) => `<br/>${e.amount_usd > 0 ? "+" : ""}${fmtUsd(e.amount_usd)} ${e.merchant}${e.varies ? " (varies)" : ""}`).join("");
      },
    },
    legend: { top: 0, textStyle: { color: c.muted } },
    grid: { left: 64, right: 16, top: 40, bottom: 28 },
    xAxis: { type: "category", data: p.points.map((x) => x.date), axisLabel: { color: c.muted, formatter: (d: string) => shortDate(d) }, axisLine: { lineStyle: { color: c.line } } },
    yAxis: { type: "value", scale: true, axisLabel: { color: c.muted, formatter: (v: number) => fmtUsd(v) }, splitLine: { lineStyle: { color: c.line } } },
    series: [
      { name: "Checking balance", type: "line", step: "end", symbol: "none", data: p.points.map((x) => x.balance_usd),
        lineStyle: { color: c.text, width: 2 }, itemStyle: { color: c.text }, areaStyle: { color: c.accent, opacity: 0.06 } },
      ...kinds.map((k) => ({
        name: KIND_LABEL[k] ?? k, type: "scatter", symbolSize: 9, itemStyle: { color: kindColor(c, k) },
        data: p.points.map((x) => ((byDay.get(x.date) ?? []).some((e) => e.kind === k) ? x.balance_usd : null)),
      })),
    ],
  };
}

function Calendar({ items }: { items: { date: string; amount_usd: number; merchant: string; kind: string }[] }) {
  const start = new Date(); start.setHours(12, 0, 0, 0); start.setDate(start.getDate() - start.getDay());
  const byDay = new Map<string, typeof items>();
  for (const i of items) byDay.set(i.date, [...(byDay.get(i.date) ?? []), i]);
  const days = Array.from({ length: 35 }, (_, n) => new Date(start.getTime() + n * 864e5));
  const today = new Date().toISOString().slice(0, 10);
  return (
    <div className="cal">
      {["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"].map((d) => <div key={d} className="cal-h">{d}</div>)}
      {days.map((d) => {
        const iso = new Date(d.getTime() - d.getTimezoneOffset() * 6e4).toISOString().slice(0, 10);
        const evs = byDay.get(iso) ?? [];
        return (
          <div key={iso} className={`cal-d ${iso < today ? "past" : ""} ${iso === today ? "today" : ""}`}>
            <span className="cal-n">{d.getDate()}</span>
            {evs.slice(0, 3).map((e, n) => (
              <span key={n} className={`cal-e ${e.amount_usd > 0 ? "pos" : ""}`} title={`${e.merchant} ${money(e.amount_usd)}`}>
                {money(e.amount_usd, true)}
              </span>
            ))}
            {evs.length > 3 && <span className="sub">+{evs.length - 3}</span>}
          </div>
        );
      })}
    </div>
  );
}

export default function Recurring() {
  const c = useColors();
  const proj = useQuery({ queryKey: ["projection"], queryFn: () => api.projection(60) });
  const up = useQuery({ queryKey: ["upcoming", 35], queryFn: () => api.upcoming(35) });
  const rec = useQuery({ queryKey: ["recurring"], queryFn: api.recurring });
  const [showStopped, setShowStopped] = useState(false);
  const opt = useMemo(() => (proj.data && proj.data.points.length ? projectionOption(proj.data, c) : null), [proj.data, c]);
  const p = proj.data;
  const series = rec.data?.series ?? [];
  const active = series.filter((s) => s.active && s.kind !== "transfer");
  const stopped = series.filter((s) => !s.active);
  const monthlyOut = active.filter((s) => s.amount_usd < 0).reduce((a, s) => a + (s.cadence === "twice a month" ? 2 : s.cadence === "weekly" ? 4.33 : s.cadence === "monthly" ? 1 : s.cadence === "quarterly" ? 1 / 3 : 1 / 12) * -s.amount_usd, 0);

  const row = (s: Series) => (
    <tr key={s.id} style={{ cursor: "default", opacity: s.active ? 1 : 0.6 }}>
      <td>
        <Link to={`/transactions?q=${encodeURIComponent(s.merchant.startsWith("To ") || s.merchant.startsWith("From ") ? "" : s.merchant)}&account=${s.account_id}`} className="merchant" style={{ color: "var(--text)" }}>{s.merchant}</Link>
        <div className="sub">{s.category ? label(s.category) : "—"} · {s.account_id}</div>
      </td>
      <td><span className="pill" style={{ color: kindColor(c, s.kind) }}>{KIND_LABEL[s.kind] ?? s.kind}</span></td>
      <td className="hide-sm muted">{s.cadence}</td>
      <td className={`num ${s.amount_usd > 0 ? "pos" : ""}`}>{s.varies && <span title="Amount varies; this is the median of the last 3">~</span>}{money(s.amount_usd)}</td>
      <td className="num muted">{s.active ? shortDate(s.next_date) : `last ${shortDate(s.last_date)}`}</td>
    </tr>
  );

  return (
    <div>
      <h1>Recurring</h1>
      {p && p.start_balance != null && p.low && (
        <div className="grid" style={{ marginBottom: 16 }}>
          <div className="card"><h2>Checking today</h2><div className="kpi">{money(p.start_balance, true)}</div>
            <div className="sub">snapshot {shortDate(p.snapshot_date!)} plus everything posted since</div></div>
          <div className="card"><h2>Lowest in 60 days</h2><div className={`kpi ${p.low.balance_usd < 1000 ? "bad" : ""}`}>{money(p.low.balance_usd, true)}</div>
            <div className="sub">on {shortDate(p.low.date)}</div></div>
          <div className="card"><h2>In 60 days</h2><div className="kpi">{money(p.points[p.points.length - 1].balance_usd, true)}</div></div>
          <div className="card"><h2>Recurring costs</h2><div className="kpi">{money(monthlyOut, true)}<span className="sub"> /mo</span></div>
            <div className="sub">{active.filter((s) => s.amount_usd < 0).length} bills and subscriptions</div></div>
        </div>
      )}
      <div className="card" style={{ marginBottom: 16 }}>
        <h2>Projected checking balance, next 60 days</h2>
        {opt ? <Chart option={opt} height={300} /> : <p className="muted">{proj.error ? (proj.error as Error).message : "No checking snapshot yet."}</p>}
        <div className="legend-note">Paychecks, bills, card autopays and transfers that repeat at a steady rhythm, projected forward. Amounts marked ~ vary; the projection uses the median of the last three. Day-to-day card spending shows up when the card is paid.</div>
      </div>

      <div className="grid" style={{ gridTemplateColumns: "repeat(auto-fit, minmax(min(360px, 100%), 1fr))", marginBottom: 16 }}>
        <div className="card">
          <h2>Next 5 weeks</h2>
          <Calendar items={up.data?.items ?? []} />
        </div>
        <div className="card">
          <h2>Coming up</h2>
          <table>
            <tbody>
              {(up.data?.items ?? []).slice(0, 14).map((i, n) => (
                <tr key={n} style={{ cursor: "default" }}>
                  <td className="muted">{shortDate(i.date)}</td>
                  <td>{i.merchant}</td>
                  <td className={`num ${i.amount_usd > 0 ? "pos" : ""}`}>{i.varies ? "~" : ""}{money(i.amount_usd, true)}</td>
                </tr>
              ))}
              {up.data && !up.data.items.length && <tr><td className="muted">Nothing expected.</td></tr>}
            </tbody>
          </table>
        </div>
      </div>

      <div className="tablewrap">
        <table>
          <thead><tr><th>Detected from your history</th><th>Type</th><th className="hide-sm">How often</th><th className="num">Amount</th><th className="num">Next</th></tr></thead>
          <tbody>
            {active.map(row)}
            {showStopped && stopped.map(row)}
          </tbody>
        </table>
      </div>
      {stopped.length > 0 && (
        <button className="ghost" style={{ marginTop: 8 }} onClick={() => setShowStopped(!showStopped)}>
          {showStopped ? "Hide" : "Show"} {stopped.length} that stopped
        </button>
      )}
    </div>
  );
}

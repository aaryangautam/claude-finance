import { useMemo } from "react";
import { Link } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import type { EChartsCoreOption } from "echarts/core";
import { api, type NetWorth as NW } from "../api";
import { money, shortDate } from "../format";
import Chart, { fmtUsd, useColors, type Colors } from "../components/Chart";
import ManualAssets from "../components/ManualAssets";

const DEBT = new Set(["credit", "liability"]);

function option(nw: NW, c: Colors): EChartsCoreOption {
  const pts = nw.points;
  const firstReal = pts.findIndex((p) => !p.estimated);
  // the estimated stretch is drawn dashed; it shares its last point with the first real snapshot so the line joins
  const est = pts.map((p, i) => (p.estimated || i === firstReal ? p.net_worth_usd : null));
  const real = pts.map((p) => (p.estimated ? null : p.net_worth_usd));
  const axis = { axisLabel: { color: c.muted }, axisLine: { lineStyle: { color: c.line } } };
  return {
    tooltip: {
      trigger: "axis",
      formatter: (ps: { dataIndex: number }[]) => {
        const p = pts[ps[0].dataIndex];
        const tag = p.estimated ? (p.approximate ? " (estimated; investment accounts exclude market moves)" : " (estimated)") : "";
        return `${shortDate(p.date)}${tag}<br/>Net worth ${fmtUsd(p.net_worth_usd)}<br/>Assets ${fmtUsd(p.assets_usd)}<br/>Debts ${fmtUsd(-p.liabilities_usd)}`;
      },
    },
    legend: { top: 0, type: "scroll", textStyle: { color: c.muted } },
    grid: { left: 64, right: 16, top: 40, bottom: 28 },
    xAxis: { type: "category", data: pts.map((p) => shortDate(p.date)), ...axis },
    yAxis: { type: "value", ...axis, axisLabel: { color: c.muted, formatter: (v: number) => fmtUsd(v) }, splitLine: { lineStyle: { color: c.line } } },
    series: [
      { name: "Assets", type: "line", symbol: "none", data: pts.map((p) => p.assets_usd), lineStyle: { color: c.good, width: 1.2 }, itemStyle: { color: c.good } },
      { name: "Debts", type: "line", symbol: "none", data: pts.map((p) => p.liabilities_usd), lineStyle: { color: c.bad, width: 1.2 }, itemStyle: { color: c.bad } },
      { name: "Net worth (estimated)", type: "line", symbolSize: 5, data: est, connectNulls: false,
        lineStyle: { color: c.accent, width: 2.5, type: "dashed" }, itemStyle: { color: c.accent } },
      { name: "Net worth", type: "line", symbolSize: 7, data: real, areaStyle: { color: c.accent, opacity: 0.08 },
        lineStyle: { color: c.accent, width: 2.5 }, itemStyle: { color: c.accent } },
    ],
  };
}

export default function NetWorth() {
  const c = useColors();
  const nw = useQuery({ queryKey: ["net-worth"], queryFn: api.netWorth });
  const opt = useMemo(() => (nw.data && nw.data.points.length ? option(nw.data, c) : null), [nw.data, c]);
  if (nw.error) return <div className="error">{(nw.error as Error).message}</div>;
  if (!nw.data) return <p className="muted">Loading…</p>;
  const pts = nw.data.points;
  if (!pts.length) return <div><h1>Net worth</h1><p className="muted">No balance snapshot yet. Run a sync; the weekly job takes one every Sunday.</p></div>;
  const last = pts[pts.length - 1], first = pts[0];
  const firstReal = pts.find((p) => !p.estimated);
  const isDebt = (a: NW["accounts"][number]) => DEBT.has(a.role ?? "") || (a.role === "manual" && a.balance_usd < 0);
  const assets = nw.data.accounts.filter((a) => !isDebt(a) && Math.abs(a.balance_usd) >= 1);
  const debts = nw.data.accounts.filter(isDebt);

  const table = (title: string, rows: typeof assets) => (
    <div className="tablewrap">
      <table>
        <thead><tr><th>{title}</th><th className="num">Balance</th></tr></thead>
        <tbody>
          {rows.map((a) => (
            <tr key={a.id} style={{ cursor: "default" }}>
              <td><div className="merchant">{a.name ?? a.id}</div><div className="sub">{a.institution} · as of {shortDate(a.as_of)}</div></td>
              <td className="num">{a.role && a.role !== "manual" && !a.id.startsWith("plaid:") ? <Link to={`/transactions?account=${a.id}`}>{money(a.balance_usd)}</Link> : money(a.balance_usd)}</td>
            </tr>
          ))}
        </tbody>
        <tfoot><tr><td>Total</td><td className="num">{money(rows.reduce((s, a) => s + a.balance_usd, 0))}</td></tr></tfoot>
      </table>
    </div>
  );

  return (
    <div>
      <h1>Net worth</h1>
      <div className="grid" style={{ marginBottom: 16 }}>
        <div className="card"><h2>Today</h2><div className="kpi">{money(last.net_worth_usd, true)}</div>
          <div className={`sub ${last.net_worth_usd >= first.net_worth_usd ? "pos" : "bad"}`}>
            {last.net_worth_usd >= first.net_worth_usd ? "+" : ""}{money(last.net_worth_usd - first.net_worth_usd, true)} since {shortDate(first.date)}{first.estimated ? " (estimated)" : ""}
          </div></div>
        <div className="card"><h2>Assets</h2><div className="kpi">{money(last.assets_usd, true)}</div></div>
        <div className="card"><h2>Debts</h2><div className="kpi">{money(-last.liabilities_usd, true)}</div></div>
      </div>
      <div className="card" style={{ marginBottom: 16 }}>
        {opt && <Chart option={opt} height={340} />}
        {nw.data.estimated_from && firstReal && (
          <div className="legend-note">
            The dashed line before {shortDate(firstReal.date)} is rebuilt from your transactions, starting {shortDate(nw.data.estimated_from)}.
            Bank, card, loan and multi-currency balances are exact; investment accounts count deposits and withdrawals only, not market moves.
          </div>
        )}
      </div>
      <div className="grid" style={{ gridTemplateColumns: "repeat(auto-fit, minmax(min(320px, 100%), 1fr))" }}>
        {table("Assets", assets)}
        {table("Debts", debts)}
      </div>
      <ManualAssets />
    </div>
  );
}

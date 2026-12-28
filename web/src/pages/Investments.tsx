import { useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import type { EChartsCoreOption } from "echarts/core";
import { api, type Investments as Inv } from "../api";
import { money, shortDate } from "../format";
import Chart, { fmtUsd, useColors, type Colors } from "../components/Chart";

const pct = (x: number | null | undefined) => (x == null ? "—" : `${(x * 100).toFixed(1)}%`);

function donut(data: { name: string; value: number }[], c: Colors): EChartsCoreOption {
  return {
    tooltip: { trigger: "item", formatter: (p: { name: string; value: number; percent: number }) => `${p.name}: ${fmtUsd(p.value)} (${p.percent}%)` },
    legend: { orient: "vertical", right: 0, top: "middle", textStyle: { color: c.muted }, type: "scroll" },
    series: [{
      type: "pie", radius: ["52%", "78%"], center: ["32%", "50%"], avoidLabelOverlap: true, label: { show: false },
      itemStyle: { borderColor: c.panel, borderWidth: 2 },
      data: data.map((d, i) => ({ ...d, itemStyle: { color: c.series[i % c.series.length] } })),
    }],
  };
}

function flowsOption(d: Inv, c: Colors): EChartsCoreOption {
  const months = d.months.map((m) => m.month);
  // snapshot values land on the month they were taken; months without one stay empty
  const valueByMonth = new Map<string, number>();
  for (const v of d.values) valueByMonth.set(v.date.slice(0, 7), v.value_usd);
  const axis = { axisLabel: { color: c.muted }, axisLine: { lineStyle: { color: c.line } } };
  return {
    tooltip: { trigger: "axis", valueFormatter: (v: number) => (v == null ? "—" : fmtUsd(v)) },
    legend: { top: 0, type: "scroll", textStyle: { color: c.muted } },
    grid: { left: 64, right: 16, top: 40, bottom: 28 },
    xAxis: { type: "category", data: months, ...axis },
    yAxis: { type: "value", ...axis, axisLabel: { color: c.muted, formatter: (v: number) => fmtUsd(v) }, splitLine: { lineStyle: { color: c.line } } },
    series: [
      { name: "Deposits", type: "bar", stack: "f", barMaxWidth: 18, itemStyle: { color: c.accent }, data: d.months.map((m) => m.deposits_usd) },
      { name: "Withdrawals", type: "bar", stack: "f", barMaxWidth: 18, itemStyle: { color: c.bad }, data: d.months.map((m) => -m.withdrawals_usd) },
      { name: "Portfolio value", type: "line", symbolSize: 8, connectNulls: true, lineStyle: { color: c.good, width: 2 }, itemStyle: { color: c.good },
        data: months.map((m) => valueByMonth.get(m) ?? null) },
    ],
  };
}

function dividendsOption(d: Inv, c: Colors): EChartsCoreOption {
  const ms = d.months.slice(-12);
  return {
    tooltip: { trigger: "axis", valueFormatter: (v: number) => `$${v.toFixed(2)}` },
    grid: { left: 48, right: 8, top: 12, bottom: 24 },
    xAxis: { type: "category", data: ms.map((m) => m.month), axisLabel: { color: c.muted }, axisLine: { lineStyle: { color: c.line } } },
    yAxis: { type: "value", axisLabel: { color: c.muted, formatter: (v: number) => `$${v}` }, splitLine: { lineStyle: { color: c.line } } },
    series: [{ name: "Dividends", type: "bar", barMaxWidth: 18, itemStyle: { color: c.good }, data: ms.map((m) => m.dividends_usd) }],
  };
}

export default function Investments() {
  const c = useColors();
  const q = useQuery({ queryKey: ["investments"], queryFn: api.investments });
  const [account, setAccount] = useState("");
  const [by, setBy] = useState<"class" | "holding">("class");
  const d = q.data;
  const allocation = useMemo(() => {
    if (!d) return null;
    if (by === "class") return donut(d.classes.map((x) => ({ name: x.name, value: x.value_usd })), c);
    const top = d.holdings.slice(0, 9).map((h) => ({ name: h.ticker === "CUR:USD" ? `Cash (${h.account})` : h.ticker, value: h.value_usd }));
    const rest = d.holdings.slice(9).reduce((a, h) => a + h.value_usd, 0);
    return donut(rest > 0 ? [...top, { name: "Everything else", value: rest }] : top, c);
  }, [d, by, c]);
  const flows = useMemo(() => (d && d.months.length ? flowsOption(d, c) : null), [d, c]);
  const divs = useMemo(() => (d && d.months.length ? dividendsOption(d, c) : null), [d, c]);

  if (q.error) return <div className="error">{(q.error as Error).message}</div>;
  if (!d) return <p className="muted">Loading…</p>;
  if (!d.holdings.length) return <div><h1>Investments</h1><p className="muted">No holdings snapshot yet. The weekly snapshot job records them.</p></div>;
  const rows = d.holdings.filter((h) => !account || h.account_id === account);

  return (
    <div>
      <h1>Investments <span className="muted" style={{ fontWeight: 400, fontSize: 14 }}>as of {shortDate(d.as_of!)}</span></h1>
      <div className="grid" style={{ marginBottom: 16 }}>
        <div className="card"><h2>Total value</h2><div className="kpi">{money(d.total_usd, true)}</div>
          <div className="sub">{d.accounts.map((a) => `${a.name} ${money(a.value_usd, true)}`).join(" · ")}</div></div>
        <div className="card"><h2>Uninvested cash</h2><div className="kpi">{money(d.accounts.reduce((s, a) => s + a.cash_usd, 0), true)}</div>
          <div className="sub">sitting in the accounts, not in a position</div></div>
        <div className="card"><h2>Deposited, last 12 months</h2><div className="kpi">{money(d.deposits_12m_usd, true)}</div>
          <div className="sub">deposits minus withdrawals</div></div>
        <div className="card"><h2>Dividends, last 12 months</h2><div className="kpi">{money(d.dividends_12m_usd)}</div>
          {d.largest && <div className="sub">largest position {d.largest.ticker} at {pct(d.largest.share)}</div>}</div>
      </div>

      <div className="grid" style={{ gridTemplateColumns: "repeat(auto-fit, minmax(min(360px, 100%), 1fr))", marginBottom: 16 }}>
        <div className="card">
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
            <h2 style={{ margin: 0 }}>Allocation</h2>
            <div className="chips" style={{ margin: 0 }}>
              <button className={by === "class" ? "on" : ""} onClick={() => setBy("class")}>By type</button>
              <button className={by === "holding" ? "on" : ""} onClick={() => setBy("holding")}>By holding</button>
            </div>
          </div>
          {allocation && <Chart option={allocation} height={260} />}
        </div>
        <div className="card">
          <h2>Dividends by month</h2>
          {divs && <Chart option={divs} height={260} />}
        </div>
      </div>

      {flows && (
        <div className="card" style={{ marginBottom: 16 }}>
          <h2>Money in vs portfolio value</h2>
          <Chart option={flows} height={300} />
          <div className="legend-note">Deposits and withdrawals by month, with the portfolio's value from each weekly snapshot (those start Nov 5, 2026). There's no running total, because the accounts held money before your transaction history begins. Plaid doesn't provide per-position cost, so gains per holding aren't shown.</div>
        </div>
      )}

      <div className="filters">
        <h2 style={{ margin: 0 }}>Holdings</h2>
        <select value={account} onChange={(e) => setAccount(e.target.value)}>
          <option value="">All accounts</option>
          {d.accounts.map((a) => <option key={a.id} value={a.id}>{a.name}</option>)}
        </select>
      </div>
      <div className="tablewrap">
        <table>
          <thead><tr><th>Holding</th><th className="hide-sm">Type</th><th className="num hide-sm">Shares</th><th className="num hide-sm">Price</th><th className="num">Value</th><th className="num">Share</th></tr></thead>
          <tbody>
            {rows.map((h) => (
              <tr key={`${h.account_id}-${h.ticker}`} style={{ cursor: "default" }}>
                <td><div className="merchant">{h.ticker === "CUR:USD" ? "Cash" : h.ticker}</div><div className="sub">{h.name} · {h.account}</div></td>
                <td className="hide-sm muted">{h.asset_class}</td>
                <td className="num hide-sm">{h.ticker === "CUR:USD" ? "" : h.quantity.toLocaleString("en-US", { maximumFractionDigits: 4 })}</td>
                <td className="num hide-sm">{h.ticker === "CUR:USD" || h.price == null ? "" : money(h.price)}</td>
                <td className="num">{money(h.value_usd)}</td>
                <td className="num muted">{pct(h.share)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import type { EChartsCoreOption } from "echarts/core";
import { api, type Retirement as R, type RetirementWhatIf } from "../api";
import { money, shortDate } from "../format";
import Chart, { fmtUsd, useColors, type Colors } from "../components/Chart";
import Tip from "../components/Tip";

const TAX_LABEL: Record<string, string> = { roth: "Roth (tax-free later)", traditional: "Traditional (taxed later)", taxable: "Taxable brokerage", hsa: "HSA", cash: "Cash" };
const pct = (n: number | null | undefined, d = 0) => (n == null ? "—" : `${(n * 100).toFixed(d)}%`);

function useDebounced<T>(v: T, ms = 300): T {
  const [d, setD] = useState(v);
  useEffect(() => { const t = setTimeout(() => setD(v), ms); return () => clearTimeout(t); }, [v, ms]);
  return d;
}

function option(r: R, c: Colors): EChartsCoreOption {
  const ages = r.years!.map((y) => y.age);
  const band = r.band!;
  const axis = { axisLabel: { color: c.muted }, axisLine: { lineStyle: { color: c.line } } };
  return {
    tooltip: {
      trigger: "axis",
      formatter: (ps: { dataIndex: number }[]) => {
        const i = ps[0].dataIndex, y = r.years![i], b = band[i];
        return `Age ${y.age}<br/>Plan ${fmtUsd(y.total)}<br/>Range ${fmtUsd(b.p10)} – ${fmtUsd(b.p90)} (median ${fmtUsd(b.p50)})`
          + (y.withdrawal ? `<br/>Withdrawn ${fmtUsd(y.withdrawal)}/yr` : "") + (y.income ? `<br/>Pension & other income ${fmtUsd(y.income)}/yr` : "");
      },
    },
    legend: { top: 0, data: ["Range (10th–90th pct)", "Plan (steady returns)"], textStyle: { color: c.muted } },
    grid: { left: 72, right: 16, top: 40, bottom: 28 },
    xAxis: { type: "category", data: ages, ...axis, name: "age", nameTextStyle: { color: c.muted } },
    yAxis: { type: "value", ...axis, axisLabel: { color: c.muted, formatter: (v: number) => fmtUsd(v) }, splitLine: { lineStyle: { color: c.line } } },
    series: [
      { name: "10th pct", type: "line", stack: "band", symbol: "none", data: band.map((b) => b.p10), lineStyle: { opacity: 0 } },
      { name: "Range (10th–90th pct)", type: "line", stack: "band", symbol: "none", data: band.map((b) => b.p90 - b.p10),
        lineStyle: { opacity: 0 }, areaStyle: { color: c.accent, opacity: 0.12 }, itemStyle: { color: c.accent } },
      { name: "Plan (steady returns)", type: "line", symbol: "none", data: r.years!.map((y) => y.total), lineStyle: { color: c.accent, width: 2.5 }, itemStyle: { color: c.accent },
        markLine: {
          symbol: "none", label: { color: c.muted },
          data: [
            { yAxis: r.fi_number, name: "Target", lineStyle: { color: c.good, type: "dashed" }, label: { formatter: "target", color: c.good, position: "insideEndTop" } },
            { xAxis: String(r.retirement_age), lineStyle: { color: c.muted, type: "dotted" }, label: { formatter: "retire" } },
          ],
        } },
    ],
  };
}

function Setup({ r }: { r: R }) {
  return (
    <div className="card note" style={{ marginBottom: 16 }}>
      <b>A few numbers are missing before the projection can run.</b> Fill them in the vault note <code>Finance/Retirement Plan.md</code>
      {" "}(or tell Claude and it will update the note):
      <ul style={{ margin: "8px 0 0" }}>{r.missing.map((m) => <li key={m}>{m.replace(/\./g, " → ")}</li>)}</ul>
      {r.missing.some((m) => m.includes("manual asset")) && <div style={{ marginTop: 8 }}>Balances of plans that aren't linked (a 401k, a pension fund) go in as manual assets on the <Link to="/net-worth">Net worth</Link> page.</div>}
    </div>
  );
}

export default function Retirement() {
  const c = useColors();
  const [w, setW] = useState<RetirementWhatIf>({});
  const dw = useDebounced(w);
  const q = useQuery({ queryKey: ["retirement", dw], queryFn: () => api.retirement(dw), placeholderData: keepPreviousData });
  const opt = useMemo(() => (q.data?.ready ? option(q.data, c) : null), [q.data, c]);
  if (q.error) return <div><h1>Retirement</h1><div className="error">{(q.error as Error).message}</div></div>;
  if (!q.data) return <p className="muted">Loading…</p>;
  const r = q.data;
  const changed = Object.values(w).some((v) => v != null);

  const accountsTable = (
    <div className="tablewrap">
      <table>
        <thead><tr><th>Account</th><th className="hide-sm">Tax</th><th className="num">Balance</th><th className="num">You / mo</th><th className="num">Employer / mo</th></tr></thead>
        <tbody>
          {r.accounts.map((a) => (
            <tr key={a.id} style={{ cursor: "default" }}>
              <td><span className="merchant">{a.name}</span>
                {(a.from_age != null || a.until_age != null) && <span className="sub"> · {a.from_age != null ? `from ${a.from_age}` : ""}{a.from_age != null && a.until_age != null ? " " : ""}{a.until_age != null ? `until ${a.until_age}` : ""}</span>}
                {a.schedule.length > 1 && <div className="sub">rises with promotions: {a.schedule.map((s) => `${money(s.monthly + s.employer_monthly, true)} at ${s.from_age}`).join(" → ")} (you + match)</div>}
                {a.solve && <div className="sub">receives the extra saving the plan solves for</div>}</td>
              <td className="hide-sm muted">{TAX_LABEL[a.tax] ?? a.tax}</td>
              <td className="num">{a.balance == null ? <span className="warn">missing</span> : money(a.balance, true)}
                {a.balance_as_of && a.balance_as_of !== "note" && <div className="sub">{shortDate(a.balance_as_of)}</div>}</td>
              <td className="num">{money(a.monthly, true)}</td>
              <td className="num">{a.employer_monthly ? money(a.employer_monthly, true) : "—"}</td>
            </tr>
          ))}
        </tbody>
        <tfoot><tr><td>Total</td><td className="hide-sm" /><td className="num">{money(r.accounts.reduce((s, a) => s + (a.balance ?? 0), 0), true)}</td>
          <td className="num">{money(r.accounts.reduce((s, a) => s + a.monthly, 0), true)}</td>
          <td className="num">{money(r.accounts.reduce((s, a) => s + a.employer_monthly, 0), true)}</td></tr></tfoot>
      </table>
    </div>
  );

  if (!r.ready) return <div><h1>Retirement</h1><Setup r={r} />{accountsTable}</div>;

  const onTrack = (r.funded_pct ?? 0) >= 1;
  const byTax = Object.entries(r.contributions!.by_tax);
  const totalC = r.contributions!.total_monthly || 1;
  const target = r.target_allocation;

  return (
    <div>
      <h1>Retirement</h1>
      <div className="grid" style={{ marginBottom: 16 }}>
        <div className="card"><h2>At {r.retirement_age} you'd have</h2><div className="kpi">{money(r.at_retirement, true)}</div>
          <div className={`sub ${onTrack ? "pos" : "bad"}`}>{pct(r.funded_pct)} of the {money(r.fi_number, true)} target</div></div>
        <div className="card"><h2>Chance it lasts to {r.life_expectancy} <Tip text={`${r.runs} simulated market paths with yearly returns that vary around your assumption. Share of paths where the money never runs out.`} /></h2>
          <div className="kpi">{pct(r.success_rate)}</div><div className="sub">{r.depleted_at ? `steady-returns plan runs out at ${r.depleted_at}` : "steady-returns plan never runs out"}</div></div>
        <div className="card"><h2>{onTrack ? "Earliest you could stop" : "To retire at " + r.retirement_age}</h2>
          {onTrack
            ? <><div className="kpi">{r.earliest_age ? `age ${r.earliest_age}` : "—"}</div><div className="sub">with today's contributions</div></>
            : <><div className="kpi">+{money(r.extra_monthly_needed, true)}/mo</div>
                <div className="sub">{r.extra_from_age && r.extra_from_age > (r.age ?? 0) ? `saved from age ${r.extra_from_age}` : "more saving"}{r.extra_account ? ` into ${r.extra_account}` : ""} ({money((r.extra_monthly_needed ?? 0) * 12, true)}/yr){r.earliest_age ? `; or stop at ${r.earliest_age}` : ""}</div></>}
        </div>
      </div>

      <div className="card" style={{ marginBottom: 16 }}>
        <h2>What if <Tip text="Try changes here without editing the note. Nothing is saved; the note keeps your actual plan." /></h2>
        <div className="filters" style={{ margin: 0, gap: 16 }}>
          <label>Retire at <input type="number" min={(r.age ?? 0) + 1} max={(r.life_expectancy ?? 95) - 1} value={w.retirement_age ?? r.retirement_age}
            onChange={(e) => setW({ ...w, retirement_age: Number(e.target.value) || undefined })} /></label>
          <label>Spend / yr <input type="number" step="1000" value={w.annual_spending ?? Math.round(r.annual_spending ?? 0)}
            onChange={(e) => setW({ ...w, annual_spending: e.target.value === "" ? undefined : Number(e.target.value) })} /></label>
          <label>Extra saving / mo{r.extra_from_age && r.extra_from_age > (r.age ?? 0) ? ` from ${r.extra_from_age}` : ""} <input type="number" step="50" value={w.extra_monthly ?? 0}
            onChange={(e) => setW({ ...w, extra_monthly: Number(e.target.value) || undefined })} /></label>
          <label>Real return % <input type="number" step="0.5" value={((w.real_return ?? r.real_return ?? 0.05) * 100).toFixed(1)}
            onChange={(e) => setW({ ...w, real_return: e.target.value === "" ? undefined : Number(e.target.value) / 100 })} /></label>
          {r.incomes.some((i) => i.optional) && (
            <label style={{ display: "flex", gap: 6, alignItems: "center" }}>
              <input type="checkbox" checked={!!w.include_optional} onChange={(e) => setW({ ...w, include_optional: e.target.checked || undefined })} />
              Count {r.incomes.filter((i) => i.optional).map((i) => i.name.toLowerCase()).join(", ")}
            </label>
          )}
          {changed && <button className="ghost" onClick={() => setW({})}>Reset to plan</button>}
          {q.isFetching && <span className="muted">updating…</span>}
        </div>
        {opt && <Chart option={opt} height={340} />}
        <div className="legend-note">
          Today's dollars. Spending {money(r.annual_spending, true)}/yr{r.spending_is_default ? " (from your current budget, minus debt payments; set annual_spending in the note)" : ""};
          {" "}guaranteed income at {r.retirement_age}: {money(r.guaranteed_at_retirement, true)}/yr, so savings cover {money(r.need_from_savings, true)}/yr.
          {" "}Target = that ÷ {pct(r.withdrawal_rate, 1)} withdrawal rate. Returns {pct(r.real_return, 1)} while working, {pct(r.real_return_retired, 1)} retired, after inflation. Taxes not modeled.
        </div>
      </div>

      <div className="grid" style={{ gridTemplateColumns: "repeat(auto-fit, minmax(min(320px, 100%), 1fr))", marginBottom: 16 }}>
        <div className="card">
          <h2>Your contributions <Tip text="From the note's accounts (monthly or a Budget Schema category) plus the what-if extra. Where future withdrawals come from depends on this tax split." /></h2>
          <div className="kpi">{money(r.contributions!.total_monthly, true)}/mo</div>
          <div className="stack" style={{ margin: "10px 0" }}>
            {byTax.map(([t, v], i) => <span key={t} style={{ width: `${(v / totalC) * 100}%`, background: c.series[i % c.series.length] }} title={`${TAX_LABEL[t] ?? t}: ${money(v)}`} />)}
          </div>
          <div className="legend">
            {byTax.map(([t, v], i) => [
              <span key={t + "s"} className="sw" style={{ background: c.series[i % c.series.length] }} />,
              <span key={t + "l"}>{TAX_LABEL[t] ?? t}</span>,
              <span key={t + "v"} className="num">{money(v, true)} · {pct(v / totalC)}</span>,
            ])}
          </div>
        </div>
        <div className="card">
          <h2>Guaranteed income</h2>
          {r.incomes.length === 0 && <p className="muted">None in the note.</p>}
          {r.incomes.map((i) => (
            <div key={i.name} style={{ marginBottom: 8, opacity: i.counted ? 1 : 0.6 }}>
              <div className="merchant">{i.name}: {money(i.monthly, true)}/mo from age {i.start_age}{!i.counted && <span className="pill" style={{ marginLeft: 6 }}>not counted</span>}</div>
              {i.kind === "reserve_pension" && (
                <div className="sub">{i.vested ? `${pct(i.multiplier, 1)} × ${i.points?.toLocaleString()} points ÷ 360 × ${money(i.high3_monthly, true)} high-3 (${i.active_years} active + ${i.reserve_years} reserve years)` : "needs 20 qualifying years"}</div>
              )}
              {i.kind === "military_pension" && (
                <div className="sub">{i.vested ? `${pct(i.multiplier, 1)} × ${i.years_of_service} years × ${money(i.high3_monthly, true)} high-3` : `${i.years_of_service} years of service: no pension before 20`}</div>
              )}
            </div>
          ))}
        </div>
        <div className="card">
          <h2>Allocation <Tip text="Linked investment holdings by class (manual assets are not included: their funds aren't known). Target comes from target_allocation in the note, your own rule." /></h2>
          <table>
            <thead><tr><th>Class</th><th className="num">Now</th>{target && <th className="num">Target</th>}</tr></thead>
            <tbody>
              {r.allocation.map((a) => (
                <tr key={a.name} style={{ cursor: "default" }}>
                  <td>{a.name}</td><td className="num">{pct(a.share)}</td>
                  {target && <td className={`num ${Math.abs((a.share ?? 0) - (target[a.name] ?? 0)) > 0.05 ? "warn" : ""}`}>{pct(target[a.name] ?? 0)}</td>}
                </tr>
              ))}
            </tbody>
          </table>
          {!target && <div className="sub" style={{ marginTop: 6 }}>Add target_allocation to the note to compare against your own target.</div>}
        </div>
      </div>
      {accountsTable}
    </div>
  );
}

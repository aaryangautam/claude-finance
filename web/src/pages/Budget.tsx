import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { api, type PlanLine } from "../api";
import { label, money } from "../format";

const SECTIONS: { key: string; title: string; match: (l: PlanLine) => boolean }[] = [
  { key: "fixed", title: "Bills", match: (l) => l.group === "expenses" && l.type === "fixed" },
  { key: "variable", title: "Spending", match: (l) => l.group === "expenses" && l.type === "variable" },
  { key: "alloc", title: "Savings & investing", match: (l) => l.type === "allocation" },
];

export const thisMonth = () => new Date().toISOString().slice(0, 7);
export const shiftMonth = (m: string, n: number) => {
  const d = new Date(Number(m.slice(0, 4)), Number(m.slice(5, 7)) - 1 + n, 1);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}`;
};
export const monthEnd = (m: string) => {
  const d = new Date(Number(m.slice(0, 4)), Number(m.slice(5, 7)), 0);
  return `${m}-${String(d.getDate()).padStart(2, "0")}`;
};
const monthName = (m: string) => new Date(`${m}-15T12:00:00`).toLocaleDateString("en-US", { month: "long", year: "numeric" });

type Status = { cls: "good" | "warn" | "bad" | "idle"; text: string };

/** YNAB-style status: green on track or done, yellow heading over, red over, gray not yet. */
function status(l: PlanLine, current: boolean): Status {
  const left = l.planned_usd - l.actual_usd;
  if (l.type === "allocation") {
    return l.actual_usd >= l.planned_usd - 0.5 ? { cls: "good", text: "Done" } : { cls: "idle", text: `${money(left, true)} to go` };
  }
  // a euro bill paid through Wise lands a little off the converted plan (rate and fee): within 2% is on plan
  const tolerance = l.currency !== "USD" ? Math.max(0.5, 0.02 * l.planned_usd) : 0.5;
  if (l.actual_usd > l.planned_usd + tolerance) return { cls: "bad", text: `Over by ${money(-left, true)}` };
  if (l.type === "fixed") return l.paid ? { cls: "good", text: "Paid" } : { cls: "idle", text: "Not paid yet" };
  if (current && l.projected_usd != null && l.projected_usd > l.planned_usd + 0.5) {
    return { cls: "warn", text: `On pace for ${money(l.projected_usd, true)}` };
  }
  return { cls: "good", text: `${money(left, true)} left` };
}

function Row({ l, current, month, dayPct }: { l: PlanLine; current: boolean; month: string; dayPct: number }) {
  const st = status(l, current);
  const pct = l.planned_usd > 0 ? Math.min((l.actual_usd / l.planned_usd) * 100, 100) : l.actual_usd > 0 ? 100 : 0;
  const navigate = useNavigate();
  const link = `/transactions?category=${l.id}&preset=custom&start=${month}-01&end=${monthEnd(month)}`;
  return (
    <tr onClick={() => navigate(link)}>
      <td>
        <Link to={link} onClick={(e) => e.stopPropagation()} className="merchant" style={{ color: "var(--text)" }}>{label(l.id)}</Link>
        {l.currency !== "USD" && <div className="sub">€{l.planned_native.toLocaleString()} planned</div>}
        <div className="bar">
          <span className={`fill ${st.cls}`} style={{ width: `${pct}%` }} />
          {current && l.type === "variable" && <span className="pace" style={{ left: `${dayPct}%` }} title="Where spending should be today" />}
        </div>
      </td>
      <td className="num hide-sm">{money(l.planned_usd, true)}</td>
      <td className="num">{money(l.actual_usd, true)}{l.reimbursed_usd > 0 && <div className="sub">net of {money(l.reimbursed_usd, true)} back</div>}</td>
      <td className="num"><span className={`pill st-${st.cls}`}>{st.text}</span></td>
    </tr>
  );
}

export default function Budget() {
  const [sp, setSp] = useSearchParams();
  const month = sp.get("month") ?? thisMonth();
  const plan = useQuery({ queryKey: ["month-plan", month], queryFn: () => api.monthPlan(month) });
  const go = (n: number) => setSp({ month: shiftMonth(month, n) }, { replace: true });
  const p = plan.data;
  const dayPct = p ? (p.days_elapsed / p.days_in_month) * 100 : 0;

  return (
    <div>
      <div style={{ display: "flex", alignItems: "center", gap: 8, marginBottom: 16 }}>
        <button className="ghost" onClick={() => go(-1)} aria-label="Previous month">‹</button>
        <h1 style={{ margin: 0 }}>{monthName(month)}</h1>
        <button className="ghost" onClick={() => go(1)} aria-label="Next month" disabled={month >= thisMonth()}>›</button>
        {month !== thisMonth() && <button className="ghost" onClick={() => setSp({}, { replace: true })}>This month</button>}
      </div>
      {plan.error && <div className="error">{(plan.error as Error).message}</div>}
      {!p && !plan.error && <p className="muted">Loading…</p>}
      {p && (
        <>
          <div className="grid" style={{ marginBottom: 16 }}>
            <div className="card"><h2>Income</h2><div className="kpi">{money(p.observed_income, true)}</div>
              <div className="sub">of {money(p.planned_net_income, true)} expected</div></div>
            <div className="card"><h2>Spent</h2><div className="kpi">{money(p.totals.actual_expenses_usd + p.uncategorized_usd, true)}</div>
              <div className="sub">of {money(p.totals.planned_expenses_usd, true)} planned{p.uncategorized_usd > 0 && ` · ${money(p.uncategorized_usd, true)} uncategorized`}</div></div>
            <div className="card"><h2>Saved & invested</h2><div className="kpi">{money(p.totals.actual_allocations_usd, true)}</div>
              <div className="sub">of {money(p.totals.planned_allocations_usd, true)} planned</div></div>
          </div>
          {SECTIONS.map((s) => {
            const lines = p.lines.filter(s.match);
            if (!lines.length) return null;
            const planned = lines.reduce((a, l) => a + l.planned_usd, 0), actual = lines.reduce((a, l) => a + l.actual_usd, 0);
            return (
              <div key={s.key} className="tablewrap" style={{ marginBottom: 16 }}>
                <table className="budget">
                  <thead>
                    <tr><th>{s.title}</th><th className="num hide-sm">Planned</th><th className="num">Actual</th><th className="num">Status</th></tr>
                  </thead>
                  <tbody>
                    {lines.map((l) => <Row key={l.id} l={l} current={p.is_current} month={month} dayPct={dayPct} />)}
                  </tbody>
                  <tfoot>
                    <tr><td className="muted">Total</td><td className="num hide-sm">{money(planned, true)}</td><td className="num">{money(actual, true)}</td><td /></tr>
                  </tfoot>
                </table>
              </div>
            );
          })}
          {p.is_current && <p className="sub">The thin mark on each spending bar is where you'd be today if you spent evenly through the month.</p>}
        </>
      )}
    </div>
  );
}

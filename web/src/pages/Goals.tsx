import { Link } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { api, type GoalProjection, type Goals as G } from "../api";
import { money } from "../format";

const monthWord = (m: string | null) => (m ? new Date(`${m}-15T12:00:00`).toLocaleDateString("en-US", { month: "short", year: "numeric" }) : "—");

function status(g: GoalProjection): { cls: string; text: string } {
  if (g.status === "not_trackable") return { cls: "idle", text: "Not tracked yet" };
  if (g.status === "reached") return { cls: "good", text: "Reached" };
  if (g.status === "rate") return g.on_track ? { cls: "good", text: "On track" } : { cls: "warn", text: "Below rate" };
  if (g.on_track === false) return { cls: "bad", text: "Off track" };
  if (g.on_track) return { cls: "good", text: "On track" };
  return { cls: "idle", text: g.projected_month ? `Reached ${monthWord(g.projected_month)}` : "Not reached on this plan" };
}

function GoalCard({ g }: { g: GoalProjection }) {
  const st = status(g);
  const rate = g.status === "rate";
  const pct = g.target_amount && g.current_usd != null ? Math.max(0, Math.min((g.current_usd / g.target_amount) * 100, 100)) : 0;
  return (
    <div className="card">
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "baseline", gap: 8 }}>
        <h2 style={{ margin: 0, color: "var(--text)", fontSize: 15, textTransform: "none", letterSpacing: 0 }}>{g.title}</h2>
        <span className={`pill st-${st.cls}`}>{st.text}</span>
      </div>
      {g.status === "not_trackable" ? <p className="muted">{g.reason}</p> : (
        <>
          <div className="kpi" style={{ marginTop: 10 }}>{money(g.current_usd, true)}{rate && <span className="sub"> /mo average</span>}</div>
          <div className="sub">{rate ? `target ${money(g.target_amount, true)} a month` : `of ${money(g.target_amount, true)}`}{g.current_as_of && !rate ? ` · as of ${g.current_as_of}` : ""}</div>
          <div className="bar" style={{ maxWidth: "none", marginTop: 10 }}>
            <span className={`fill ${st.cls}`} style={{ width: `${rate ? Math.min(((g.current_usd ?? 0) / (g.target_amount || 1)) * 100, 100) : pct}%` }} />
          </div>
          <div className="legend" style={{ marginTop: 10 }}>
            <span /><span className="muted">Planned per month</span><span className="num">{money(g.monthly_flow_usd, true)}</span>
            {!rate && <><span /><span className="muted">Projected to reach</span><span className="num">{monthWord(g.projected_month)}{g.beyond_horizon ? "*" : ""}</span></>}
            {g.target_date && <><span /><span className="muted">Target date</span><span className="num">{g.target_date}</span></>}
          </div>
          {g.beyond_horizon && <div className="legend-note">* past the 12-month forecast, extrapolated at the same monthly amount.</div>}
        </>
      )}
    </div>
  );
}

function SavingsOrder({ data }: { data: G }) {
  const next = data.months.slice(0, 6);
  const accounts = [...new Set(next.flatMap((m) => Object.keys(m.moves)))];
  return (
    <div className="card" style={{ marginTop: 16 }}>
      <h2>Savings order</h2>
      <div className="steps">
        {data.waterfall.map((w, i) => (
          <div key={w.step} className="step-wrap">
            <div className="step">
              <div className="sub">Step {w.step}</div>
              <div className="merchant">{w.rule}</div>
              {w.target != null && <div className="sub">target {money(w.target, true)}{w.goal ? ` · ${w.goal}` : ""}</div>}
              {w.target == null && w.goal && <div className="sub">{w.goal}</div>}
            </div>
            {i < data.waterfall.length - 1 && <span className="arrow">→</span>}
          </div>
        ))}
      </div>
      {next.length > 0 && next.every((m) => m.surplus_usd < 0) && (
        <div className="note" style={{ marginTop: 14 }}>
          At your recent spending pace the plan runs about {money(-next[0].surplus_usd, true)} a month short, so nothing reaches
          the emergency fund or the brokerage step. <Link to="/budget">See which categories are over plan</Link>.
        </div>
      )}
      <h2 style={{ marginTop: 18 }}>Where the next 6 months' surplus goes</h2>
      <div style={{ overflowX: "auto" }}>
        <table>
          <thead><tr><th>Month</th><th className="num">Surplus</th>{accounts.map((a) => <th key={a} className="num">→ {a}</th>)}<th className="num">Left in checking</th></tr></thead>
          <tbody>
            {next.map((m) => (
              <tr key={m.month} style={{ cursor: "default" }}>
                <td>{monthWord(m.month)}</td><td className="num">{money(m.surplus_usd, true)}</td>
                {accounts.map((a) => <td key={a} className="num">{money(m.moves[a] ?? 0, true)}</td>)}
                <td className="num">{money(m.unallocated_usd, true)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="legend-note">From the Budget Schema's planned amounts, switching to your 3-month averages where you have them. Change the plan or the goals through Claude.</div>
    </div>
  );
}

export default function Goals() {
  const q = useQuery({ queryKey: ["goals"], queryFn: api.goals });
  if (q.error) return <div><h1>Goals</h1><div className="error">{(q.error as Error).message}</div></div>;
  if (!q.data) return <p className="muted">Loading…</p>;
  return (
    <div>
      <h1>Goals</h1>
      <div className="grid">{q.data.goals.map((g) => <GoalCard key={g.title} g={g} />)}</div>
      {!q.data.goals.length && <p className="muted">No active goals in the vault's Finance/Goals folder.</p>}
      <SavingsOrder data={q.data} />
    </div>
  );
}

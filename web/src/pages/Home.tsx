import { Fragment } from "react";
import { Link } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { api } from "../api";
import { label, money, shortDate } from "../format";

const monthName = (m: string) => new Date(`${m}-15T12:00:00`).toLocaleDateString("en-US", { month: "long", year: "numeric" });

export default function Home() {
  const home = useQuery({ queryKey: ["home"], queryFn: () => api.home() });
  const upcoming = useQuery({ queryKey: ["upcoming", 14], queryFn: () => api.upcoming(14) });
  const reviews = useQuery({ queryKey: ["reviews"], queryFn: api.reviews });
  const inv = useQuery({ queryKey: ["investments"], queryFn: api.investments });
  if (home.error && !home.data) return <div className="error">{(home.error as Error).message}</div>;
  if (!home.data) return <p className="muted">Loading…</p>;
  const h = home.data;
  const l = h.left;
  const parts = l ? [
    { k: "Bills", v: l.bills_usd, c: "var(--muted)" },
    { k: "Savings & investing", v: l.savings_usd, c: "var(--accent)" },
    { k: "Spent so far", v: l.spent_usd, c: "var(--warn)" },
    { k: "Left to spend", v: Math.max(l.left_usd, 0), c: "var(--good)" },
  ] : [];
  const total = l ? Math.max(l.income_usd, l.bills_usd + l.savings_usd + l.spent_usd) : 1;
  const [nw, prev] = h.net_worth;

  return (
    <div>
      <h1>{monthName(h.month)}</h1>
      {h.plan_error && <div className="note">The month plan isn't available yet: {h.plan_error}. Run a sync to fetch exchange rates.</div>}

      {l && (
        <div className="card hero" style={{ marginBottom: 16 }}>
          <div>
            <h2>Left to spend this month</h2>
            <div className={`big ${l.left_usd < 0 ? "bad" : ""}`}>{money(l.left_usd, true)}</div>
            {l.per_day_usd != null && (
              <div className="muted">{l.left_usd >= 0 ? `${money(l.per_day_usd, true)} a day for the next ${l.days_left} days` : `Over plan with ${l.days_left} days to go`}</div>
            )}
          </div>
          <div>
            <div className="stack">
              {parts.map((p) => <span key={p.k} style={{ width: `${(p.v / total) * 100}%`, background: p.c }} title={`${p.k}: ${money(p.v)}`} />)}
            </div>
            <div className="legend">
              <span /><span className="muted">Expected income</span><span className="num">{money(l.income_usd, true)}</span>
              {parts.map((p) => (
                <Fragment key={p.k}><span className="sw" style={{ background: p.c }} /><span>{p.k}</span><span className="num">{money(p.v, true)}</span></Fragment>
              ))}
            </div>
          </div>
        </div>
      )}

      <div className="grid">
        <div className="card">
          <h2><Link to="/budget" style={{ color: "inherit" }}>Budget ›</Link></h2>
          {l && l.over_plan.length ? (
            <>
              <p style={{ marginTop: 0 }}>{l.over_plan.length} {l.over_plan.length === 1 ? "category is" : "categories are"} over plan.</p>
              {l.over_plan.slice(0, 5).map((o) => (
                <div key={o.id} style={{ display: "flex", justifyContent: "space-between", padding: "3px 0" }}>
                  <Link to={`/transactions?category=${o.id}&preset=this-month&start=${h.month}-01`}>{label(o.id)}</Link>
                  <span className="num bad">+{money(o.over_usd, true)}</span>
                </div>
              ))}
            </>
          ) : <p className="muted" style={{ margin: 0 }}>Every category is within plan.</p>}
          {l && <p className="sub" style={{ marginBottom: 0 }}>Variable spending {money(l.spent_usd, true)} of {money(l.planned_variable_usd, true)} planned.</p>}
        </div>

        <div className="card">
          <h2>Review inbox</h2>
          <div style={{ fontSize: 28, fontWeight: 700 }}>{h.review_count}</div>
          <p className="muted" style={{ marginTop: 4 }}>{h.review_count ? "transactions need a category or a check" : "All caught up"}</p>
          {h.review_count > 0 && <Link to="/review"><button className="primary">Start review</button></Link>}
        </div>

        <div className="card">
          <h2><Link to="/net-worth" style={{ color: "inherit" }}>Net worth ›</Link></h2>
          {nw ? (
            <>
              <div style={{ fontSize: 28, fontWeight: 700 }}>{money(nw.net_worth_usd, true)}</div>
              {prev && <p className={nw.net_worth_usd >= prev.net_worth_usd ? "pos" : "bad"} style={{ marginTop: 4 }}>
                {nw.net_worth_usd >= prev.net_worth_usd ? "+" : ""}{money(nw.net_worth_usd - prev.net_worth_usd, true)} since {shortDate(prev.date)}
              </p>}
              <p className="sub" style={{ marginBottom: 0 }}>Assets {money(nw.assets_usd, true)} · debts {money(Math.abs(nw.liabilities_usd), true)} · as of {shortDate(nw.date)}</p>
            </>
          ) : <p className="muted">No balance snapshot yet.</p>}
        </div>

        <div className="card">
          <h2><Link to="/recurring" style={{ color: "inherit" }}>Coming up, 14 days ›</Link></h2>
          {(upcoming.data?.items ?? []).slice(0, 6).map((i, n) => (
            <div key={n} style={{ display: "flex", justifyContent: "space-between", gap: 8, padding: "3px 0" }}>
              <span><span className="muted">{shortDate(i.date)}</span> {i.merchant}</span>
              <span className={`num ${i.amount_usd > 0 ? "pos" : ""}`}>{i.varies ? "~" : ""}{money(i.amount_usd, true)}</span>
            </div>
          ))}
          {upcoming.data && !upcoming.data.items.length && <p className="muted" style={{ margin: 0 }}>Nothing expected.</p>}
        </div>

        {inv.data && inv.data.holdings.length > 0 && (
          <div className="card">
            <h2><Link to="/investments" style={{ color: "inherit" }}>Investments ›</Link></h2>
            <div style={{ fontSize: 28, fontWeight: 700 }}>{money(inv.data.total_usd, true)}</div>
            <p className="sub" style={{ marginBottom: 0 }}>
              {inv.data.classes.map((c) => `${c.name} ${Math.round((c.share ?? 0) * 100)}%`).join(" · ")}
            </p>
            <p className="sub" style={{ margin: "4px 0 0" }}>Deposited {money(inv.data.deposits_12m_usd, true)} in the last 12 months</p>
          </div>
        )}

        <div className="card">
          <h2><Link to="/reviews" style={{ color: "inherit" }}>Monthly review ›</Link></h2>
          {reviews.data?.reviews[0] ? (
            <>
              <div style={{ fontSize: 20, fontWeight: 700 }}>{monthName(reviews.data.reviews[0].month)}</div>
              <p className="muted" style={{ marginTop: 4 }}>{reviews.data.reviews[0].has_commentary ? "With Claude's commentary" : "Numbers only, no commentary yet"}</p>
              <Link to={`/reviews?month=${reviews.data.reviews[0].month}`}><button>Read it</button></Link>
            </>
          ) : <p className="muted" style={{ margin: 0 }}>No review yet. Generate one on the Reviews page.</p>}
        </div>
      </div>
    </div>
  );
}

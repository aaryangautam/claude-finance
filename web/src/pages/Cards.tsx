import { useState } from "react";
import { Link } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, type CardBenefit, type CardOffer, type CardSummary } from "../api";
import { money, shortDate } from "../format";
import Tip from "../components/Tip";

const PERIOD: Record<string, string> = {
  monthly: "monthly", quarterly: "quarterly", semiannual: "every 6 months", annual: "calendar year",
  cardmember_year: "card year", every_4_years: "every 4 years", one_time: "one time",
};

function resets(b: CardBenefit) {
  if (b.expired) return <span className="muted">expired</span>;
  if (b.period === "every_4_years") return b.available_again ? <span className="muted">again {shortDate(b.available_again)}</span> : <span className="muted">available</span>;
  if (!b.end || b.days_left == null) return null;
  const word = b.period === "one_time" ? "expires" : "resets";
  return <span className={b.remaining > 0 && b.days_left <= 14 ? "warn" : "muted"}>{word} {shortDate(b.end)} · {b.days_left}d</span>;
}

function BenefitRow({ card, b }: { card: CardSummary; b: CardBenefit }) {
  const qc = useQueryClient();
  const refresh = () => qc.invalidateQueries({ queryKey: ["cards"] });
  const mark = useMutation({ mutationFn: (amt: number) => api.markUsed(card.account_id, b.id, amt), onSuccess: refresh });
  const undo = useMutation({ mutationFn: () => api.clearUsed(card.account_id, b.id), onSuccess: refresh });
  const pct = b.amount ? Math.min((b.used / b.amount) * 100, 100) : 0;
  const cls = b.expired ? "idle" : b.remaining === 0 ? "good" : b.days_left != null && b.days_left <= 14 ? "warn" : "idle";
  return (
    <tr style={{ cursor: "default", opacity: b.expired ? 0.5 : 1 }}>
      <td>
        <span className="merchant">{b.name}</span>
        {b.enroll && <span className="pill" style={{ marginLeft: 6 }} title="Must be enrolled in the issuer's app before spending counts">enroll</span>}
        {b.verify && <span className="pill st-warn" style={{ marginLeft: 6 }} title="Amount or terms from third-party guides, not the issuer: check and correct the card note">verify</span>}
        {b.note && <Tip text={b.note} />}
        <div className="bar" style={{ maxWidth: 260 }}><span className={`fill ${cls}`} style={{ width: `${pct}%` }} /></div>
      </td>
      <td className="hide-sm muted">{PERIOD[b.period] ?? b.period}</td>
      <td className="num">{money(b.used)} <span className="muted">of {money(b.amount, true)}</span></td>
      <td className="num">{b.remaining > 0 ? <b>{money(b.remaining)}</b> : <span className="pos">used ✓</span>}</td>
      <td className="num">{resets(b)}</td>
      <td className="num">
        {!b.tracked && !b.expired && (
          b.used > 0
            ? <button className="ghost" title="Remove what you marked for this period" onClick={() => undo.mutate()}>Undo</button>
            : <button title="This credit never shows on the statement: record that you used it this period" onClick={() => {
                const v = prompt(`How much of ${b.name} did you use this period?`, String(b.remaining));
                if (v && !Number.isNaN(Number(v))) mark.mutate(Number(v));
              }}>Mark used</button>
        )}
      </td>
    </tr>
  );
}

function CardBlock({ c }: { c: CardSummary }) {
  const st = c.status;
  const util = st?.credit_limit && c.balance != null ? c.balance / st.credit_limit : null;
  // paid in full after the statement closed: nothing is due, whatever the due date says
  const paid = !!st && !!st.last_payment_date && !!st.statement_date && st.last_payment_date >= st.statement_date
    && (st.last_payment_amount ?? 0) >= (st.statement_balance ?? 0) - 1;
  const active = c.benefits.filter((b) => !b.expired);
  const fee = c.annual_fee ?? 0;
  return (
    <div className="card" style={{ marginBottom: 16 }}>
      <div style={{ display: "flex", justifyContent: "space-between", gap: 12, flexWrap: "wrap", alignItems: "baseline" }}>
        <h2 style={{ margin: 0, color: "var(--text)", fontSize: 17, textTransform: "none", letterSpacing: 0 }}>{c.name}</h2>
        <Link to={`/transactions?account=${c.account_id}`} className="sub">transactions ›</Link>
      </div>
      <div className="grid" style={{ gridTemplateColumns: "repeat(auto-fit, minmax(150px, 1fr))", gap: 10, margin: "12px 0 14px" }}>
        <div><div className="sub">Balance owed</div><div className="kpi" style={{ fontSize: 20 }}>{money(c.balance)}</div>
          {util != null && <div className="sub">{Math.round(util * 100)}% of {money(st!.credit_limit, true)} limit</div>}</div>
        <div><div className="sub">Statement <Tip text="From Plaid's card details: refreshed on each sync" /></div>
          {st?.statement_balance != null ? <>
            <div className="kpi" style={{ fontSize: 20 }}>{money(st.statement_balance)}</div>
            {paid
              ? <div className="sub pos">paid {shortDate(st.last_payment_date!)}</div>
              : <div className={`sub ${st.is_overdue ? "bad" : ""}`}>{st.due_date ? `due ${shortDate(st.due_date)}` : ""}{st.minimum_payment ? ` · min ${money(st.minimum_payment)}` : ""}</div>}
          </> : <div className="sub">after the next sync</div>}</div>
        <div><div className="sub">Spent this month</div><div className="kpi" style={{ fontSize: 20 }}>{money(c.spend_month, true)}</div>
          <div className="sub">{money(c.spend_ytd, true)} this year</div></div>
        <div><div className="sub">Credits used this year <Tip text="Statement credits matched this calendar year, plus anything you marked used, against the annual fee" /></div>
          <div className="kpi" style={{ fontSize: 20 }}>{money(c.credits_ytd, true)}</div>
          {fee > 0 && <div className={`sub ${c.credits_ytd >= fee ? "pos" : ""}`}>{c.credits_ytd >= fee ? "fee covered" : `of ${money(fee, true)} annual fee`}</div>}</div>
      </div>
      {c.has_catalog ? (
        <>
          <div className="sub" style={{ marginBottom: 6 }}>{money(c.available_now)} of credits still available in the current periods</div>
          <div style={{ overflowX: "auto" }}>
            <table>
              <thead><tr><th>Credit</th><th className="hide-sm">Period</th><th className="num">Used</th><th className="num">Left</th><th className="num">Window</th><th /></tr></thead>
              <tbody>{active.concat(c.benefits.filter((b) => b.expired)).map((b) => <BenefitRow key={b.id} card={c} b={b} />)}</tbody>
            </table>
          </div>
        </>
      ) : (
        <p className="note" style={{ margin: 0 }}>No benefits note for this card yet. Ask Claude to add one (it creates <code>Finance/Cards/{c.name}.md</code> with the card's current credits).</p>
      )}
    </div>
  );
}

function Offers({ offers, cards }: { offers: CardOffer[]; cards: CardSummary[] }) {
  const qc = useQueryClient();
  const refresh = () => qc.invalidateQueries({ queryKey: ["cards"] });
  const add = useMutation({ mutationFn: api.addOffer, onSuccess: () => { refresh(); setForm(blank); } });
  const upd = useMutation({ mutationFn: ({ id, o }: { id: number; o: Partial<CardOffer> }) => api.updateOffer(id, o), onSuccess: refresh });
  const del = useMutation({ mutationFn: api.deleteOffer, onSuccess: refresh });
  const blank = { account_id: cards[0]?.account_id ?? "", merchant: "", description: "", spend_min: "", reward_usd: "", expires: "" };
  const [form, setForm] = useState(blank);
  const [showDone, setShowDone] = useState(false);
  const name = (id: string) => cards.find((c) => c.account_id === id)?.name ?? id;
  const visible = offers.filter((o) => showDone || o.status === "active");
  const submit = (e: React.FormEvent) => {
    e.preventDefault();
    add.mutate({
      account_id: form.account_id, merchant: form.merchant, description: form.description || null,
      spend_min: form.spend_min ? Number(form.spend_min) : null, reward_usd: form.reward_usd ? Number(form.reward_usd) : null,
      expires: form.expires || null,
    });
  };
  return (
    <div className="card">
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "baseline" }}>
        <h2 style={{ margin: 0 }}>Card offers <Tip text="Card-linked merchant offers: add them here after you enroll. Spend at the merchant on that card after the day you add it counts toward the offer." /></h2>
        <label className="sub"><input type="checkbox" checked={showDone} onChange={(e) => setShowDone(e.target.checked)} /> show done and expired</label>
      </div>
      <form onSubmit={submit} className="filters" style={{ marginTop: 10 }}>
        <select value={form.account_id} onChange={(e) => setForm({ ...form, account_id: e.target.value })}>
          {cards.map((c) => <option key={c.account_id} value={c.account_id}>{c.name}</option>)}
        </select>
        <input placeholder="Merchant (as on the statement)" value={form.merchant} onChange={(e) => setForm({ ...form, merchant: e.target.value })} required />
        <input placeholder="Deal, e.g. Spend $50, get $10" value={form.description} onChange={(e) => setForm({ ...form, description: e.target.value })} />
        <input type="number" placeholder="Spend $" value={form.spend_min} onChange={(e) => setForm({ ...form, spend_min: e.target.value })} />
        <input type="number" placeholder="Get $" value={form.reward_usd} onChange={(e) => setForm({ ...form, reward_usd: e.target.value })} />
        <input type="date" value={form.expires} onChange={(e) => setForm({ ...form, expires: e.target.value })} title="Expiration date" />
        <button className="primary" disabled={add.isPending || !form.merchant}>Add offer</button>
      </form>
      {add.error && <div className="error">{(add.error as Error).message}</div>}
      <table>
        <thead><tr><th>Offer</th><th className="hide-sm">Card</th><th className="num">Progress</th><th className="num">Expires</th><th /></tr></thead>
        <tbody>
          {visible.map((o) => (
            <tr key={o.id} style={{ cursor: "default", opacity: o.status === "active" ? 1 : 0.55 }}>
              <td><div className="merchant">{o.merchant}</div><div className="sub">{o.description}{o.reward_usd ? ` · worth ${money(o.reward_usd, true)}` : ""}</div></td>
              <td className="hide-sm muted">{name(o.account_id)}</td>
              <td className="num">{o.spend_min ? <>{money(o.spent_usd, true)} <span className="muted">of {money(o.spend_min, true)}</span>{o.met && <span className="pos"> ✓</span>}</> : money(o.spent_usd, true)}</td>
              <td className="num">{o.expires ? <span className={o.days_left != null && o.days_left <= 14 && o.status === "active" ? "warn" : "muted"}>{shortDate(o.expires)}{o.days_left != null && o.days_left >= 0 ? ` · ${o.days_left}d` : ""}</span> : "—"}</td>
              <td className="num" style={{ whiteSpace: "nowrap" }}>
                {o.status === "active"
                  ? <button className="ghost" title="You've used it (or the credit posted)" onClick={() => upd.mutate({ id: o.id, o: { status: "done" } })}>Done</button>
                  : <button className="ghost" onClick={() => upd.mutate({ id: o.id, o: { status: "active" } })}>Reopen</button>}
                <button className="ghost" title="Delete" onClick={() => confirm("Delete this offer?") && del.mutate(o.id)}>✕</button>
              </td>
            </tr>
          ))}
          {!visible.length && <tr><td colSpan={5} className="muted">No offers yet. Add the ones you've enrolled in on your cards.</td></tr>}
        </tbody>
      </table>
    </div>
  );
}

export default function Cards() {
  const q = useQuery({ queryKey: ["cards"], queryFn: api.cards });
  if (q.error) return <div><h1>Cards</h1><div className="error">{(q.error as Error).message}</div></div>;
  if (!q.data) return <p className="muted">Loading…</p>;
  const d = q.data;
  const left = d.cards.reduce((s, c) => s + c.available_now, 0);
  const fees = d.cards.reduce((s, c) => s + (c.annual_fee ?? 0), 0);
  return (
    <div>
      <h1>Cards</h1>
      <div className="grid" style={{ marginBottom: 16 }}>
        <div className="card"><h2>Credits available now</h2><div className="kpi">{money(left, true)}</div>
          <div className="sub">across {d.cards.filter((c) => c.has_catalog).length} cards, in their current periods</div></div>
        <div className="card"><h2>Owed on cards</h2><div className="kpi">{money(d.cards.reduce((s, c) => s + (c.balance ?? 0), 0), true)}</div></div>
        <div className="card"><h2>Credits used this year</h2><div className="kpi">{money(d.cards.reduce((s, c) => s + c.credits_ytd, 0), true)}</div>
          <div className="sub">{fees > 0 ? `vs ${money(fees, true)} in annual fees` : "no annual fees, all value"}</div></div>
      </div>
      {d.alerts.length > 0 && (
        <div className="card note" style={{ marginBottom: 16 }}>
          <h2 style={{ color: "inherit" }}>Use before it expires</h2>
          {d.alerts.map((a) => (
            <div key={`${a.kind}-${a.account_id}-${a.id}`} style={{ display: "flex", justifyContent: "space-between", gap: 8, padding: "2px 0" }}>
              <span><b>{a.name}</b> <span className="muted">· {a.card}</span></span>
              <span className="num">{a.remaining != null ? money(a.remaining) : ""} · {a.days_left === 0 ? "today" : `${a.days_left}d`}</span>
            </div>
          ))}
        </div>
      )}
      {d.cards.map((c) => <CardBlock key={c.account_id} c={c} />)}
      <Offers offers={d.offers} cards={d.cards} />
    </div>
  );
}

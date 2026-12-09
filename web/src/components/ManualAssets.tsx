import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../api";
import { money, shortDate } from "../format";
import Tip from "./Tip";

const KIND_LABEL: Record<string, string> = {
  vehicle: "Vehicle", real_estate: "Real estate", retirement: "Retirement (e.g. 401k)", cash: "Cash", collectible: "Collectible", other: "Other", loan: "Loan / debt",
};

/** Things no bank feed reports: a car, property, an employer plan that isn't linked. Values are dated; net worth uses the one current on each date. */
export default function ManualAssets() {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["assets"], queryFn: api.assets });
  const refresh = () => { qc.invalidateQueries({ queryKey: ["assets"] }); qc.invalidateQueries({ queryKey: ["net-worth"] }); qc.invalidateQueries({ queryKey: ["retirement"] }); };
  const [form, setForm] = useState({ name: "", kind: "vehicle", value: "", currency: "USD", note: "" });
  const [err, setErr] = useState<string | null>(null);
  const add = useMutation({
    mutationFn: () => api.addAsset({ name: form.name, kind: form.kind, value: Number(form.value), currency: form.currency, note: form.note || undefined }),
    onSuccess: () => { setForm({ name: "", kind: form.kind, value: "", currency: "USD", note: "" }); setErr(null); refresh(); },
    onError: (e) => setErr((e as Error).message),
  });
  const setValue = useMutation({ mutationFn: ({ id, v }: { id: string; v: number }) => api.setAssetValue(id, v), onSuccess: refresh,
    onError: (e) => setErr((e as Error).message) });
  const archive = useMutation({ mutationFn: (id: string) => api.updateAsset(id, { archived: true }), onSuccess: refresh });
  const canAdd = form.name.trim() && form.value !== "" && Number(form.value) >= 0;

  return (
    <div className="card" style={{ marginTop: 16 }}>
      <h2>Manual assets & debts <Tip text="For things no bank feed reports: car, property, an unlinked 401(k) or pension plan, collectibles, a private loan. Update the value whenever it changes; net worth uses the value current on each date." /></h2>
      {q.data && q.data.assets.length > 0 && (
        <table style={{ marginBottom: 12 }}>
          <thead><tr><th>Name</th><th className="hide-sm">Kind</th><th className="num">Value</th><th className="num">As of</th><th /></tr></thead>
          <tbody>
            {q.data.assets.map((a) => (
              <tr key={a.id} style={{ cursor: "default" }}>
                <td><span className="merchant">{a.name}</span> <span className="sub">id {a.id}</span>{a.note && <Tip text={a.note} />}</td>
                <td className="hide-sm muted">{KIND_LABEL[a.kind] ?? a.kind}{a.is_liability ? " · debt" : ""}</td>
                <td className="num">{a.currency !== "USD" && a.value_native != null ? <span className="muted">{a.value_native.toLocaleString()} {a.currency} · </span> : null}{money(a.balance_usd)}</td>
                <td className="num muted">{a.as_of ? shortDate(a.as_of) : "—"}</td>
                <td className="num">
                  <button onClick={() => {
                    const v = prompt(`New value of ${a.name} today (${a.currency}${a.is_liability ? ", amount owed" : ""})`, String(a.value_native ?? ""));
                    if (v != null && v.trim() !== "" && !Number.isNaN(Number(v))) setValue.mutate({ id: a.id, v: Number(v) });
                  }}>Update value</button>
                  <button className="ghost" title="Hide it from net worth (history is kept)" onClick={() => { if (confirm(`Remove ${a.name} from net worth?`)) archive.mutate(a.id); }}>✕</button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      <form className="filters" style={{ margin: 0 }} onSubmit={(e) => { e.preventDefault(); if (canAdd) add.mutate(); }}>
        <input placeholder="Name (e.g. Car, 401k Roth)" value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} />
        <select value={form.kind} onChange={(e) => setForm({ ...form, kind: e.target.value })}>
          {(q.data?.kinds ?? Object.keys(KIND_LABEL)).map((k) => <option key={k} value={k}>{KIND_LABEL[k] ?? k}</option>)}
        </select>
        <input type="number" min="0" step="0.01" placeholder="Value" value={form.value} onChange={(e) => setForm({ ...form, value: e.target.value })} />
        <select value={form.currency} onChange={(e) => setForm({ ...form, currency: e.target.value })}><option>USD</option><option>EUR</option></select>
        <input placeholder="Note (optional)" value={form.note} onChange={(e) => setForm({ ...form, note: e.target.value })} />
        <button className="primary" disabled={!canAdd || add.isPending}>Add</button>
      </form>
      <div className="sub" style={{ marginTop: 6 }}>To use an entry on the Retirement tab, reference it in <code>Retirement Plan.md</code> as <b>manual:&lt;id&gt;</b> (the id is the name in lowercase with underscores, e.g. manual:401k_roth).</div>
      {err && <div className="error" style={{ marginTop: 8 }}>{err}</div>}
    </div>
  );
}

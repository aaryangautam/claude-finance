import { useEffect, useMemo, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { api, type Txn } from "../api";
import { useMeta } from "../hooks";
import { isoDate, label, money } from "../format";
import TxnTable from "../components/TxnTable";
import TxnEditor from "../components/TxnEditor";

const PAGE = 100;

function presetRange(p: string): [string, string] | null {
  const now = new Date(), y = now.getFullYear(), m = now.getMonth();
  if (p === "this-month") return [isoDate(new Date(y, m, 1)), isoDate(new Date(y, m + 1, 0))];
  if (p === "last-month") return [isoDate(new Date(y, m - 1, 1)), isoDate(new Date(y, m, 0))];
  if (p === "90d") return [isoDate(new Date(Date.now() - 89 * 864e5)), isoDate(now)];
  if (p === "ytd") return [isoDate(new Date(y, 0, 1)), isoDate(now)];
  return null;
}

/** Every filter lives in the URL, so any chart, card or category elsewhere can link straight to a filtered view. */
export default function Transactions() {
  const meta = useMeta();
  const [sp, setSp] = useSearchParams();
  const [selected, setSelected] = useState<Txn | null>(null);
  const [q, setQ] = useState(sp.get("q") ?? "");

  const set = (changes: Record<string, string | null>) => {
    const next = new URLSearchParams(sp);
    for (const [k, v] of Object.entries(changes)) { if (v === null || v === "") next.delete(k); else next.set(k, v); }
    if (!("page" in changes)) next.delete("page");
    setSp(next, { replace: true });
  };
  useEffect(() => { const t = setTimeout(() => { if ((sp.get("q") ?? "") !== q) set({ q }); }, 250); return () => clearTimeout(t); }, [q]); // eslint-disable-line

  const page = Number(sp.get("page") ?? 0);
  const sort = sp.get("sort") ?? "date";
  const desc = sp.get("desc") !== "false";
  const params = useMemo(() => {
    const p = new URLSearchParams(sp);
    p.delete("page"); p.delete("preset");
    p.set("limit", String(PAGE)); p.set("offset", String(page * PAGE));
    return p;
  }, [sp, page]);
  const data = useQuery({ queryKey: ["transactions", params.toString()], queryFn: () => api.transactions(params), placeholderData: keepPreviousData });

  // keep the open editor in step with the refreshed row after a save
  useEffect(() => {
    if (selected && data.data) { const fresh = data.data.rows.find((r) => r.id === selected.id); if (fresh) setSelected(fresh); }
  }, [data.data]); // eslint-disable-line

  const preset = sp.get("preset") ?? (sp.get("start") || sp.get("end") ? "custom" : "all");
  const pages = data.data ? Math.ceil(data.data.total / PAGE) : 0;

  return (
    <div>
      <h1>Transactions</h1>
      <div className="filters">
        <input type="search" placeholder="Search merchant or note" value={q} onChange={(e) => setQ(e.target.value)} />
        <select value={preset} onChange={(e) => {
          const r = presetRange(e.target.value);
          set({ preset: e.target.value === "all" ? null : e.target.value, start: r?.[0] ?? (e.target.value === "custom" ? sp.get("start") : null), end: r?.[1] ?? (e.target.value === "custom" ? sp.get("end") : null) });
        }}>
          <option value="all">All dates</option><option value="this-month">This month</option><option value="last-month">Last month</option>
          <option value="90d">Last 90 days</option><option value="ytd">This year</option><option value="custom">Custom…</option>
        </select>
        {preset === "custom" && (<>
          <input type="date" value={sp.get("start") ?? ""} onChange={(e) => set({ start: e.target.value, preset: "custom" })} />
          <input type="date" value={sp.get("end") ?? ""} onChange={(e) => set({ end: e.target.value, preset: "custom" })} />
        </>)}
        <select value={sp.get("account") ?? ""} onChange={(e) => set({ account: e.target.value })}>
          <option value="">All accounts</option>
          {meta.data?.accounts.map((a) => <option key={a.id} value={a.id}>{a.institution} · {a.name ?? a.id}</option>)}
        </select>
        <select value={sp.get("category") ?? ""} onChange={(e) => set({ category: e.target.value })}>
          <option value="">All categories</option><option value="uncategorized">Uncategorized</option>
          {meta.data?.categories.map((c) => <option key={c.id} value={c.id}>{label(c.id)}</option>)}
        </select>
        <select value={sp.get("direction") ?? ""} onChange={(e) => set({ direction: e.target.value })}>
          <option value="">In and out</option><option value="out">Money out</option><option value="in">Money in</option>
        </select>
        <input type="number" placeholder="Min $" value={sp.get("min") ?? ""} onChange={(e) => set({ min: e.target.value })} />
        <input type="number" placeholder="Max $" value={sp.get("max") ?? ""} onChange={(e) => set({ max: e.target.value })} />
        <label className="muted" style={{ display: "flex", gap: 4, alignItems: "center" }}>
          <input type="checkbox" checked={sp.get("transfers") === "true"} onChange={(e) => set({ transfers: e.target.checked ? "true" : null })} /> Show transfers
        </label>
        {[...sp.keys()].length > 0 && <button className="ghost" onClick={() => { setQ(""); setSp(new URLSearchParams(), { replace: true }); }}>Clear</button>}
      </div>

      {data.error && <div className="error">{(data.error as Error).message}</div>}
      <div className={selected && meta.data ? "layout-split" : ""}>
        <div>
          {data.data && (
            <div className="pager">
              <span className="muted">{data.data.total.toLocaleString()} transactions · out {money(data.data.out_usd)} · in {money(data.data.in_usd)}</span>
              {pages > 1 && (
                <span>
                  <button disabled={page === 0} onClick={() => set({ page: String(page - 1) })}>‹</button>{" "}
                  <span className="muted">{page + 1} / {pages}</span>{" "}
                  <button disabled={page + 1 >= pages} onClick={() => set({ page: String(page + 1) })}>›</button>
                </span>
              )}
            </div>
          )}
          <TxnTable rows={data.data?.rows ?? []} sort={sort} desc={desc} selected={selected?.id}
            onSort={(k) => set({ sort: k, desc: k === sort ? String(!desc) : "true" })}
            onSelect={(t) => setSelected(selected?.id === t.id ? null : t)} />
        </div>
        {selected && meta.data && (
          <div>
            <TxnEditor txn={selected} meta={meta.data} />
            <button className="ghost" style={{ marginTop: 8 }} onClick={() => setSelected(null)}>Close</button>
          </div>
        )}
      </div>
    </div>
  );
}

import { useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { api } from "../api";
import { useEditTxn, useMeta } from "../hooks";
import { label, money, shortDate } from "../format";
import TxnEditor, { isGuess, SAVE_KEYS } from "../components/TxnEditor";
import { CategoryPill } from "../components/TxnTable";
import Tip from "../components/Tip";

const params = new URLSearchParams({ review: "true", limit: "200", sort: "amount", desc: "false" });

/** The review inbox: the same transactions and editor, filtered to what needs a look, one item at a time. */
export default function Review() {
  const meta = useMeta();
  const list = useQuery({ queryKey: ["transactions", "review", params.toString()], queryFn: () => api.transactions(params) });
  const edit = useEditTxn();
  const [i, setI] = useState(0);
  const dirty = useRef(false);
  const rows = list.data?.rows ?? [];
  const cur = rows[Math.min(i, rows.length - 1)];
  useEffect(() => { if (i >= rows.length && rows.length) setI(rows.length - 1); }, [rows.length, i]);

  /** Move to another item, asking first if the current one has unsaved edits. */
  const go = (next: number) => {
    if (next === i) return;
    if (dirty.current && !confirm("You have unsaved changes on this item. Discard them?")) return;
    dirty.current = false;
    setI(Math.max(0, Math.min(next, rows.length - 1)));
  };
  const accept = () => {
    if (cur && isGuess(cur) && cur.category && !dirty.current) edit.mutate({ id: cur.id, body: { category: cur.category, scope: "merchant" } });
  };

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.target as HTMLElement).closest("input, textarea, select")) return;
      if (e.key === "j" || e.key === "ArrowDown") { e.preventDefault(); go(i + 1); }
      else if (e.key === "k" || e.key === "ArrowUp") { e.preventDefault(); go(i - 1); }
      else if (e.key === "/") { e.preventDefault(); document.getElementById("cat-search")?.focus(); }
      else if (e.key === "a") { e.preventDefault(); accept(); }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  });

  if (list.isLoading || !meta.data) return <p className="muted">Loading…</p>;
  if (!rows.length) return (
    <div><h1>Review</h1><div className="card">Nothing to review. New merchants show up here after each sync. <Link to="/transactions">Browse transactions</Link></div></div>
  );

  return (
    <div>
      <h1>Review <span className="muted" style={{ fontWeight: 400, fontSize: 15 }}>{list.data?.total} to go</span></h1>
      <p className="muted" style={{ marginTop: -8 }}>
        <kbd>j</kbd>/<kbd>k</kbd> move · <kbd>/</kbd> search categories · pick one, add a subcategory or note if you like, then <kbd>{SAVE_KEYS}</kbd> to save ·{" "}
        <kbd>a</kbd> confirm the guess as is
        <Tip text="Saved items leave this list and the next one opens. Nothing saves until you press Save, so you can add a subcategory and note first." />
      </p>
      <div className="layout-split">
        <div className="tablewrap">
          <table>
            <tbody>
              {rows.map((t, n) => (
                <tr key={t.id} className={t.id === cur?.id ? "selected" : ""} onClick={() => go(n)}>
                  <td className="muted">{shortDate(t.date)}</td>
                  <td><div className="merchant">{t.merchant_norm || t.merchant_raw}</div><div className="sub">{t.review_reason ?? (isGuess(t) ? "Low-confidence guess" : "No category yet")}</div></td>
                  <td><CategoryPill t={t} /></td>
                  <td className={`num ${(t.amount_usd ?? 0) > 0 ? "pos" : ""}`}>{money(t.amount_usd)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        {cur && (
          <div>
            <TxnEditor key={cur.id} txn={cur} meta={meta.data}
              onDirtyChange={(d) => { dirty.current = d; }}
              onSaved={() => { dirty.current = false; (document.activeElement as HTMLElement | null)?.blur(); }} />
            {isGuess(cur) && cur.category && (
              <button style={{ marginTop: 8 }} disabled={edit.isPending} onClick={accept}
                title="Saves the guessed category as a rule for this merchant, with no subcategory or note">
                Looks right: {label(cur.category)} <kbd>a</kbd>
              </button>
            )}
          </div>
        )}
      </div>
    </div>
  );
}

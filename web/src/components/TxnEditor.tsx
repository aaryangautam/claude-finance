import { useEffect, useRef, useState } from "react";
import type { Meta, Txn } from "../api";
import { useEditTxn } from "../hooks";
import { label, money, shortDate } from "../format";
import CategoryPicker from "./CategoryPicker";
import Tip from "./Tip";

export const isGuess = (t: Txn) => t.category_source === "llm" || t.category_source === "plaid";

const isMac = typeof navigator !== "undefined" && /Mac/.test(navigator.platform);
export const SAVE_KEYS = isMac ? "⌘↵" : "Ctrl+Enter";

/** The one transaction editor, used on the Transactions page and in the review inbox. Picking a category only
 *  selects it: nothing is saved until Save (or ⌘/Ctrl+Enter), so a subcategory and note can go in with it. */
export default function TxnEditor({ txn, meta, autoFocus, onSaved, onDirtyChange }: {
  txn: Txn; meta: Meta; autoFocus?: boolean; onSaved?: () => void; onDirtyChange?: (dirty: boolean) => void;
}) {
  const edit = useEditTxn();
  const perTxn = meta.accounts.some((a) => a.id === txn.account_id && a.role === "p2p") || meta.per_transaction_patterns.some((p) => (txn.merchant_raw ?? "").toUpperCase().includes(p));
  const [category, setCategory] = useState<string | null>(txn.category);
  const [sub, setSub] = useState(txn.subcategory ?? "");
  const [note, setNote] = useState(txn.note ?? "");
  const [scope, setScope] = useState<"txn" | "merchant">(perTxn ? "txn" : "merchant");
  const [saved, setSaved] = useState(false);
  const root = useRef<HTMLDivElement>(null);

  useEffect(() => {
    setCategory(txn.category); setSub(txn.subcategory ?? ""); setNote(txn.note ?? "");
    setScope(perTxn ? "txn" : "merchant"); setSaved(false);
  }, [txn.id]); // eslint-disable-line react-hooks/exhaustive-deps

  const catChanged = category !== txn.category || sub !== (txn.subcategory ?? "");
  const noteChanged = note !== (txn.note ?? "");
  const dirty = catChanged || noteChanged;
  const accepting = !catChanged && isGuess(txn) && !!category;  // saving an unchanged guess confirms it
  useEffect(() => { onDirtyChange?.(dirty); }, [dirty]); // eslint-disable-line react-hooks/exhaustive-deps

  const save = () => {
    const body: Record<string, unknown> = {};
    if (category && (catChanged || accepting || !txn.category_source)) Object.assign(body, { category, subcategory: sub.trim() || null, scope });
    if (noteChanged) body.note = note;
    if (!Object.keys(body).length) return;
    edit.mutate({ id: txn.id, body }, {
      onSuccess: () => { setSaved(true); onDirtyChange?.(false); onSaved?.(); },
    });
  };
  const transfer = () => {
    if (confirm("Mark as a move between your own accounts? It will be hidden from spending and income.")) {
      edit.mutate({ id: txn.id, body: { transfer: true } }, { onSuccess: () => { onDirtyChange?.(false); onSaved?.(); } });
    }
  };
  const onKey = (e: React.KeyboardEvent) => {
    if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) { e.preventDefault(); save(); }
  };

  const amt = txn.amount_usd ?? txn.amount_native;
  const canSave = !!category && (dirty || accepting) && !edit.isPending;
  return (
    <div className="card editor" ref={root} onKeyDown={onKey}>
      <div>
        <div className="merchant" style={{ fontSize: 16 }}>{txn.merchant_norm || txn.merchant_raw}</div>
        <div className="sub" title="The description exactly as the bank sent it">{txn.merchant_raw}</div>
        <div className="row" style={{ marginTop: 6, justifyContent: "space-between" }}>
          <span className="muted">{shortDate(txn.date)} · {txn.institution} {txn.account_name ?? txn.account_id}</span>
          <strong className={amt > 0 ? "pos" : ""}>{money(amt)}{txn.currency !== "USD" && <span className="sub"> ({txn.amount_native} {txn.currency})</span>}</strong>
        </div>
        {txn.review_reason && <div className="note" style={{ marginTop: 8 }}>{txn.review_reason}</div>}
        {isGuess(txn) && txn.category && (
          <div className="sub" style={{ marginTop: 6 }}>
            {txn.category_source === "plaid" ? "Plaid" : "Claude"} guessed <b>{label(txn.category)}</b> ({Math.round((txn.category_confidence ?? 0) * 100)}% sure)
            <Tip text="Guesses under 80% sure wait here for you. Saving without changing the category confirms the guess." />
          </div>
        )}
      </div>

      <div>
        <label htmlFor="cat-search">
          Category {category && <b style={{ color: "var(--text)" }}>· {label(category)}</b>}
          <Tip text="Where this counts in your budget. Type to filter, use the arrow keys, Enter to select. Selecting doesn't save." />
        </label>
        <CategoryPicker inputId="cat-search" categories={meta.categories} value={category} autoFocus={autoFocus} onPick={setCategory} />
      </div>

      <div className="scope">
        {perTxn ? (
          <span className="sub">Zelle, Venmo and similar payments are categorized one at a time. <Tip text="The same person can be paid for different things, so no rule is saved for them." /></span>
        ) : (
          <>
            <label><input type="radio" checked={scope === "merchant"} onChange={() => setScope("merchant")} /> Every time from {txn.merchant_norm}
              <Tip text="Saves a permanent rule: every past and future transaction from this merchant gets this category and subcategory." /></label>
            <label><input type="radio" checked={scope === "txn"} onChange={() => setScope("txn")} /> Just this one
              <Tip text="Changes only this transaction. A later rule for the merchant won't overwrite it." /></label>
          </>
        )}
      </div>

      <div>
        <label htmlFor="sub">Subcategory <Tip text="Optional finer label within the category, like 'airbnb' or 'speakers'. Shows when you hover a category in the table." /></label>
        <input id="sub" value={sub} onChange={(e) => setSub(e.target.value)} placeholder="optional" style={{ width: "100%" }} />
      </div>
      <div>
        <label htmlFor="note">Note <Tip text="Free text for your own reference. Searchable from the Transactions page." /></label>
        <textarea id="note" rows={2} value={note} onChange={(e) => setNote(e.target.value)} style={{ width: "100%" }} />
      </div>

      {edit.error && <div className="error">{(edit.error as Error).message}</div>}
      <div className="row" style={{ alignItems: "center" }}>
        <button className="primary" disabled={!canSave} onClick={save} title={`Save category, subcategory and note (${SAVE_KEYS})`}>
          {edit.isPending ? "Saving…" : accepting && !noteChanged ? "Confirm guess" : "Save"} <kbd style={{ color: "inherit", borderColor: "currentColor" }}>{SAVE_KEYS}</kbd>
        </button>
        <button disabled={edit.isPending} onClick={transfer} title="Money moving between your own accounts (a brokerage withdrawal, a loan disbursement). Hidden from spending and income.">
          Mark as transfer
        </button>
        {dirty && !edit.isPending && <span className="sub warn">Unsaved changes</span>}
        {saved && !dirty && <span className="sub pos">Saved ✓</span>}
      </div>
    </div>
  );
}

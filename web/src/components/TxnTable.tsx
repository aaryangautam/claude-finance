import { createColumnHelper, flexRender, getCoreRowModel, useReactTable } from "@tanstack/react-table";
import type { Txn } from "../api";
import { label, money, shortDate } from "../format";
import { isGuess } from "./TxnEditor";

const col = createColumnHelper<Txn>();

export function CategoryPill({ t }: { t: Txn }) {
  if (!t.category) return <span className="pill none">Uncategorized</span>;
  const cls = isGuess(t) && (t.category_confidence ?? 0) < 0.8 ? "guess" : t.category_source?.startsWith("user") ? "user" : "";
  return <span className={`pill ${cls}`} title={`${t.category_source ?? ""}${t.subcategory ? ` · ${t.subcategory}` : ""}`}>{label(t.category)}</span>;
}

const columns = [
  col.accessor("date", { header: "Date", cell: (c) => <span className="muted">{shortDate(c.getValue())}</span> }),
  col.accessor("merchant_norm", {
    header: "Merchant",
    cell: (c) => (
      <div>
        <div className="merchant">{c.getValue() || c.row.original.merchant_raw}{c.row.original.note && <span title={c.row.original.note}> ✎</span>}</div>
        <div className="sub hide-sm">{c.row.original.institution} · {c.row.original.account_name ?? c.row.original.account_id}</div>
      </div>
    ),
  }),
  col.accessor("category", { header: "Category", cell: (c) => <CategoryPill t={c.row.original} /> }),
  col.accessor("amount_usd", {
    header: () => <div className="num">Amount</div>,
    cell: (c) => {
      const v = c.getValue() ?? c.row.original.amount_native;
      return <div className={`num ${v > 0 ? "pos" : ""}`}>{money(v)}</div>;
    },
  }),
];
const SORT_KEYS: Record<string, string> = { date: "date", merchant_norm: "merchant", category: "category", amount_usd: "amount" };

export default function TxnTable({ rows, sort, desc, onSort, selected, onSelect }: {
  rows: Txn[]; sort: string; desc: boolean; onSort: (key: string) => void; selected?: number | null; onSelect: (t: Txn) => void;
}) {
  const table = useReactTable({ data: rows, columns, getCoreRowModel: getCoreRowModel(), manualSorting: true });
  return (
    <div className="tablewrap">
      <table>
        <thead>
          {table.getHeaderGroups().map((hg) => (
            <tr key={hg.id}>
              {hg.headers.map((h) => {
                const key = SORT_KEYS[h.column.id];
                return (
                  <th key={h.id} className="sortable" onClick={() => onSort(key)}>
                    {flexRender(h.column.columnDef.header, h.getContext())}{sort === key ? (desc ? " ↓" : " ↑") : ""}
                  </th>
                );
              })}
            </tr>
          ))}
        </thead>
        <tbody>
          {table.getRowModel().rows.map((r) => (
            <tr key={r.id} className={selected === r.original.id ? "selected" : ""} onClick={() => onSelect(r.original)}>
              {r.getVisibleCells().map((c) => <td key={c.id}>{flexRender(c.column.columnDef.cell, c.getContext())}</td>)}
            </tr>
          ))}
          {!rows.length && <tr><td colSpan={4} className="muted" style={{ padding: 24, textAlign: "center" }}>No transactions match these filters.</td></tr>}
        </tbody>
      </table>
    </div>
  );
}

import { useEffect, useMemo, useRef, useState } from "react";
import type { Category } from "../api";
import { label } from "../format";

const GROUPS = ["expenses", "saving", "investing", "income"];

/** Type to filter, arrow keys to move, Enter to pick. */
export default function CategoryPicker({ categories, value, onPick, autoFocus, inputId }: {
  categories: Category[]; value: string | null; onPick: (id: string) => void; autoFocus?: boolean; inputId?: string;
}) {
  const [q, setQ] = useState("");
  const [hi, setHi] = useState(-1);  // nothing highlighted until you type or press an arrow, so a stray Enter picks nothing
  const listRef = useRef<HTMLDivElement>(null);
  const matches = useMemo(() => {
    const needle = q.trim().toLowerCase().replace(/\s+/g, "_");
    return GROUPS.flatMap((g) => categories.filter((c) => c.group === g && (!needle || c.id.includes(needle))));
  }, [q, categories]);
  useEffect(() => setHi(q ? 0 : -1), [q]);
  useEffect(() => {
    listRef.current?.querySelector<HTMLElement>("button.hi")?.scrollIntoView({ block: "nearest" });
  }, [hi]);

  const onKey = (e: React.KeyboardEvent) => {
    if (e.key === "ArrowDown") { e.preventDefault(); setHi((h) => Math.min(h + 1, matches.length - 1)); }
    else if (e.key === "ArrowUp") { e.preventDefault(); setHi((h) => Math.max(h - 1, 0)); }
    else if (e.key === "Enter" && hi >= 0 && matches[hi]) { e.preventDefault(); onPick(matches[hi].id); setQ(""); }
    else if (e.key === "Escape") { (e.target as HTMLElement).blur(); }
  };

  let lastGroup = "";
  return (
    <div>
      <input id={inputId} type="search" placeholder="Type a category…" value={q} autoFocus={autoFocus}
        onChange={(e) => setQ(e.target.value)} onKeyDown={onKey} style={{ width: "100%", marginBottom: 6 }} />
      <div className="picker" ref={listRef}>
        {matches.map((c, i) => {
          const head = c.group !== lastGroup ? <div className="grp">{c.group}</div> : null;
          lastGroup = c.group;
          return (
            <div key={c.id}>
              {head}
              <button type="button" className={i === hi ? "hi" : ""} onMouseEnter={() => setHi(i)} onClick={() => onPick(c.id)}>
                <span>{label(c.id)}</span>{c.id === value && <span>✓</span>}
              </button>
            </div>
          );
        })}
        {!matches.length && <div className="muted" style={{ padding: 10 }}>No category matches.</div>}
      </div>
    </div>
  );
}

import { useMemo, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { marked } from "marked";
import { api } from "../api";

const lastMonth = () => { const d = new Date(); d.setDate(1); d.setMonth(d.getMonth() - 1); return d.toISOString().slice(0, 7); };
const monthWord = (m: string) => new Date(`${m}-15T12:00:00`).toLocaleDateString("en-US", { month: "long", year: "numeric" });

export default function Reviews() {
  const qc = useQueryClient();
  const [sp, setSp] = useSearchParams();
  const list = useQuery({ queryKey: ["reviews"], queryFn: api.reviews });
  const selected = sp.get("month") ?? list.data?.reviews[0]?.month ?? null;
  const one = useQuery({ queryKey: ["review", selected], queryFn: () => api.review(selected!), enabled: !!selected });
  const [month, setMonth] = useState(lastMonth());
  const gen = useMutation({
    mutationFn: ({ m, force }: { m: string; force: boolean }) => api.generateReview(m, force),
    onSuccess: (r) => { qc.invalidateQueries({ queryKey: ["reviews"] }); qc.invalidateQueries({ queryKey: ["review", r.month] }); setSp({ month: r.month }); },
  });
  const generate = () => {
    const exists = list.data?.reviews.some((r) => r.month === month);
    if (exists && !confirm(`A review for ${monthWord(month)} already exists. Regenerate it? Its Commentary section will be replaced.`)) return;
    gen.mutate({ m: month, force: !!exists });
  };
  const html = useMemo(() => (one.data ? (marked.parse(one.data.markdown, { async: false }) as string) : ""), [one.data]);

  return (
    <div>
      <div className="filters">
        <h1 style={{ margin: "0 12px 0 0" }}>Monthly reviews</h1>
        <input type="month" value={month} max={new Date().toISOString().slice(0, 7)} onChange={(e) => setMonth(e.target.value)} />
        <button className="primary" disabled={gen.isPending || !month} onClick={generate}>{gen.isPending ? "Generating…" : "Generate review"}</button>
      </div>
      {gen.error && <div className="error">{(gen.error as Error).message}</div>}
      <div className="layout-split" style={{ gridTemplateColumns: "200px minmax(0, 1fr)" }}>
        <div className="tablewrap">
          <table>
            <tbody>
              {(list.data?.reviews ?? []).map((r) => (
                <tr key={r.month} className={r.month === selected ? "selected" : ""} onClick={() => setSp({ month: r.month })}>
                  <td>{monthWord(r.month)}<div className="sub">{r.has_commentary ? "with commentary" : "numbers only"}</div></td>
                </tr>
              ))}
              {list.data && !list.data.reviews.length && <tr><td className="muted">No reviews yet. Pick a month and generate one.</td></tr>}
            </tbody>
          </table>
        </div>
        <div className="card review-body">
          {one.data ? (
            <>
              {!one.data.has_commentary && (
                <div className="note" style={{ marginBottom: 12 }}>
                  No commentary yet. In Claude Code, run <code>/finance-review-commentary {one.data.month}</code> to have Claude add it.
                </div>
              )}
              <div dangerouslySetInnerHTML={{ __html: html }} />
            </>
          ) : <p className="muted">{selected ? "Loading…" : "Select a review."}</p>}
        </div>
      </div>
    </div>
  );
}

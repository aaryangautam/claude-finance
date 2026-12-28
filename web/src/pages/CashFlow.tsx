import { useMemo, useState } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import type { EChartsCoreOption } from "echarts/core";
import { api, type CashFlow as CF } from "../api";
import { isoDate, label, money } from "../format";
import Chart, { fmtUsd, useColors, type Colors } from "../components/Chart";

const PRESETS: [string, string][] = [
  ["this-month", "This month"], ["last-month", "Last month"], ["3m", "Last 3 months"], ["6m", "Last 6 months"],
  ["12m", "Last 12 months"], ["ytd", "This year"], ["custom", "Custom…"],
];

function range(preset: string, sp: URLSearchParams): [string, string] {
  const now = new Date(), y = now.getFullYear(), m = now.getMonth();
  const back = (n: number) => [isoDate(new Date(y, m - n + 1, 1)), isoDate(now)] as [string, string];
  switch (preset) {
    case "this-month": return [isoDate(new Date(y, m, 1)), isoDate(now)];
    case "last-month": return [isoDate(new Date(y, m - 1, 1)), isoDate(new Date(y, m, 0))];
    case "3m": return back(3);
    case "12m": return back(12);
    case "ytd": return [isoDate(new Date(y, 0, 1)), isoDate(now)];
    case "custom": return [sp.get("start") ?? isoDate(new Date(y, m, 1)), sp.get("end") ?? isoDate(now)];
    default: return back(6);
  }
}

/** The same-length period just before [start, end], for comparison. */
function previous(start: string, end: string): [string, string] {
  const s = Date.parse(start), e = Date.parse(end), day = 864e5;
  return [isoDate(new Date(s - (e - s) - day)), isoDate(new Date(s - day))];
}

const TOP_PER_BUCKET = 6;
const MIDDLE = new Set(["Bills", "Spending", "Savings & investing"]);
const BUCKET_COLOR = (c: Colors): Record<string, string> => ({
  Income: c.good, Bills: c.muted, Spending: c.warn, "Savings & investing": c.accent, "Left over": c.good, "From savings": c.bad,
});

function sankeyOption(cf: CF, c: Colors): { option: EChartsCoreOption; ids: Record<string, string> } {
  const ids: Record<string, string> = {};
  const nodes = new Map<string, string>();
  const links: { source: string; target: string; value: number }[] = [];
  const node = (name: string, color: string) => { if (!nodes.has(name)) nodes.set(name, color); return name; };
  const colors = BUCKET_COLOR(c);

  // Three columns: where money came from -> what kind of outflow -> category. Each source feeds each bucket in
  // proportion to its share of the total, so the columns balance.
  const sources: [string, number][] = cf.income.filter((i) => i.usd > 0).map((i) => { ids[label(i.id)] = i.id; return [label(i.id), i.usd]; });
  if (cf.left_over_usd < 0) sources.push(["From savings", -cf.left_over_usd]);
  const inTotal = sources.reduce((a, [, v]) => a + v, 0);
  for (const [name] of sources) node(name, name === "From savings" ? colors["From savings"] : c.good);
  const feed = (target: string, value: number) => {
    for (const [name, v] of sources) if (inTotal > 0) links.push({ source: name, target, value: (value * v) / inTotal });
  };

  for (const bucket of ["Bills", "Spending", "Savings & investing"]) {
    const total = cf.buckets[bucket] ?? 0;
    if (total <= 0) continue;
    node(bucket, colors[bucket]);
    feed(bucket, total);
    const cats = cf.categories.filter((x) => x.bucket === bucket && x.usd > 0);
    if (bucket === "Spending" && cf.uncategorized_usd > 0) cats.push({ id: "uncategorized", bucket, usd: cf.uncategorized_usd });
    cats.sort((a, b) => b.usd - a.usd);
    cats.slice(0, TOP_PER_BUCKET).forEach((x) => {
      const name = x.id === "uncategorized" ? "Uncategorized" : label(x.id);
      ids[name] = x.id;
      links.push({ source: bucket, target: node(name, colors[bucket]), value: x.usd });
    });
    const rest = cats.slice(TOP_PER_BUCKET).reduce((a, x) => a + x.usd, 0);
    if (rest > 0) links.push({ source: bucket, target: node(`Other ${bucket.toLowerCase()}`, colors[bucket]), value: rest });
  }
  if (cf.left_over_usd > 0) { node("Left over", colors["Left over"]); feed("Left over", cf.left_over_usd); }
  const leaves = new Set(links.map((l) => l.target).filter((t) => !MIDDLE.has(t)));

  return {
    ids,
    option: {
      tooltip: { trigger: "item", formatter: (p: { name: string; value: number }) => `${p.name}: ${fmtUsd(p.value)}` },
      series: [{
        type: "sankey", left: 8, right: 210, top: 8, bottom: 8, nodeGap: 14, nodeWidth: 10, draggable: false,
        // keep the data order (bills, then spending, then savings) instead of letting the layout reshuffle and cross flows
        layoutIterations: 0,
        emphasis: { focus: "adjacency" },
        data: [...nodes].map(([name, color]) => ({ name, itemStyle: { color, borderWidth: 0 } })),
        links, lineStyle: { color: "gradient", opacity: 0.25, curveness: 0.5 },
        // inner columns get a narrow two-line label so they fit in the gap before the next column
        label: {
          color: c.text, fontSize: 12, lineHeight: 15,
          formatter: (p: { name: string; value: number }) => (leaves.has(p.name) ? `${p.name}  ${fmtUsd(p.value)}` : `${p.name}\n{v|${fmtUsd(p.value)}}`),
          rich: { v: { color: c.muted, fontSize: 11.5 } },
        },
      }],
    },
  };
}

function monthlyOption(cf: CF, c: Colors): EChartsCoreOption {
  const ms = cf.months;
  const axis = { axisLine: { lineStyle: { color: c.line } }, axisLabel: { color: c.muted }, splitLine: { lineStyle: { color: c.line } } };
  const bar = (name: string, key: keyof (typeof ms)[number], color: string, stack: string) =>
    ({ name, type: "bar", stack, barMaxWidth: 26, itemStyle: { color }, data: ms.map((m) => m[key]) });
  return {
    tooltip: { trigger: "axis", valueFormatter: (v: number) => fmtUsd(v) },
    legend: { top: 0, type: "scroll", textStyle: { color: c.muted } },
    grid: { left: 56, right: 48, top: 40, bottom: 28 },
    xAxis: { type: "category", data: ms.map((m) => m.month), ...axis, splitLine: { show: false } },
    yAxis: [
      { type: "value", ...axis, axisLabel: { color: c.muted, formatter: (v: number) => fmtUsd(v) } },
      { type: "value", min: -0.5, max: 1, ...axis, splitLine: { show: false }, axisLabel: { color: c.muted, formatter: (v: number) => `${Math.round(v * 100)}%` } },
    ],
    series: [
      bar("Income", "income_usd", c.good, "in"),
      bar("Bills", "bills_usd", c.muted, "out"),
      bar("Spending", "spending_usd", c.warn, "out"),
      bar("Uncategorized", "uncategorized_usd", c.bad, "out"),
      bar("Savings & investing", "savings_usd", c.accent, "out"),
      { name: "Savings rate", type: "line", yAxisIndex: 1, symbolSize: 6, itemStyle: { color: c.text }, lineStyle: { color: c.text, width: 1.5 },
        data: ms.map((m) => m.savings_rate), tooltip: { valueFormatter: (v: number) => (v == null ? "—" : `${Math.round(v * 100)}%`) } },
    ],
  };
}

export default function CashFlow() {
  const c = useColors();
  const navigate = useNavigate();
  const [sp, setSp] = useSearchParams();
  const preset = sp.get("range") ?? "6m";
  const [start, end] = range(preset, sp);
  const [pStart, pEnd] = previous(start, end);
  const cf = useQuery({ queryKey: ["cashflow", start, end], queryFn: () => api.cashflow(start, end) });
  const prev = useQuery({ queryKey: ["cashflow", pStart, pEnd], queryFn: () => api.cashflow(pStart, pEnd) });
  const trendStart = isoDate(new Date(Date.parse(end) - 335 * 864e5)).slice(0, 7);
  const tr = useQuery({ queryKey: ["trends", trendStart, end.slice(0, 7)], queryFn: () => api.trends(trendStart, end.slice(0, 7)) });
  const [picked, setPicked] = useState<string[] | null>(null);

  const sankey = useMemo(() => (cf.data ? sankeyOption(cf.data, c) : null), [cf.data, c]);
  const monthly = useMemo(() => (cf.data ? monthlyOption(cf.data, c) : null), [cf.data, c]);

  const series = tr.data?.series ?? [];
  const topIds = [...series].sort((a, b) => b.values.reduce((x, y) => x + y, 0) - a.values.reduce((x, y) => x + y, 0)).slice(0, 5).map((s) => s.id);
  const shown = picked ?? topIds;
  const trendOption: EChartsCoreOption | null = tr.data ? {
    tooltip: { trigger: "axis", valueFormatter: (v: number) => fmtUsd(v) },
    legend: { top: 0, type: "scroll", textStyle: { color: c.muted } },
    grid: { left: 56, right: 16, top: 40, bottom: 28 },
    xAxis: { type: "category", data: tr.data.months, axisLabel: { color: c.muted }, axisLine: { lineStyle: { color: c.line } } },
    yAxis: { type: "value", axisLabel: { color: c.muted, formatter: (v: number) => fmtUsd(v) }, splitLine: { lineStyle: { color: c.line } } },
    series: series.filter((s) => shown.includes(s.id)).map((s, i) => ({
      name: label(s.id), type: "line", smooth: false, symbolSize: 5, data: s.values,
      itemStyle: { color: c.series[i % c.series.length] }, lineStyle: { color: c.series[i % c.series.length], width: 2 },
    })),
  } : null;

  const setRange = (v: string) => {
    const n = new URLSearchParams(sp);
    n.set("range", v);
    if (v === "custom") { n.set("start", start); n.set("end", end); } else { n.delete("start"); n.delete("end"); }
    setSp(n, { replace: true });
  };
  const toTxns = (category: string) => navigate(`/transactions?category=${category}&preset=custom&start=${start}&end=${end}`);

  const d = cf.data;
  const spent = d ? (d.buckets.Bills ?? 0) + (d.buckets.Spending ?? 0) : 0;
  const saved = d ? d.buckets["Savings & investing"] ?? 0 : 0;
  const rate = d && d.income_usd > 0 ? (saved + Math.max(d.left_over_usd, 0)) / d.income_usd : null;

  const compare = useMemo(() => {
    if (!cf.data || !prev.data) return [];
    const now = new Map(cf.data.categories.map((x) => [x.id, x.usd]));
    const before = new Map(prev.data.categories.map((x) => [x.id, x.usd]));
    return [...new Set([...now.keys(), ...before.keys()])]
      .map((id) => ({ id, now: now.get(id) ?? 0, before: before.get(id) ?? 0 }))
      .map((r) => ({ ...r, delta: r.now - r.before }))
      .filter((r) => Math.abs(r.delta) >= 1)
      .sort((a, b) => Math.abs(b.delta) - Math.abs(a.delta)).slice(0, 10);
  }, [cf.data, prev.data]);

  return (
    <div>
      <div className="filters">
        <h1 style={{ margin: "0 12px 0 0" }}>Cash flow</h1>
        <select value={preset} onChange={(e) => setRange(e.target.value)}>
          {PRESETS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
        </select>
        {preset === "custom" && (<>
          <input type="date" value={start} onChange={(e) => { const n = new URLSearchParams(sp); n.set("start", e.target.value); setSp(n, { replace: true }); }} />
          <input type="date" value={end} onChange={(e) => { const n = new URLSearchParams(sp); n.set("end", e.target.value); setSp(n, { replace: true }); }} />
        </>)}
        <span className="muted">{start} to {end}</span>
      </div>
      {cf.error && <div className="error">{(cf.error as Error).message}</div>}
      {d && (
        <>
          <div className="grid" style={{ marginBottom: 16 }}>
            <div className="card"><h2>Income</h2><div className="kpi">{money(d.income_usd, true)}</div></div>
            <div className="card"><h2>Bills & spending</h2><div className="kpi">{money(spent, true)}</div>
              {d.uncategorized_usd > 0 && <div className="sub">incl. {money(d.uncategorized_usd, true)} uncategorized</div>}</div>
            <div className="card"><h2>Saved & invested</h2><div className="kpi">{money(saved, true)}</div></div>
            <div className="card"><h2>{d.left_over_usd >= 0 ? "Left over" : "Drawn from savings"}</h2>
              <div className={`kpi ${d.left_over_usd < 0 ? "bad" : ""}`}>{money(Math.abs(d.left_over_usd), true)}</div>
              {rate != null && <div className="sub">Savings rate {Math.round(rate * 100)}%</div>}</div>
          </div>

          <div className="card" style={{ marginBottom: 16 }}>
            <h2>Where the money went</h2>
            {sankey && d.income_usd > 0
              ? <Chart option={sankey.option} height={Math.max(420, 36 * (Math.min(d.categories.length, 3 * 7) + 4))}
                  onClick={(p) => { if (p.dataType === "node" && p.name && sankey.ids[p.name] && p.name in sankey.ids) toTxns(sankey.ids[p.name]); }} />
              : <p className="muted">No income recorded in this range.</p>}
            <div className="legend-note">Click a category to see its transactions.</div>
          </div>

          {d.months.length > 1 && monthly && (
            <div className="card" style={{ marginBottom: 16 }}>
              <h2>Income vs spending by month</h2>
              <Chart option={monthly} height={320} />
            </div>
          )}
        </>
      )}

      <div className="grid" style={{ gridTemplateColumns: "repeat(auto-fit, minmax(min(380px, 100%), 1fr))" }}>
        <div className="card">
          <h2>Category trends, last 12 months</h2>
          <div className="chips">
            {[...series].sort((a, b) => a.id.localeCompare(b.id)).map((s) => (
              <button key={s.id} className={shown.includes(s.id) ? "on" : ""}
                onClick={() => setPicked(shown.includes(s.id) ? shown.filter((x) => x !== s.id) : [...shown, s.id])}>{label(s.id)}</button>
            ))}
          </div>
          {trendOption && <Chart option={trendOption} height={300} />}
        </div>
        <div className="card">
          <h2>Compared with the previous period</h2>
          <p className="sub" style={{ marginTop: -6 }}>{pStart} to {pEnd}</p>
          <table>
            <thead><tr><th>Category</th><th className="num">Before</th><th className="num">Now</th><th className="num">Change</th></tr></thead>
            <tbody>
              {compare.map((r) => (
                <tr key={r.id} onClick={() => toTxns(r.id)}>
                  <td>{label(r.id)}</td><td className="num muted">{money(r.before, true)}</td><td className="num">{money(r.now, true)}</td>
                  <td className={`num ${r.delta > 0 ? "bad" : "pos"}`}>{r.delta > 0 ? "+" : ""}{money(r.delta, true)}</td>
                </tr>
              ))}
              {!compare.length && <tr><td colSpan={4} className="muted">No change worth showing.</td></tr>}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}

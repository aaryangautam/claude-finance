import { useEffect, useMemo, useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { marked } from "marked";
import { api, type AskEvent } from "../api";
import Tip from "../components/Tip";

type Tool = { label: string; detail: string | null };
type Msg = { role: "user" | "assistant"; text: string; tools: Tool[]; error?: string | null; pending?: boolean };

const SUGGESTIONS = [
  "What did I spend on dining each month this year?",
  "Which subscriptions went up in price recently?",
  "How am I tracking against this month's budget?",
  "Which card credits expire this month and haven't been used?",
  "How much more do I need to save to retire at 50?",
];

function Answer({ m }: { m: Msg }) {
  const html = useMemo(() => marked.parse(m.text || "", { async: false }) as string, [m.text]);
  return (
    <div className="ask-msg assistant">
      {m.tools.length > 0 && (
        <div className="ask-tools">
          {m.tools.map((t, i) => <span key={i} className="pill" title={t.detail ?? ""}>{t.label}</span>)}
        </div>
      )}
      {m.text ? <div className="review-body" dangerouslySetInnerHTML={{ __html: html }} /> : m.pending && <p className="muted">Thinking…</p>}
      {m.error && <div className="error">{m.error}</div>}
    </div>
  );
}

export default function Ask() {
  const status = useQuery({ queryKey: ["ask-status"], queryFn: api.askStatus, staleTime: 60_000 });
  const [msgs, setMsgs] = useState<Msg[]>([]);
  const [session, setSession] = useState<string | null>(null);
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState(false);
  const abort = useRef<AbortController | null>(null);
  const end = useRef<HTMLDivElement>(null);
  useEffect(() => { end.current?.scrollIntoView({ block: "end" }); }, [msgs]);
  useEffect(() => () => abort.current?.abort(), []);

  const patchLast = (f: (m: Msg) => Msg) => setMsgs((ms) => [...ms.slice(0, -1), f(ms[ms.length - 1])]);

  async function send(q: string) {
    q = q.trim();
    if (!q || busy) return;
    setInput("");
    setBusy(true);
    setMsgs((ms) => [...ms, { role: "user", text: q, tools: [] }, { role: "assistant", text: "", tools: [], pending: true }]);
    const ctl = new AbortController();
    abort.current = ctl;
    try {
      await api.ask(q, session, (ev: AskEvent) => {
        if (ev.type === "session" && ev.session_id) setSession(ev.session_id);
        else if (ev.type === "turn") patchLast((m) => (m.text && !m.text.endsWith("\n\n") ? { ...m, text: m.text + "\n\n" } : m));
        else if (ev.type === "text") patchLast((m) => ({ ...m, text: m.text + ev.text }));
        else if (ev.type === "tool") patchLast((m) => ({ ...m, tools: [...m.tools, { label: ev.label, detail: ev.detail }] }));
        else if (ev.type === "done") {
          if (ev.session_id) setSession(ev.session_id);
          // the final result is the last turn's text; keep the streamed text (it includes earlier turns' notes)
          patchLast((m) => ({ ...m, pending: false, error: ev.error ?? null, text: m.text || (ev.error ? "" : ev.final ?? "") }));
          if (ev.error) status.refetch();
        }
      }, ctl.signal);
    } catch (e) {
      if (!ctl.signal.aborted) patchLast((m) => ({ ...m, pending: false, error: (e as Error).message }));
      else patchLast((m) => ({ ...m, pending: false, error: m.text ? null : "Stopped." }));
    } finally {
      setBusy(false);
      abort.current = null;
    }
  }

  const s = status.data;
  return (
    <div className="ask">
      <div style={{ display: "flex", alignItems: "center", gap: 12, flexWrap: "wrap", marginBottom: 12 }}>
        <h1 style={{ margin: 0 }}>Ask Claude</h1>
        {s && (s.logged_in
          ? <span className="pill st-good">signed in{s.subscription ? ` · ${s.subscription} plan` : ""}</span>
          : <span className="pill st-warn">not signed in</span>)}
        <Tip text="Runs Claude Code on this Mac with your Claude account, so questions count toward your Claude plan's usage like any Claude Code chat. No API key is used. Claude can only read your finance data through the read-only Finance connector: it can't change anything." />
        <span className="grow" style={{ flex: 1 }} />
        {msgs.length > 0 && <button className="ghost" disabled={busy} onClick={() => { setMsgs([]); setSession(null); }}>New conversation</button>}
      </div>

      {s && !s.logged_in && (
        <div className="note" style={{ marginBottom: 12 }}>
          Claude Code on this Mac isn't signed in. Open Terminal, run <code>claude</code>, type <code>/login</code> and choose your Claude account
          (not an API key). Then come back and <button className="ghost" onClick={() => status.refetch()}>check again</button>.
          {s.error && <div className="sub">{s.error}</div>}
        </div>
      )}

      <div className="ask-thread">
        {msgs.length === 0 && (
          <div className="card">
            <h2>Try</h2>
            <div style={{ display: "flex", flexWrap: "wrap", gap: 8 }}>
              {SUGGESTIONS.map((q) => <button key={q} onClick={() => send(q)} disabled={busy}>{q}</button>)}
            </div>
          </div>
        )}
        {msgs.map((m, i) => m.role === "user"
          ? <div key={i} className="ask-msg user">{m.text}</div>
          : <Answer key={i} m={m} />)}
        <div ref={end} />
      </div>

      <form className="ask-input" onSubmit={(e) => { e.preventDefault(); send(input); }}>
        <textarea rows={2} placeholder={session ? "Ask a follow-up…" : "Ask about your spending, budget, cards, net worth, retirement…"}
          value={input} onChange={(e) => setInput(e.target.value)}
          onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(input); } }} />
        {busy
          ? <button type="button" onClick={() => abort.current?.abort()}>Stop</button>
          : <button className="primary" disabled={!input.trim()}>Ask</button>}
      </form>
    </div>
  );
}

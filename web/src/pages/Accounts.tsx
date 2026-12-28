import { useEffect, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, type Bank, type BankAccount, type Connections } from "../api";
import { ago, money } from "../format";
import { useSync } from "../hooks";
import Tip from "../components/Tip";

type PlaidExit = { display_message?: string | null; error_message?: string | null; error_code?: string } | null;
type PlaidLink = { create: (o: { token: string; onSuccess: (publicToken: string) => void; onExit: (e: PlaidExit) => void }) => { open: () => void; destroy: () => void } };
declare global { interface Window { Plaid?: PlaidLink } }

const PLAID_JS = "https://cdn.plaid.com/link/v2/stable/link-initialize.js";
function loadPlaid(): Promise<PlaidLink> {
  if (window.Plaid) return Promise.resolve(window.Plaid);
  return new Promise((ok, fail) => {
    const s = document.createElement("script");
    s.src = PLAID_JS;
    s.onload = () => (window.Plaid ? ok(window.Plaid) : fail(new Error("Plaid didn't load. Reload the page and try again.")));
    s.onerror = () => { s.remove(); fail(new Error("Couldn't load Plaid. Check your internet connection or ad blocker.")); };
    document.head.appendChild(s);
  });
}

/** Opens Plaid's window. Resolves with a public token, or null if the user closed it. */
async function openPlaid(item_id?: string): Promise<string | null> {
  const [plaid, { link_token }] = await Promise.all([loadPlaid(), api.linkToken(item_id)]);
  return new Promise((ok, fail) => {
    const h = plaid.create({
      token: link_token,
      onSuccess: (t) => { ok(t); h.destroy(); },
      onExit: (e) => { h.destroy(); if (e) fail(new Error(e.display_message || e.error_message || e.error_code || "Plaid closed with an error")); else ok(null); },
    });
    h.open();
  });
}

const STATE: Record<Bank["state"], { label: string; cls: string }> = {
  ok: { label: "Connected", cls: "st-good" },
  reconnect: { label: "Sign in again", cls: "st-warn" },
  relink: { label: "Disconnected", cls: "st-bad" },
  error: { label: "Last sync failed", cls: "st-warn" },
};

export default function Accounts() {
  const qc = useQueryClient();
  const sync = useSync();
  const q = useQuery({ queryKey: ["connections"], queryFn: api.connections });
  const [msg, setMsg] = useState<string | null>(null);
  const top = useRef<HTMLDivElement>(null);
  const refresh = () => { qc.invalidateQueries({ queryKey: ["connections"] }); qc.invalidateQueries({ queryKey: ["meta"] }); };

  /** One flow for a new bank, a lost connection (both a fresh link) and an expired login (same link, sign in again). */
  const connect = useMutation({
    mutationFn: async (b: Bank | null) => {
      setMsg(null);
      const again = b?.state === "relink" ? undefined : b?.item_id ?? undefined;
      const token = await openPlaid(again);
      if (!token) return null;
      if (again) { await api.reconnected(again); return { name: b!.institution, needsSetup: false }; }
      const saved = await api.exchange(token);
      const now = await qc.fetchQuery({ queryKey: ["connections"], queryFn: api.connections, staleTime: 0 });
      return { name: saved.institution, needsSetup: !!now.banks.find((x) => x.item_id === saved.item_id)?.accounts.some((a) => !a.ready) };
    },
    onSuccess: (r) => {
      refresh();
      if (!r) return;
      if (r.needsSetup) setMsg(`${r.name} is connected. Choose what each new account is for, and its transactions will be imported.`);
      else { setMsg(`${r.name} is connected. Importing its latest transactions.`); sync.start(); }
    },
  });

  // The result shows at the top; bring it into view when the button was further down.
  useEffect(() => { if (msg || connect.error) top.current?.scrollIntoView({ block: "center", behavior: "smooth" }); }, [msg, connect.error]);

  const c = q.data;
  const busy = connect.isPending;
  return (
    <>
      <div className="page-head">
        <h1>Accounts {c?.test_mode && <span className="pill st-warn">Plaid test mode</span>}</h1>
        <button className="primary" disabled={busy} onClick={() => connect.mutate(null)}>{busy ? "Waiting for Plaid…" : "+ Connect a bank"}</button>
      </div>
      <p className="muted" style={{ marginTop: -8 }}>
        Search for any bank, card or payment app and sign in with it in Plaid's window. This app can only read balances and
        transactions. <Tip text="Your bank password goes to Plaid or your bank, never to this app. The connection is saved in a private file on this computer." />
      </p>
      <div aria-live="polite" ref={top}>
        {msg && <div className="okmsg">{msg}</div>}
        {connect.error && <div className="error">Not connected: {(connect.error as Error).message}</div>}
        {q.error && <div className="error">Couldn't load accounts: {(q.error as Error).message}</div>}
        {c?.schema_error && <div className="error">The Budget Schema note has a problem, so accounts can't be set up: {c.schema_error}</div>}
      </div>
      {q.isLoading && <p className="muted">Loading…</p>}
      {c && c.banks.length === 0 && <div className="card">No banks yet. Use <b>Connect a bank</b> to add your first one.</div>}
      <div className="banks">
        {c?.banks.map((b) => (
          <BankCard key={b.item_id ?? b.institution} b={b} c={c} busy={busy} syncing={sync.running} onConnect={() => connect.mutate(b)}
            onSync={sync.start} onReady={(name, more) => {
              refresh();
              setMsg(more ? `${name} is set up.` : `${name} is set up. Importing transactions.`);
              if (!more) sync.start();
            }} />
        ))}
      </div>
    </>
  );
}

function BankCard({ b, c, busy, syncing, onConnect, onSync, onReady }: {
  b: Bank; c: Connections; busy: boolean; syncing: boolean; onConnect: () => void; onSync: () => void; onReady: (name: string, more: boolean) => void;
}) {
  const st = STATE[b.state];
  const pending = b.accounts.filter((a) => !a.ready);
  return (
    <section className="card bank" aria-label={b.institution}>
      <div className="bank-head">
        <strong className="bank-name">{b.institution}</strong>
        <span className={`pill ${st.cls}`}>{st.label}</span>
        <span className="sub">{b.last_synced ? `Updated ${ago(b.last_synced)}` : "Nothing imported yet"}</span>
        <span className="grow" />
        {b.state === "relink" && <button className="primary" disabled={busy} onClick={onConnect}>Connect again</button>}
        {b.state === "reconnect" && <button className="primary" disabled={busy} onClick={onConnect}>Sign in again</button>}
        {b.state === "error" && <button disabled={syncing} onClick={onSync}>{syncing ? "Syncing…" : "Try again"}</button>}
        {b.state === "ok" && b.item_id && <button className="ghost" disabled={busy} onClick={onConnect} title="Sign in to this bank again, for example after changing its password">Refresh sign-in</button>}
      </div>
      {b.state === "relink" && <div className="note">New transactions aren't coming in. Connect {b.institution} again to fix it. Your accounts, history and categories are kept.</div>}
      {b.state === "reconnect" && <div className="note">{b.institution} wants you to sign in again before it shares new transactions.</div>}
      {b.state === "error" && b.error && <div className="note">{b.error}</div>}
      <ul className="acct-list">
        {b.accounts.map((a) => a.ready ? (
          <li key={a.id}>
            <span><span className="merchant">{a.name}</span> <span className="sub">{roleLabel(a, c)}</span></span>
            <span className="num">{a.balance_usd == null ? <span className="muted" title="The first balance is saved with the weekly snapshot">No balance yet</span> : money(a.balance_usd)}</span>
          </li>
        ) : (
          <SetupRow key={a.id} a={a} c={c} onReady={() => onReady(a.name === a.id ? b.institution : `${b.institution} ${a.name}`, pending.length > 1)} />
        ))}
      </ul>
    </section>
  );
}

const roleName = (role: string | null, c: Connections) => role === "hub" ? "Main checking" : c.roles.find((r) => r.id === role)?.label;
const roleLabel = (a: BankAccount, c: Connections) => roleName(a.role, c) ?? a.type;

function SetupRow({ a, c, onReady }: { a: BankAccount; c: Connections; onReady: () => void }) {
  // "" = not in the plan yet. A pick that another row has just used falls back to that.
  const [pick, setPick] = useState(a.suggested?.existing ?? "");
  const existing = c.open_accounts.find((o) => o.id === pick);
  const [role, setRole] = useState(a.suggested?.role ?? "savings");
  const [id, setId] = useState(a.suggested?.id ?? "");
  const save = useMutation({ mutationFn: () => (existing ? api.setupAccount(a.id, existing.id, existing.role) : api.setupAccount(a.id, id.trim(), role)), onSuccess: onReady });
  return (
    <li className="setup">
      <div className="setup-title"><span className="merchant">{a.name}</span> <span className="pill st-warn">Not set up</span></div>
      <form onSubmit={(e) => { e.preventDefault(); save.mutate(); }}>
        {c.open_accounts.length > 0 && (
          <label>Account in your plan
            <select value={existing?.id ?? ""} onChange={(e) => setPick(e.target.value)} aria-describedby={`h-${a.id}`}>
              {c.open_accounts.map((o) => <option key={o.id} value={o.id}>{o.id} ({roleName(o.role, c) ?? o.role})</option>)}
              <option value="">Not in my plan yet: add it</option>
            </select>
          </label>
        )}
        {!existing && <>
          <label>What is this account for?
            <select value={role} onChange={(e) => setRole(e.target.value)}>{c.roles.map((r) => <option key={r.id} value={r.id}>{r.label}</option>)}</select>
          </label>
          <label>Short name
            <input value={id} onChange={(e) => setId(e.target.value.toLowerCase())} spellCheck={false} aria-describedby={`h-${a.id}`} />
          </label>
        </>}
        <button className="primary" disabled={(!existing && !id.trim()) || save.isPending || !!c.schema_error}>{save.isPending ? "Saving…" : "Save account"}</button>
      </form>
      <div className="sub" id={`h-${a.id}`}>{existing
        ? `This account is ${existing.id} in your Budget Schema note.`
        : `${c.roles.find((r) => r.id === role)?.help ?? ""} The short name is its id in your Budget Schema note.`}</div>
      {save.error && <div className="error">{(save.error as Error).message}</div>}
    </li>
  );
}

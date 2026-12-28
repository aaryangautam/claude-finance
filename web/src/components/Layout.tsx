import { useRef, useState } from "react";
import { NavLink, Outlet, useLocation } from "react-router-dom";
import { useMeta, useSync, useTheme } from "../hooks";
import { ago, shortDate } from "../format";

export default function Layout() {
  const meta = useMeta();
  const sync = useSync();
  const [theme, nextTheme] = useTheme();
  const [open, setOpen] = useState(false);
  const loc = useLocation();
  const s = meta.data?.sync;
  const failed = sync.job && sync.job.ok === false && !sync.running;
  // The server reports which build it serves; if it changes while this page is open (the app was updated and
  // restarted), this page is running old code until it reloads.
  const firstBuild = useRef<string | null | undefined>(undefined);
  if (meta.data && firstBuild.current === undefined) firstBuild.current = meta.data.build;
  const stale = !!meta.data && firstBuild.current !== undefined && meta.data.build !== firstBuild.current;

  return (
    <div className="shell">
      <aside className={`sidebar ${open ? "open" : ""}`} onClick={() => setOpen(false)}>
        <div className="brand">Finance</div>
        <NavLink className="nav" to="/" end>Home</NavLink>
        <NavLink className="nav" to="/ask">Ask Claude</NavLink>
        <NavLink className="nav" to="/transactions">Transactions</NavLink>
        <NavLink className="nav" to="/review">
          Review {meta.data && meta.data.review_count > 0 && <span className="badge">{meta.data.review_count}</span>}
        </NavLink>
        <NavLink className="nav" to="/budget">Budget</NavLink>
        <NavLink className="nav" to="/cash-flow">Cash flow</NavLink>
        <NavLink className="nav" to="/net-worth">Net worth</NavLink>
        <NavLink className="nav" to="/recurring">Recurring</NavLink>
        <NavLink className="nav" to="/goals">Goals</NavLink>
        <NavLink className="nav" to="/reviews">Reviews</NavLink>
        <NavLink className="nav" to="/investments">Investments</NavLink>
        <NavLink className="nav" to="/retirement">Retirement</NavLink>
        <NavLink className="nav" to="/cards">Cards</NavLink>
        <div className="spacer" />
        <NavLink className="nav" to="/accounts">
          Accounts {!!meta.data?.accounts_attention && <span className="badge" title="Needs your attention">{meta.data.accounts_attention}</span>}
        </NavLink>
      </aside>
      <div className="main">
        <header className="topbar">
          <button className="menu-btn ghost" aria-label="Menu" onClick={() => setOpen(!open)}>☰</button>
          <span className={`status ${s?.stale ? "stale" : ""}`}>
            {s ? (s.stale ? "Data is out of date. " : "") + `Newest transaction ${s.newest_txn ? shortDate(s.newest_txn) : "—"} · synced ${ago(s.oldest_source_sync)}` : "Loading…"}
          </span>
          {meta.data?.accounts_attention
            ? <NavLink to="/accounts" className="status stale">{meta.data.accounts_attention === 1 ? "1 bank needs" : `${meta.data.accounts_attention} banks need`} attention ›</NavLink>
            : failed && <span className="status stale" title={sync.job?.error ?? ""}>Sync failed</span>}
          <span className="grow" />
          <button className={s?.stale ? "primary" : ""} disabled={sync.running} onClick={sync.start}>
            {sync.running ? `Syncing${sync.job?.step ? ` (${sync.job.step})` : ""}…` : "Sync now"}
          </button>
          <button className="ghost" onClick={nextTheme} title="Theme" aria-label={`Theme: ${theme}`}>
            {theme === "dark" ? "☾" : theme === "light" ? "☀" : "◐"}
          </button>
        </header>
        {stale && (
          <div className="note" style={{ margin: "12px 24px 0", display: "flex", alignItems: "center", gap: 12 }}>
            The app was updated. This page is still running the old version.
            <button className="primary" onClick={() => location.reload()}>Reload</button>
          </div>
        )}
        <main className="content" key={loc.pathname}>
          {meta.error && <div className="error">Couldn't load: {String((meta.error as Error).message)}</div>}
          <Outlet />
        </main>
      </div>
    </div>
  );
}

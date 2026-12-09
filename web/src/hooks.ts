import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, type TxnEdit } from "./api";

export const useMeta = () => useQuery({ queryKey: ["meta"], queryFn: api.meta });

/** Saving an edit changes the transactions list, the review count and the home numbers. */
export function useEditTxn() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, body }: { id: number; body: TxnEdit }) => api.edit(id, body),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["transactions"] });
      qc.invalidateQueries({ queryKey: ["meta"] });
      qc.invalidateQueries({ queryKey: ["home"] });
    },
  });
}

/** Sync now: starts a run, polls until it finishes, then refreshes everything. */
export function useSync() {
  const qc = useQueryClient();
  const [polling, setPolling] = useState(false);
  const status = useQuery({ queryKey: ["sync-status"], queryFn: api.syncStatus, refetchInterval: polling ? 2000 : false });
  useEffect(() => {
    if (status.data?.running) setPolling(true);
    else if (polling && status.data && !status.data.running) {
      setPolling(false);
      qc.invalidateQueries();
    }
  }, [status.data, polling, qc]);
  const start = useMutation({ mutationFn: api.sync, onSuccess: () => { setPolling(true); qc.invalidateQueries({ queryKey: ["sync-status"] }); } });
  return { job: status.data, running: !!status.data?.running || start.isPending, start: () => start.mutate() };
}

type Theme = "system" | "light" | "dark";
export function useTheme(): [Theme, () => void] {
  const [theme, setTheme] = useState<Theme>(() => {
    try { return (localStorage.getItem("theme") as Theme) || "system"; } catch { return "system"; }
  });
  useEffect(() => {
    const el = document.documentElement;
    if (theme === "system") el.removeAttribute("data-theme"); else el.setAttribute("data-theme", theme);
    try { localStorage.setItem("theme", theme); } catch { /* storage blocked */ }
  }, [theme]);
  const next = () => setTheme((t) => (t === "system" ? "dark" : t === "dark" ? "light" : "system"));
  return [theme, next];
}

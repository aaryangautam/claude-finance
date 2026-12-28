export type Category = { id: string; group: string; type: string };
export type Account = { id: string; institution: string; name: string | null; role: string; currency: string };
export type SyncInfo = { oldest_source_sync: string | null; newest_txn: string | null; stale: boolean; errors: [string, string][] };
export type SyncJob = { running: boolean; started: string | null; finished: string | null; ok: boolean | null; step: string | null; error: string | null };
export type Meta = { build: string | null; categories: Category[]; accounts: Account[]; review_count: number; per_transaction_patterns: string[]; accounts_attention: number; sync: SyncInfo; sync_job: SyncJob };

export type Txn = {
  id: number; date: string; account_id: string; institution: string | null; account_name: string | null;
  merchant_raw: string | null; merchant_norm: string | null; amount_usd: number | null; amount_native: number; currency: string;
  category: string | null; subcategory: string | null; category_source: string | null; category_confidence: number | null;
  is_transfer: number; is_reimbursement: number; needs_review: number; review_reason: string | null; note: string | null;
};
export type TxnPage = { total: number; out_usd: number; in_usd: number; rows: Txn[] };

export type LeftToSpend = {
  month: string; income_usd: number; bills_usd: number; savings_usd: number; spent_usd: number; left_usd: number;
  planned_variable_usd: number; days_left: number | null; per_day_usd: number | null;
  over_plan: { id: string; planned_usd: number; actual_usd: number; over_usd: number }[];
};
export type Home = {
  month: string; review_count: number; sync: SyncInfo; left: LeftToSpend | null; plan_error: string | null;
  net_worth: { date: string; net_worth_usd: number; assets_usd: number; liabilities_usd: number }[];
};

export type PlanLine = {
  id: string; group: string; type: string; currency: string; planned_native: number; planned_usd: number;
  actual_usd: number; reimbursed_usd: number; variance_usd: number; pct_used: number | null;
  projected_usd: number | null; paid: boolean | null;
};
export type MonthPlan = {
  month: string; is_current: boolean; days_elapsed: number; days_in_month: number; fx_rates: Record<string, number>;
  lines: PlanLine[]; planned_net_income: number; observed_income: number; income_variance: number; uncategorized_usd: number;
  totals: Record<string, number>;
};
export type CashFlowMonth = {
  month: string; income_usd: number; bills_usd: number; spending_usd: number; savings_usd: number;
  uncategorized_usd: number; net_usd: number; savings_rate: number | null;
};
export type CashFlow = {
  start: string; end: string; income: { id: string; usd: number }[]; income_usd: number;
  categories: { id: string; bucket: string; usd: number }[]; uncategorized_usd: number;
  buckets: Record<string, number>; left_over_usd: number; months: CashFlowMonth[];
};
export type Trends = { months: string[]; series: { id: string; values: number[] }[] };
export type NetWorthPoint = { date: string; assets_usd: number; liabilities_usd: number; net_worth_usd: number; estimated: boolean; approximate: boolean };
export type NetWorth = {
  points: NetWorthPoint[]; estimated_from: string | null;
  accounts: { id: string; institution: string | null; name: string | null; role: string | null; balance_usd: number; as_of: string }[];
};

export type Series = {
  id: string; merchant: string; account_id: string; category: string | null; kind: string; cadence: string;
  interval_days: number; amount_usd: number; varies: boolean; count: number; last_date: string; next_date: string; active: boolean;
};
export type Upcoming = { days: number; items: { date: string; merchant: string; amount_usd: number; kind: string; varies: boolean; category: string | null; account_id: string }[] };
export type Projection = {
  account: string; start_balance: number | null; start_date?: string; snapshot_date?: string;
  points: { date: string; balance_usd: number }[];
  events: { date: string; merchant: string; amount_usd: number; kind: string; varies: boolean }[];
  low: { date: string; balance_usd: number } | null;
};
export type GoalProjection = {
  title: string; status: string; reason: string | null; measure: string | null; progress_source: string | null; account: string | null;
  target_amount: number | null; target_date: string | null; current_usd: number | null; current_as_of: string | null;
  monthly_flow_usd: number | null; projected_month: string | null; beyond_horizon: boolean; on_track: boolean | null; path: number[];
};
export type Goals = {
  goals: GoalProjection[];
  waterfall: { step: number; kind: string; rule: string; account: string | null; target: number | null; goal: string | null }[];
  months: { month: string; surplus_usd: number; moves: Record<string, number>; balances: Record<string, number>; unallocated_usd: number }[];
};
export type Investments = {
  as_of: string | null; total_usd: number;
  accounts: { id: string; name: string; value_usd: number; cash_usd: number }[];
  classes: { name: string; value_usd: number; share: number | null }[];
  holdings: { account_id: string; account: string; ticker: string; name: string | null; asset_class: string; quantity: number; price: number | null; value_usd: number; share: number | null }[];
  months: { month: string; deposits_usd: number; withdrawals_usd: number; dividends_usd: number; fees_usd: number; net_deposits_cum_usd: number }[];
  values: { date: string; value_usd: number }[];
  dividends_12m_usd: number; deposits_12m_usd: number; largest: { ticker: string; share: number } | null;
};
export type CardBenefit = {
  id: string; name: string; period: string; enroll: boolean; verify: boolean; note: string | null; tracked: boolean;
  amount: number; used: number; remaining: number; start: string | null; end: string | null; days_left: number | null;
  expired: boolean; available_again?: string;
};
export type CardStatus = {
  as_of: string; current_balance: number | null; credit_limit: number | null; statement_balance: number | null; statement_date: string | null;
  due_date: string | null; minimum_payment: number | null; last_payment_amount: number | null; last_payment_date: string | null;
  purchase_apr: number | null; is_overdue: number | null;
};
export type CardSummary = {
  account_id: string; name: string; has_catalog: boolean; annual_fee: number | null; anniversary: string | null;
  balance: number | null; balance_as_of: string | null; status: CardStatus | null;
  spend_month: number; spend_ytd: number; credits_ytd: number; benefits: CardBenefit[]; available_now: number;
};
export type CardOffer = {
  id: number; account_id: string; merchant: string; description: string | null; spend_min: number | null; reward_usd: number | null;
  match: string | null; added: string; expires: string | null; status: string; spent_usd: number; met: boolean; days_left: number | null;
};
export type CardAlert = { kind: "benefit" | "offer"; card: string; account_id: string; id: string | number; name: string; remaining: number | null; expires: string; days_left: number };
export type Cards = { today: string; cards: CardSummary[]; offers: CardOffer[]; alerts: CardAlert[] };
export type ManualAsset = {
  id: string; name: string; kind: string; currency: string; is_liability: boolean; note: string | null; archived: boolean;
  value_native: number | null; balance_usd: number | null; as_of: string | null; history: { date: string; value_native: number; value_usd: number }[];
};
export type RetAccount = { id: string; name: string; source: string | null; tax: string; balance: number | null; balance_as_of: string | null; monthly: number; employer_monthly: number; until_age: number | null;
  from_age: number | null; solve: boolean; schedule: { from_age: number; monthly: number; employer_monthly: number }[] };
export type RetIncome = {
  name: string; kind: string; monthly: number; start_age: number; optional: boolean; counted: boolean; years_of_service?: number; separation_age?: number;
  high3_monthly?: number; multiplier?: number; vested?: boolean; active_years?: number; reserve_years?: number; points?: number;
};
export type Retirement = {
  ready: boolean; missing: string[]; spending_from_budget: number; accounts: RetAccount[]; incomes: RetIncome[];
  target_allocation: Record<string, number> | null; allocation: { name: string; share: number | null; value_usd: number }[]; note_path: string;
  age?: number; retirement_age?: number; life_expectancy?: number; annual_spending?: number; spending_is_default?: boolean;
  real_return?: number; real_return_retired?: number; withdrawal_rate?: number; extra_monthly?: number; today_total?: number;
  at_retirement?: number; guaranteed_at_retirement?: number; need_from_savings?: number; fi_number?: number; funded_pct?: number | null;
  extra_monthly_needed?: number; extra_from_age?: number; extra_account?: string | null; include_optional?: boolean; earliest_age?: number | null; depleted_at?: number | null; success_rate?: number; runs?: number;
  years?: { age: number; total: number; income: number; withdrawal: number; balances: Record<string, number> }[];
  band?: { age: number; p10: number; p50: number; p90: number }[];
  contributions?: { total_monthly: number; by_tax: Record<string, number> };
};
export type RetirementWhatIf = { retirement_age?: number; annual_spending?: number; extra_monthly?: number; real_return?: number; include_optional?: boolean };
export type AskStatus = { logged_in: boolean; method: string | null; subscription: string | null; error?: string };
export type AskEvent =
  | { type: "session"; session_id: string; model?: string }
  | { type: "turn" }
  | { type: "text"; text: string }
  | { type: "tool"; name: string; label: string; detail: string | null }
  | { type: "done"; session_id?: string; error: string | null; final?: string };

/** POST a question and call onEvent for each server-sent event until the answer is done. */
async function askStream(question: string, session_id: string | null, onEvent: (e: AskEvent) => void, signal?: AbortSignal) {
  const r = await fetch("/api/ask", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ question, session_id }), signal });
  if (!r.ok || !r.body) {
    let detail = r.statusText;
    try { detail = (await r.json()).detail ?? detail; } catch { /* not JSON */ }
    throw new Error(String(detail));
  }
  const reader = r.body.getReader();
  const dec = new TextDecoder();
  let buf = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buf += dec.decode(value, { stream: true });
    let i;
    while ((i = buf.indexOf("\n\n")) >= 0) {
      const chunk = buf.slice(0, i);
      buf = buf.slice(i + 2);
      const data = chunk.split("\n").filter((l) => l.startsWith("data: ")).map((l) => l.slice(6)).join("");
      if (data) onEvent(JSON.parse(data) as AskEvent);
    }
  }
}

export type BankAccount = {
  id: string; name: string; type: string; role: string | null; currency: string; balance_usd: number | null; ready: boolean;
  suggested: { role: string; id: string; existing: string | null } | null;
};
export type Bank = {
  item_id: string | null; institution: string; state: "ok" | "reconnect" | "relink" | "error"; error: string | null;
  last_synced: string | null; products: string[]; accounts: BankAccount[];
};
export type Connections = { banks: Bank[]; roles: { id: string; label: string; help: string }[]; open_accounts: { id: string; institution: string; role: string }[]; test_mode: boolean; schema_error: string | null };

export type ReviewMeta = { month: string; generated_at: string; totals: Record<string, number>; has_commentary: boolean };

export type TxnEdit = { category?: string; subcategory?: string | null; scope?: "txn" | "merchant"; transfer?: boolean; note?: string };

async function call<T>(url: string, init?: RequestInit): Promise<T> {
  const r = await fetch(url, { headers: { "Content-Type": "application/json" }, ...init });
  if (!r.ok) {
    let detail = r.statusText;
    try { detail = (await r.json()).detail ?? detail; } catch { /* not JSON */ }
    throw new Error(String(detail));
  }
  return r.json() as Promise<T>;
}

export const api = {
  meta: () => call<Meta>("/api/meta"),
  home: (month?: string) => call<Home>(`/api/home${month ? `?month=${month}` : ""}`),
  transactions: (params: URLSearchParams) => call<TxnPage>(`/api/transactions?${params}`),
  edit: (id: number, body: TxnEdit) => call<{ row: Txn; changed: number }>(`/api/transactions/${id}`, { method: "PATCH", body: JSON.stringify(body) }),
  sync: () => call<{ started: boolean; status: SyncJob }>("/api/sync", { method: "POST" }),
  syncStatus: () => call<SyncJob>("/api/sync-status"),
  monthPlan: (month: string) => call<MonthPlan>(`/api/month-plan?month=${month}`),
  cashflow: (start: string, end: string) => call<CashFlow>(`/api/cashflow?start=${start}&end=${end}`),
  trends: (start: string, end: string) => call<Trends>(`/api/trends?start=${start}&end=${end}`),
  netWorth: () => call<NetWorth>("/api/net-worth"),
  recurring: () => call<{ series: Series[] }>("/api/recurring"),
  upcoming: (days = 14) => call<Upcoming>(`/api/upcoming?days=${days}`),
  projection: (days = 60) => call<Projection>(`/api/projection?days=${days}`),
  goals: () => call<Goals>("/api/goals"),
  investments: () => call<Investments>("/api/investments"),
  cards: () => call<Cards>("/api/cards"),
  markUsed: (account_id: string, benefit_id: string, amount_usd: number) =>
    call<{ ok: boolean }>("/api/cards/usage", { method: "POST", body: JSON.stringify({ account_id, benefit_id, amount_usd }) }),
  clearUsed: (account_id: string, benefit_id: string) =>
    call<{ removed: number }>(`/api/cards/usage?account_id=${account_id}&benefit_id=${benefit_id}`, { method: "DELETE" }),
  addOffer: (o: Partial<CardOffer>) => call<{ id: number }>("/api/cards/offers", { method: "POST", body: JSON.stringify(o) }),
  updateOffer: (id: number, o: Partial<CardOffer>) => call<{ updated: number }>(`/api/cards/offers/${id}`, { method: "PATCH", body: JSON.stringify(o) }),
  deleteOffer: (id: number) => call<{ removed: number }>(`/api/cards/offers/${id}`, { method: "DELETE" }),
  assets: () => call<{ kinds: string[]; assets: ManualAsset[] }>("/api/assets"),
  addAsset: (a: { name: string; kind: string; value: number; currency?: string; is_liability?: boolean; note?: string }) =>
    call<{ id: string }>("/api/assets", { method: "POST", body: JSON.stringify(a) }),
  setAssetValue: (id: string, value: number) => call<{ ok: boolean }>(`/api/assets/${id}/value`, { method: "POST", body: JSON.stringify({ value }) }),
  updateAsset: (id: string, a: Partial<Pick<ManualAsset, "name" | "kind" | "note" | "archived" | "is_liability">>) =>
    call<{ updated: number }>(`/api/assets/${id}`, { method: "PATCH", body: JSON.stringify(a) }),
  retirement: (w: RetirementWhatIf = {}) => {
    const q = new URLSearchParams(Object.entries(w).filter(([, v]) => v != null && v !== false && !Number.isNaN(v)).map(([k, v]) => [k, String(v)]));
    return call<Retirement>(`/api/retirement?${q}`);
  },
  askStatus: () => call<AskStatus>("/api/ask/status"),
  ask: askStream,
  connections: () => call<Connections>("/api/connections"),
  linkToken: (item_id?: string) => call<{ link_token: string }>("/api/connections/link-token", { method: "POST", body: JSON.stringify({ item_id: item_id ?? null }) }),
  exchange: (public_token: string) => call<{ institution: string; item_id: string; relinked: boolean }>("/api/connections/exchange", { method: "POST", body: JSON.stringify({ public_token }) }),
  reconnected: (item_id: string) => call<{ ok: boolean }>("/api/connections/reconnected", { method: "POST", body: JSON.stringify({ item_id }) }),
  setupAccount: (account_id: string, new_id: string, role: string) => call<{ id: string }>("/api/accounts/setup", { method: "POST", body: JSON.stringify({ account_id, new_id, role }) }),
  reviews: () => call<{ reviews: ReviewMeta[] }>("/api/reviews"),
  review: (month: string) => call<ReviewMeta & { markdown: string }>(`/api/reviews/${month}`),
  generateReview: (month: string, force = false) => call<ReviewMeta>("/api/reviews", { method: "POST", body: JSON.stringify({ month, force }) }),
};

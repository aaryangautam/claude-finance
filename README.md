# claude-finance

A local-first personal finance system run from [Claude Code](https://claude.com/claude-code).

Plaid pulls your transactions into a SQLite file on your own machine. Sources Plaid doesn't cover (Wise is bundled; any
other API takes a small provider class) plug in alongside it. Deterministic Python then nets
transfers between your own accounts, categorizes what it already knows and aggregates spending against a plan. Claude
handles only the parts that need judgment: categorizing merchants it hasn't seen before, interviewing you to build the
budget plan, and writing a short commentary on each monthly review. It reads small handoff files and the review
tables, never your raw transaction log. A local web app shows where everything stands, and a read-only connector lets
Claude answer ad hoc questions about your data.

> **Not financial advice.** This is a bookkeeping and planning tool. It records *your* plan and shows how your actual
> numbers compare to it. Nothing in this repo, including the bundled Claude skills, recommends securities, trades or
> asset allocations, and it isn't a substitute for a licensed professional. You alone are responsible for your
> financial decisions and for checking the numbers it produces.

**Read-only by design.** No code path can move money or place a trade. It only requests Plaid's read products
(`transactions`, with `investments` and `liabilities` optional), and provider tokens should be created read-only. The
provider contract has no method that could write anything back.

## How it fits together

```
Plaid + providers ──sync──▶ finance.db (SQLite: ground truth)
                          │  matcher → normalize → rules → merchant_map      (deterministic, `finance categorize run`)
                          ├──▶ work/uncategorized.json ──/finance-categorize──▶ work/categorized.json ──apply──┘
                          │
vault/Finance/  ◀── plan ─┤  Budget Schema.md   categories, planned amounts, account roles, savings waterfall
 (Obsidian or a           │  Goals/*.md         targets, priorities, progress source
  plain folder)           │  Reviews/YYYY-MM.md `finance review` writes the tables, /finance-review-commentary the notes
                          │  Cards/*.md, Retirement Plan.md   card benefits catalog, retirement assumptions
                          ├──▶ web app (`finance app`, localhost:8765): budget, cash flow, net worth, cards, retirement…
                          └──▶ `finance mcp`: read-only connector for Claude Desktop / Claude Code, and the app's Ask page
```

- **`finance.db`** is the only source of truth for what happened. `v_spending`, `v_budget` and `v_net_worth` are the
  views worth querying.
- **The vault Finance folder** holds the plan: what *should* happen. It's Markdown with YAML frontmatter, so an
  Obsidian vault works well, but any folder will do.
- **Claude Code skills** in `.claude/skills/` load automatically when you run `claude` in this repo:

  | Skill | What it does |
  |---|---|
  | `/finance-categorize` | Assigns schema categories to unknown merchants from `work/uncategorized.json`, then runs `finance categorize apply` |
  | `/finance-budget-schema-ingestion` | Interviews you to create or edit the Budget Schema and goal notes |
  | `/finance-investment-strategy-ingestion` | Records your own investing rules in `Investment Strategy.md` (it records rules and never recommends trades) |
  | `/finance-review-commentary YYYY-MM` | Adds 3–6 bullets of commentary to a generated monthly review, working from its tables only |

  To use the two vault skills from outside this repo (e.g. in a Claude session opened on your vault), copy their
  folders into `~/.claude/skills/`.

## Before you start: Plaid access

**Plaid.** You need a Plaid developer account ([dashboard.plaid.com](https://dashboard.plaid.com)).

- **Sandbox** is free and instant. It serves fake institutions and data, so use it to try the system end to end
  (`finance link-sandbox`, below).
- **Real bank data needs Production access.** Plaid retired its free Development environment in 2024. To reach real
  institutions you apply for Production in the dashboard: company profile, use-case questionnaire, security
  questions. Approval can take days. Plaid may treat a solo "personal use" app differently from a business, and its
  pricing, free tiers and per-Item or per-call fees change over time, so check Plaid's current terms before relying
  on it. Some large banks also need extra OAuth registration on your Plaid account before they appear in Link.
- Coverage is US/Canada/UK/EU institutions, depending on your Plaid account. This repo creates Link tokens for
  `US` only (`finance/plaid_client.py`); change `country_codes` if you need others.
- Plaid returns about 24 months of transactions at most, often less. Older history comes from the optional CSV
  importers (`finance backfill`).

**Getting your keys:**

1. Sign up at [dashboard.plaid.com](https://dashboard.plaid.com). A personal sign-up is fine for sandbox.
2. Open **Developers → Keys**. Copy the `client_id` and the **Sandbox** secret into `.env` as `PLAID_CLIENT_ID` and
   `PLAID_SECRET`, with `PLAID_ENV=sandbox`.
3. For real data, apply for Production in the dashboard. Request `transactions`, plus `investments` (holdings) and
   `liabilities` (card statements and due dates for the Cards page) if you want those pages. Once you're approved,
   swap in the **Production** secret and set `PLAID_ENV=production`. The client_id stays the same; each environment
   has its own secret.
4. You don't need a webhook or a server: the app pulls on demand, and Link runs on `localhost`. This repo sets no
   OAuth `redirect_uri`. If a bank's OAuth flow refuses to finish without one, add an allowed redirect URI in the
   dashboard and pass it in `create_link_token` (`finance/plaid_client.py`).

The access token for each linked bank is written to `.env` by the Accounts page. Never commit `.env`.

Plaid is the only required source. Everything else is optional: a [provider](#adding-a-data-source) for an API Plaid
doesn't cover, or a [CSV import](#csv-backfill-optional) for anything without an API.

## Bundled provider: Wise (optional)

The repo includes a Wise provider for multi-currency balances, e.g. rent or bills paid in another currency from Wise
balances that you top up from your US checking account. To enable it:

```toml
# config.toml
[providers.wise]
token_env = "WISE_TOKEN"
days = 90
```

- Create a **personal API token** (Wise → Settings → API tokens), read-only, and put it in `.env` as `WISE_TOKEN`.
- **EU/EEA and UK accounts (PSD2):** Wise puts balance statements behind Strong Customer Authentication. The client
  answers the `x-2fa-approval` challenge if you generate an RSA key pair, upload the public key in Wise's API token
  settings and set `WISE_PRIVATE_KEY_PATH` in `.env`. For some EU/UK residents Wise limits what personal tokens can
  read at all. If statements come back 403 even with a key, download statement CSVs from Wise and import them with
  `finance backfill wise <file>.csv`.

  Making the key pair (macOS and Linux ship `openssl`):

  ```bash
  mkdir -p ~/.config/finance && cd ~/.config/finance
  openssl genrsa -out wise_private.pem 2048
  openssl rsa -pubout -in wise_private.pem -out wise_public.pem
  chmod 600 wise_private.pem
  ```

  Upload `wise_public.pem` in Wise's API token settings (the public keys section), then put
  `WISE_PRIVATE_KEY_PATH=/Users/<you>/.config/finance/wise_private.pem` (the absolute path) in `.env`. Keep the
  private key out of the repo.
- Wise accounts get ids `wise_<currency>` when your Budget Schema has them (role `fx_hub`); otherwise they show up as
  provisional `wise:<balance id>` rows to map once.

## Setup

### Requirements

| Need | Why | Get it |
|---|---|---|
| macOS or Linux | Scheduling uses launchd (macOS) or cron (Linux) | |
| [uv](https://docs.astral.sh/uv/) | Installs Python 3.12 and every dependency into `.venv`; you don't need your own Python | `curl -LsSf https://astral.sh/uv/install.sh \| sh` |
| Plaid API keys | The bank feed ([see above](#before-you-start-plaid-access)); sandbox keys are enough to try it | [dashboard.plaid.com](https://dashboard.plaid.com) → Developers → Keys |
| [Claude Code](https://claude.com/claude-code), signed in | The skills (categorizing, building your plan, review notes), the Ask page and the connector | `npm i -g @anthropic-ai/claude-code` or the installer, then `claude` and `/login` |
| Node 20+ | **Only** to change the web UI. The built app ships in the repo | |
| Obsidian | Optional. The plan is plain Markdown, so any folder and editor work | |

### Installing the tools

1. **Command-line basics.** macOS: `xcode-select --install` (git, and a compiler some packages may want). Linux:
   your package manager's `git` and `curl`.
2. **uv:**
   ```bash
   curl -LsSf https://astral.sh/uv/install.sh | sh
   ```
   Open a new terminal, then check with `uv --version`. You don't need to install Python: `uv sync` downloads 3.12
   when the system doesn't have it.
3. **Claude Code:** install it with the official installer from [claude.com/claude-code](https://claude.com/claude-code)
   (or `npm install -g @anthropic-ai/claude-code` if you already have Node). Then:
   ```bash
   claude          # first run: type /login and sign in with your Claude account
   ```
   `claude --version` should work in a new terminal. The Ask page finds `claude` on your PATH or in
   `~/.local/bin`.
4. **Node 20+**, only if you'll change the web UI: from [nodejs.org](https://nodejs.org) or `brew install node`. Then
   `cd web && npm ci` once.
5. **Claude Desktop** (optional, for the connector): from [claude.com/download](https://claude.com/download).

Nothing else is needed: no database server (SQLite is built into Python) and no Docker. Exchange rates come from
frankfurter.app with no key, and Plaid Link loads its script from Plaid's CDN in your browser.

### Install

```bash
git clone https://github.com/aaryangautam/claude-finance.git && cd claude-finance
uv sync                                   # creates .venv with Python 3.12 and all dependencies
cp config.example.toml config.toml        # paths, payroll/transfer descriptor patterns, payback senders
cp .env.example .env                      # then fill in PLAID_CLIENT_ID and PLAID_SECRET; keep PLAID_ENV=sandbox for now
uv run finance init                       # creates finance.db and vault/Finance/ with a starter Budget Schema
```

`finance init` is safe to re-run. It applies new migrations, leaves your notes alone and reports anything wrong with
the Budget Schema and goals. Every command is `uv run finance <command>`; `uv run finance --help` lists them.

### Try it in sandbox first (about 10 minutes)

With sandbox keys in `.env`, you can run the whole loop on Plaid's fake bank before you apply for Production:

```bash
uv run finance link-sandbox               # links a test Item ("First Platypus Bank")
uv run finance app                        # open http://127.0.0.1:8765/accounts and set up its accounts
uv run finance sync all && uv run finance categorize run   # or press Sync now in the app
```

When you're ready for real data, set `PLAID_ENV=production` and your Production secret in `.env`. Then delete
`finance.db`, the `PLAID_TOKEN_*` lines in `.env` and `work/` so no sandbox data mixes in, run `uv run finance init`
again and follow the steps below.

`config.toml`, `.env`, `finance.db`, `vault/`, `work/` and `exports/` are all gitignored. Your data never leaves
your machine except as API calls to Plaid, the providers you enable and the ECB rate service (frankfurter.app).

### 1. Write your plan

Open `claude` in this directory and run `/finance-budget-schema-ingestion`. It interviews you about income,
categories (25 at most), account roles and the savings waterfall, then edits `vault/Finance/Budget Schema.md`. If you
prefer, edit the starter file by hand. Either way, check it with:

```bash
uv run finance schema
```

To keep the plan in Obsidian, point `[paths] vault_finance` in `config.toml` at your vault's Finance folder.

### 2. Link accounts

```bash
uv run finance app            # http://127.0.0.1:8765/accounts
```

Click **Connect a bank**, search for any bank, card or payment app and sign in to it in Plaid's window. Plaid reports
which institution you signed in to, and that names the connection and its `PLAID_TOKEN_<NAME>` key in `.env`. Each new
account then asks what it is:

- **An account already in your plan.** Pick its Budget Schema id (your main checking account is always one of these).
- **Not in the plan yet.** Say what it's for and give it a short name. **Save account** adds one line to the `accounts:`
  list in your Budget Schema note and leaves the rest of the note alone.

Transactions are imported once the last account of a bank is saved. In the terminal, `uv run finance accounts map
plaid:<id> checking` does the same for an id the note already has.

**One connection per institution.** A connection that works is never replaced, and one bank's token never overwrites
another's. If linking fails partway, nothing is saved. If a connection is lost (its token is gone or Plaid no longer
accepts it), the page says **Disconnected**; **Connect again** keeps the accounts, history and categories, and the next
sync matches Plaid's new transaction ids to the rows you already have. The exception is a bank with investment history:
it can't be moved to a new connection yet, and the page says so without changing anything.

In sandbox you can skip the browser:

```bash
uv run finance link-sandbox   # links Plaid's "First Platypus Bank" test Item
uv run finance accounts list  # its accounts, as plaid:<id> until they're set up
```

In Production, Link asks to share `investments` and `liabilities` where the institution supports them. Those
products (holdings, and card statements and due dates for the Cards page) must also be enabled for your app in the
Plaid dashboard. Transactions work without them.

### 3. First sync and categorization

```bash
uv run finance sync all                   # Plaid + every enabled provider (or: sync plaid, sync <provider>)
uv run finance categorize run             # transfers, rules, known merchants; unknowns → work/uncategorized.json
```

Then, in Claude Code:

```
/finance-categorize
```

Claude assigns a category to each unknown merchant and runs `finance categorize apply`. Merchants it isn't sure about
(confidence below `unclear_threshold`) wait for you:

```bash
uv run finance categorize unclear
uv run finance categorize correct "Merchant Name" groceries      # permanent, per merchant
uv run finance categorize correct --txn 123 travel               # one transaction (Zelle/Venmo, split paybacks)
uv run finance categorize transfer --txn 456                     # a move between your own accounts
```

Expect to spend a while on the first pass, tuning `config.toml` (`[income] payroll_patterns`,
`[matcher.transfer_patterns]`) until your pay is recognized and card payments stop showing as spending. After
that, each month needs only a handful of decisions.

### 4. Plan, forecast, review

```bash
uv run finance plan                       # this month: planned vs actual per category, pace, paid flags
uv run finance forecast --months 6        # cash flow, projected hub balance, waterfall, goal projections
uv run finance review 2026-10             # writes vault/Finance/Reviews/2026-10.md (tables only)
```

Then run `/finance-review-commentary 2026-10` in Claude Code.

### 5. Schedule it

```bash
uv run finance install-schedule --dry-run # show the launchd jobs for this checkout
uv run finance install-schedule           # macOS: daily 06:30 sync + categorize run, weekly Sunday snapshot
uv run finance install-schedule --cron    # Linux: print equivalent crontab lines
```

Times and the job label prefix live in `config.toml [schedule]`, and logs go to `~/Library/Logs/finance-*.log`. The
scheduled jobs never call an LLM. Unknown merchants pile up in `work/uncategorized.json` until you next run
`/finance-categorize`. `finance install-schedule --uninstall` removes the jobs.

The web app isn't scheduled. Start it with `uv run finance app` whenever you want to look, and stop it with Ctrl-C.

### 6. Optional extras

Turn these on when you want them. Each is independent:

| Feature | Setup |
|---|---|
| **Cards page: benefits** | Copy `examples/Cards/Example Travel Card.md` to `vault/Finance/Cards/<Card name>.md`, one per card. Set `account` to the card's Budget Schema id, then replace the benefits with your card's current terms. Keep `verify: true` on anything you haven't confirmed. Statement balances and due dates need only Plaid `liabilities` |
| **Retirement tab** | Copy `examples/Retirement Plan.md` to `vault/Finance/Retirement Plan.md` and fill in the placeholders. The tab lists anything still missing |
| **Manual assets** | Net worth page → *Manual assets & debts*: a car, property, a 401(k) that isn't linked. Give the Retirement Plan a `manual:<id>` source to use one there |
| **Ask page** | Nothing to set up if `claude` is installed and signed in. Questions count toward your Claude plan ([details](#the-ask-page-how-billing-works)) |
| **Claude Desktop / Claude Code connector** | One command or one config entry ([below](#the-connector-mcp-for-claude-desktop-and-claude-code)) |
| **Facts Claude should know about you** | `[assistant] context` in `config.toml`, or a vault note `About Me.md` |
| **Wise or another API** | [Bundled Wise provider](#bundled-provider-wise-optional), or [add a provider](#adding-a-data-source) |
| **History older than Plaid's** | [CSV backfill](#csv-backfill-optional) |

### Keeping it up to date

```bash
git pull && uv sync && uv run finance init  # new code, dependencies and migrations; your data is untouched
uv run finance install-schedule             # only if the scheduled commands changed (it rewrites the jobs)
```

Your data, config and notes are gitignored, so `git pull` never touches them.

### Troubleshooting

| Symptom | Fix |
|---|---|
| The header says a bank needs attention, or `finance status` shows `login_required` | Accounts page → **Sign in again** (the bank wants a new login) or **Connect again** (the connection is gone) |
| Linking failed with "database is locked", or a bank stopped syncing right after you linked another one | A bug in versions before the Accounts page rebuild: a label picked twice overwrote the first bank's token. Update, restart `finance app`, then **Connect a bank** and sign in to the bank that stopped. Its accounts and history are kept |
| Accounts listed as `plaid:<id>` / UNMAPPED | Set them up on the Accounts page (or `finance accounts map` to a Budget Schema account id), so roles and transfers work |
| Card payments or transfers counted as spending | Add their descriptors under `[matcher.transfer_patterns]` in `config.toml`, then `finance categorize run --rematch` |
| Payment app (Venmo, PayPal) payments counted twice | Link the app and give it the `p2p` role. If the bank or card line doesn't contain the app's `institution` name from the Budget Schema, add its wording to `[matcher] p2p_funding_patterns` |
| Pay not recognized as income | `[income] payroll_patterns` in `config.toml` |
| A bank doesn't appear in Link | Some large banks need OAuth registration on your Plaid account first; check the institution's status in the Plaid dashboard |
| Ask page: "Claude Code CLI not found" or "not signed in" | Install Claude Code, run `claude`, then `/login` |
| Connector doesn't show up in Claude Desktop | Use absolute paths in the config (`which uv`) and fully quit and reopen Desktop |
| Scheduled sync didn't run | `~/Library/Logs/finance-sync.log` (macOS); `finance install-schedule --dry-run` shows what's installed |
| Header says "Data is out of date" | Press **Sync now**, or check the log above for the error |

## The web app

```bash
uv run finance app            # http://127.0.0.1:8765
```

The app is a React build that ships inside the Python package, so you don't need Node to run it. It only listens
on 127.0.0.1.

| Page | What it shows |
|---|---|
| **Home** | Left to spend this month and the review inbox (what needs a decision) |
| **Transactions** | Search and filter everything. Fix a category for one transaction or for the merchant every time, mark a transfer, add a note |
| **Review** | The unclear queue: uncategorized merchants, low-confidence guesses, unmatched transfer legs |
| **Budget** | Plan vs actual per Budget Schema category, with pace for the rest of the month |
| **Cash flow** | Income, spending and saving by month. Trends per category |
| **Net worth** | Balances over time, including history rebuilt from transactions before the first snapshot (marked estimated), and manual assets |
| **Recurring** | Detected bills, subscriptions and pay, with the projected checking balance for the next 60 days |
| **Goals** | The savings order, where the next 6 months' surplus goes, and progress on each goal note |
| **Reviews** | Generated monthly reviews. Generate a new one here |
| **Investments** | Value, holdings by class, uninvested cash, deposits and dividends |
| **Cards** | Statement balance and due date, benefit credits used vs available this period, merchant offers |
| **Retirement** | A projection of your Retirement Plan note: balances by age, target, gap, Monte Carlo band, what-ifs |
| **Ask** | Questions in plain English, answered by Claude from your data (see below) |

The **Accounts** page (`/accounts`) connects banks through Plaid, says in plain words what each one needs, and sets up new
accounts. The app's only writes are categories, transfer marks, notes, card offers and credit usage, manual asset
values, bank connections (tokens go to `.env`) and new lines in the Budget Schema's `accounts:` list. Nothing in it can
move money.

Every page's header shows how fresh the data is and has a **Sync now** button, which runs `finance sync all` and then `finance categorize run` in the
background. If one bank fails, the others still sync, providers still run and
categorization still happens; the page says which one needs you. Network calls have timeouts, so an unattended run that wakes up offline fails cleanly instead of hanging.

### Cards

Plaid's `liabilities` product supplies statement balance, due date, minimum payment and APR. The **benefits
catalog** comes from you: one vault note per card in `Finance/Cards/<Card>.md`, listing each credit, its amount and
period, and the text of the statement credit the issuer posts. Usage is read from those credits. Credits that never
show up on a statement (e.g. cash in a partner app) are marked used by hand. Card terms change often, so mark any
amount you haven't confirmed with `verify: true`. The page flags those amounts.
`examples/Cards/Example Travel Card.md` is a template. Merchant offers aren't readable from any bank API: add the ones
you enroll in on the page, and it tracks qualifying spend.

### Manual assets and retirement

**Manual assets** (Net worth page) cover what no feed reports: a car, property, an unlinked 401(k), a loan to family.
Each value is dated, and net worth uses the value that was current on each date.

The **Retirement** tab projects the vault note `Retirement Plan.md` (template: `examples/Retirement Plan.md`): birth
year, retirement age, spending, return assumptions and accounts. Accounts take their balance from a linked account or
a `manual:<id>` asset, with contribution schedules by age and an optional future employer plan that the page solves
the gap for. Income can be Social Security or other fixed income. Optional pension formulas are built in (a
final-pay "high-3" pension and a points-based reserve pension) for those they apply to; none is assumed. Everything is
in today's dollars and taxes aren't modeled. The tab shows the consequences of your own assumptions. It is not advice.

## Ask Claude, and connecting Claude

### The Ask page: how billing works

The **Ask** page runs the Claude Code CLI already on your machine (`claude -p`). It doesn't call the Anthropic API
itself and doesn't need an API key:

- It uses your own `claude` login, so questions count toward **your Claude plan's usage**, the same as a Claude Code
  session. Before launching the CLI, the app strips `ANTHROPIC_API_KEY`, `ANTHROPIC_AUTH_TOKEN`, `ANTHROPIC_BASE_URL`
  and the Bedrock/Vertex switches from its environment, so a stray key in your shell can't silently move the cost to
  an API account. If your `claude` login itself is an API (Console) account, usage is billed there.
- The CLI runs with **only** the Finance connector (`--strict-mcp-config`), **no** built-in tools (no shell, no file
  edits, no web) and `dontAsk` permissions. It can read your finance data and nothing else.
- If the CLI isn't installed or signed in, the page says so. Run `claude`, then `/login`.
- Your questions, and the query results Claude reads to answer them, go to Anthropic like any other Claude
  conversation. Everything else stays local.

### The connector (MCP) for Claude Desktop and Claude Code

`finance mcp` is a read-only MCP server (stdio). It offers `query` (one SELECT statement, run on a read-only
connection with an authorizer that denies every non-read operation; 500-row cap), the summaries the app shows
(`month_plan`, `cash_flow`, `net_worth`, `recurring`, `goals`, `investments`, `cards`, `retirement`), `schema`, and
`list_notes` / `read_note` for the vault Finance notes.

Claude Code (user scope, so it works from any folder):

```bash
claude mcp add --scope user Finance -- uv run --directory /absolute/path/to/claude-finance finance mcp
```

Claude Desktop: add this to `claude_desktop_config.json` (Settings → Developer → Edit Config), using absolute paths
(`which uv` gives the first one), then restart the app:

```json
{
  "mcpServers": {
    "Finance": {
      "command": "/absolute/path/to/uv",
      "args": ["run", "--directory", "/absolute/path/to/claude-finance", "finance", "mcp"]
    }
  }
}
```

**Telling Claude about yourself.** Nothing about you is built in. Facts Claude should know when answering (e.g. "my
card annual fees are waived", "rent is paid in EUR, pay in USD") go in `[assistant] context` in `config.toml`, or in
a vault note `About Me.md` in the Finance folder. Both the Ask page and the connector include them.

## Money-flow model (read this before linking)

The transfer matcher works from the account `role`s in the Budget Schema and assumes a **single-hub** setup:

- **Exactly one `hub`** account: the checking account your pay lands in and transfers leave from. The schema
  parser rejects zero or several.
- Every other account is matched **against the hub**:
  - `credit`, `savings`, `fx_hub`: both legs hidden as an internal transfer.
  - `ira`, `brokerage`: both legs hidden, and the hub leg gets the allocation category whose `account:` names that
    account, so the budget view shows that the contribution happened. Deposits Plaid reports only as investment
    contributions are matched too.
  - `liability`: the hub payment stays visible as the `debt_*` expense, and only the loan-side receipt is hidden.
    Same-day principal and interest lines are summed first.
- **`fx_hub`** accounts (multi-currency balances such as Wise, one account per currency) also net with each other
  (currency conversions), with an allowance of 1.5% for conversion fees.
- **`p2p`** accounts (payment apps such as Venmo): a payment funded by your bank or card appears twice, once in the app and
  once as a funding line on a bank account or card. The line is found by the app's `institution` name, with the same amount
  to the cent within `window_days`, and hidden; the payment in the app counts, because it says who and what for. A line
  with no matching payment goes to review. `[matcher] p2p_funding_patterns` covers lines that don't name the app. Money you receive is a payback to net against a category,
  never income, and money moved between the app's balance and a bank is a transfer. Each payment is categorized on its own.
- **Not handled automatically:** transfers between two non-hub accounts (a card paid from savings, brokerage → IRA),
  two checking accounts, or a partner's joint account. Mark those with `finance categorize transfer --txn <id>`, or
  give the second checking account the `savings` role if money only moves hub ↔ it.
- Hub outflows whose description matches `[matcher.transfer_patterns]` but find no counterpart go to the review queue
  instead of being counted as spending.

Amounts are converted to **USD** internally (`amount_usd`, ECB rates). A non-USD household can use the system with
care, but the base-currency handling hasn't been tested outside USD.

## Adding a data source

Plaid covers most US banks, cards and brokerages, but not everything: non-US banks, multi-currency or crypto accounts,
pension portals, an employer's stock plan. Anything with an API you can read plugs in as a **provider**: a class that
turns that API's responses into plain records. The rest of the system treats its rows like Plaid's. Transfers are
matched by account role, categorization runs on the description, FX uses the provider's own rate when it reports one,
and the weekly snapshot records its balances.

1. Write the class. It can live anywhere importable from the repo root, for example `my_providers/neobank.py`:

   ```python
   import requests
   from finance.providers import Provider, ProviderAccount, ProviderBalance, ProviderTransaction

   class NeobankProvider(Provider):
       institution = "Neobank"

       def _get(self, path, **params):
           r = requests.get(f"https://api.neobank.example{path}", params=params, timeout=30,
                            headers={"Authorization": f"Bearer {self.secret('token_env')}"})
           r.raise_for_status()
           return r.json()

       def accounts(self):
           return [ProviderAccount(external_id=a["id"], name=a["name"], type="checking", currency=a["currency"])
                   for a in self._get("/accounts")]

       def transactions(self, start, end):
           for a in self._get("/accounts"):
               for t in self._get(f"/accounts/{a['id']}/transactions", since=start.isoformat(), until=end.isoformat()):
                   yield ProviderTransaction(
                       external_id=t["id"], account_external_id=a["id"], date=t["booked_on"],
                       amount=t["amount"],              # signed: > 0 = money INTO the account
                       currency=a["currency"], description=t["description"],
                       counterparty=t.get("counterparty_name"),
                   )

       def balances(self):
           return [ProviderBalance(a["id"], a["balance"], a["currency"]) for a in self._get("/accounts")]
   ```

2. Enable it in `config.toml`. The table name becomes the source tag and the prefix of provisional account ids, and
   every key other than `module` and `enabled` is available as `self.settings`:

   ```toml
   [providers.neobank]
   module = "my_providers.neobank:NeobankProvider"
   token_env = "NEOBANK_TOKEN"     # the token itself goes in .env
   days = 60                       # default window for `finance sync neobank`
   ```

3. Run `uv run finance sync neobank`, then map the new `neobank:<id>` accounts to Budget Schema ids
   (`finance accounts map neobank:<id> <schema id>`, or the Accounts page). A provider can skip that step by setting
   `suggested_id` on an account whose id the schema already uses.

The contract, from `finance/providers/base.py`:

| Method | Returns | Notes |
|---|---|---|
| `accounts()` | `ProviderAccount(external_id, name, type, currency, suggested_id=None)` | `external_id` must be stable |
| `transactions(start, end)` | `ProviderTransaction(external_id, account_external_id, date, amount, currency, description, counterparty=None, amount_usd=None, fx_rate_to_usd=None, pending=False, raw={})` | Re-syncing the same `external_id` updates the row. Report posted transactions. Include `amount_usd`/`fx_rate_to_usd` only when the API knows the real conversion. |
| `balances()` | `ProviderBalance(account_external_id, balance, currency)` | Liabilities negative |
| `holdings()` *(optional)* | `ProviderHolding(account_external_id, ticker, quantity, price, value_usd, name=None)` | Defaults to none |

A provider never touches the database, so it's easy to test with canned responses. `tests/fake_provider.py` is a
complete example. `finance/providers/wise.py` is a real one, including request signing. If something has no API at
all, use a CSV adapter instead.

## CSV backfill (optional)

```bash
uv run finance backfill generic exports/bank.csv --account checking --dry-run
```

`generic` reads a Date / Description / signed Amount file (negative = money out). The named adapters (`usaa`,
`chase`, `amex`, `robinhood`, `wise`) encode those institutions' export layouts and sign conventions. Adding one is a
~20-line module in `finance/ingest/csv_backfill/` registered in `PARSERS`. Imported rows are deduplicated against Plaid
rows. Run `finance categorize run --rematch` afterwards so transfers are matched across the full history.

## Development

```bash
uv run pytest
cd web && npm ci && npm run build         # after changing web/src: rebuilds finance/app/web_dist (committed)
```

While working on the UI, run `uv run finance app` in one terminal and `cd web && npm run dev` in another. Vite
serves on :5173 and proxies `/api` to the app.

`CLAUDE.md` documents the data model, sign convention, views and standing rules for Claude Code sessions in this repo.
Schema changes go in a new `migrations/NNN_*.sql` file. Never edit `001_init.sql`.

## License

[MIT](LICENSE).

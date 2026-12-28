# Paper-trading engine

`qlib_bist/paper_trading/` runs six virtual portfolios per market on daily data. The user guide is in Turkish: [kullanim.md](../paper-trading/kullanim.md). Nothing here can reach a broker, and the package imports no network client; US prices come from the existing Twelve Data adapter.

| Module | Task |
|---|---|
| `clock.py` | Sessions in real time from the official calendars, with the exchange's time zone |
| `updates.py` | Authorised data in: a watched folder, or Twelve Data for the US |
| `market.py` | Data cut at the last finished session; freshness, completeness, jumps, universe, labels |
| `strategies.py` | The six rules, frozen configurations, training and loading of models |
| `execution.py` | Fill of one order at the open |
| `engine.py` | The cycle, halts, portfolio versions |
| `database.py` | SQLite schema, transactions, migrations, backup |
| `readiness.py` | What a data set is good enough for |
| `monitoring.py` | Start of the evaluation, sessions that count, ratios, reliability of the jobs |
| `scheduler.py` | Jobs, locks, retries, recovery |
| `reports.py` | Structured reports; `ReportSink` is the interface for later channels |
| `demo.py`, `__main__.py` | Offline demo and Turkish command line |

## Timing

For session S, in one transaction per portfolio:

1. Cash due by S settles.
2. Corporate actions of S take effect.
3. Orders approved before the open of S are filled at that open.
4. The portfolio is valued at the close, and risk is measured. This can trigger the halt.
5. Only if S is the newest finished session and the next one has not opened: signals, targets, risk review, orders for the next session.

Consequences:

- A decision uses closes up to S and trades at the open of S+1. A test replaces all later prices and expects identical orders.
- A missed session is accounted for later but never traded with hindsight. What was left of an older decision is calculated again.
- The rest of a decision, for example because of the daily turnover limit, is proposed and reviewed again for up to five sessions, then dropped.
- A crash changes nothing; a repeated run finds nothing to do.

With wide limits, the account equals that of `backtesting.simulate` to the last digit. A test checks this.

## Data rules

- Without permitted prices the market is `DATA_UNAVAILABLE`. Data of another market are refused.
- A session is used when at least 90% of the shares that traded before have a price, or a person has confirmed it.
- A move beyond the price limit (25% in the US) without a recorded corporate action stops every portfolio that holds the share, until the action is added or the move is confirmed. Other portfolios avoid the share.
- Price rows with errors are left out and reported. Changes of past prices and late corporate actions are reported; past valuations stay as they were.
- Synthetic and real data use separate folders and databases, and each refuses the other.

## Versions and models

A configuration holds the rule, costs, risk limits, model version and file digest, and `RULES_VERSION`. Its SHA-256 is compared in every cycle. **Raise `RULES_VERSION` with any change that alters decisions, orders or fills**: running portfolios then stop and ask for a new version.

Models are trained once, when a portfolio is created, on everything known at that moment, and stored as numbers. Settings are the ones selected on US validation years before 2021, also for BIST, where nothing was selected yet. All model portfolios have the purpose `RESEARCH`; `VALIDATED` needs a model with that status. A suspended or retired model makes no new decisions.

The equally weighted portfolios hold the 25 most traded shares rather than all, because 10,000 USD cannot buy one share of everything.

## Prospective evaluation

**The user starts it.** Data alone open no portfolio. `izlemeyi-baslat`, or the button in the dashboard, asks for a written approval and refuses data that are synthetic, out of date, incomplete or below the training level of `readiness.py`. The approval is stored per market in the database and in the audit log.

**What counts.** A session counts towards the 126 if real prices were processed before the next session opened. A session caught up later is valued but not traded, and shown as missed. So is one that nobody processed. The demo and any replay count 0.

The evaluation begins with the first session after a version is created. `degerlendirme` and every report show, for each version (the command also for closed ones):

- sessions so far out of the required 126
- missed sessions
- return after costs, benchmark, largest drawdown, costs
- volatility, Sharpe and Sortino ratio, from 20 sessions on, with a risk-free rate of 0
- approximate 95% interval of the yearly difference to the benchmark, from 20 sessions on. It ignores dependence between days and is a rough guide
- data problems, risk warnings and rejected orders
- for models: rank correlation of decisions whose 20 sessions are over, and drift. Drift is the largest population stability index of an input, last 60 sessions against training; the limit of 0.25 comes from [governance](governance.md)

Reports are written every day, week and month, and state how many of the daily jobs were completed, repeated or failed.

**Time alone validates nothing.** No code path promotes a model. `VALIDATED` needs every requirement in `governance.assess`, a recorded reason, and for a portfolio also a written review, which goes into the audit log. Valuations, signals and fills cannot be changed or deleted, so the history of a version survives its replacement.

## A redundant check

`_Portfolio.process` refuses orders if `session != latest_ready(now)` **or** `now >= opens(next session)`. Removing the first half changes nothing: if a newer session is already finished, the next session has opened, so the second half is true as well. A test proves this order of events for every session in both calendars. The first half stays because it states the rule directly and would still hold if the ready times were changed.

## Database

`var/paper/paper.db`. Unique keys prevent a second decision, order or fill for the same session. Triggers refuse changes to audit, signals, fills, transactions, valuations and risk events. `dogrula` compares cash and holdings with the sum of all transactions. An older schema is copied before it is migrated, and a file from a newer version is refused. Credentials are never stored.

SQLite triggers protect against mistakes, not against someone who edits the file on purpose.

## Limits

- One price per day. No intraday losses, stop orders, order book or partial fills beyond the volume limit.
- Commission and slippage are assumptions. Dividends are gross. Taxes, except as part of the assumed costs, are ignored.
- Mergers and demergers stop the market. A delisted share stays at its last price and blocks purchases of that portfolio.
- US splits have to be added by hand to `corporate_actions` of the reference folder; until then the share is blocked by the jump rule.

# Dashboard

A local Streamlit application in `qlib_bist/dashboard/`, started with `panel.cmd`, which offers a menu. The user guide is [in Turkish](../panel/kullanim.md).

It displays what other packages have calculated and calls the functions behind `bot.cmd`. The core never imports it, so everything works without Streamlit; a test enforces this.

## Modules

| Module | Task |
|---|---|
| `__main__.py` | Command line, lock against a second panel, Streamlit settings |
| `app.py` | List of pages, choice of the mode, frame around every page |
| `workspace.py` | The three modes with their folders, database and clock |
| `queries.py` | Reads the database and existing results into tables. No writing |
| `indicators.py`, `charts.py` | RSI, MACD and Plotly figures, for looking only |
| `actions.py` | Everything a button can do, with all checks |
| `jobs.py` | One slow job at a time; one-use tickets for confirmations |
| `process.py` | Starts the bot as a separate program, and the dashboard from the menu |
| `menu.py` | The start menu. Starting and stopping the bot needs a typed `EVET` |
| `ui.py`, `theme.py`, `frame.py` | Building blocks, colours, common parts of the pages |
| `views/` | One file per page |

`QLIB_BIST_VAR` can point the runtime directory somewhere else, for tests and trials. The default is `var/`.

## Decisions

**Modes.** Real BIST, invented BIST demo and US data are separate. The demo has its own directory and database below `var/paper/demo`. Every action opens the database through `Workspace.write()`, which refuses a database with the wrong kind of prices. Without permitted data a page shows `DATA_UNAVAILABLE`, never a substitute.

**Reading.** Pages use `ReadOnlyDatabase`. It opens the file read-only, creates nothing and shows an older version from an upgraded copy in memory. Looking at a page therefore cannot change a portfolio.

**Exactly once.** Streamlit runs the whole page again after each click. Three things prevent double work:

1. A confirmation dialog holds a ticket that is good for one action.
2. Slow work goes through `JOBS`, which refuses a second job while one runs.
3. The bot's own file locks and its unique keys per session apply as on the command line.

**Independent bot.** The start button runs the fixed command `python -m qlib_bist.paper_trading baslat` in a process of its own. The bot continues when the dashboard ends, and the dashboard finds it again through its lock.

**Data onboarding.** The data page lists the needed files, writes an empty template, judges a folder without saving anything, and imports it as a job with progress. The levels and limits are in `paper_trading/readiness.py`.

**Trial of an imported model.** `models/trial.py` ranks invented shares with it. The page calls the result a synthetic trial; nothing is saved.

**No new figures.** Performance comes from `backtesting` and `paper_trading.monitoring`, risk from `risk`, reports from `paper_trading.reports` and `intelligence`. Strategies keep a fixed order and are not ranked. Portfolios younger than 20 sessions get no yearly figures. Paper trading and past simulations are never in one table.

## Security

See [findings and rules](../security/findings.md#dashboard).

## Adding a page

1. Write `views/<name>.py` with `show(frame)`.
2. Add it to `PAGES` in `app.py`. The tests then open it in the demo and in real BIST mode.
3. Pass text from outside through `ui.html`, `ui.escape` or `ui.plain`.
4. Put anything that writes into `actions.py`, call `_real(ws)` if the demo must not do it, and test it there.

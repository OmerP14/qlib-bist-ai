# Baseline strategies

Simple, fixed rules that any later model has to beat. Implemented in `qlib_bist/strategies/`.

| Rule | Holds | Trades |
|---|---|---|
| Equal-weight, buy and hold | Every share | Once, at the start |
| Equal-weight, monthly | Every share | First session of each month |
| Momentum 12-1, top 3 | The three shares with the highest 12-month return, ignoring the latest month | First session of each month |
| Above 200-day average | Shares above their average; the rest stays in cash | First session of each month |

The parameters are common textbook values. They were not tuned on our data and should stay unchanged, or the comparison loses its meaning.

## Running

```powershell
.venv\Scripts\python.exe -m qlib_bist.strategies us-test10 --start 2025-02-03 --end 2026-12-23 --buy-rate 0.001 --sell-rate 0.001 --cost-source "assumed"
```

- The snapshot must have been exported first; see [import](../data/import.md).
- Costs have no defaults. State your broker's rates, or say that they are assumed.
- Momentum needs 253 sessions of prices before `--start`.
- `--end` must be before the last session of the data.
- The first line of the output says whether the universe is biased. Quote it with every figure.

## Assumptions

- A decision uses closing prices up to the previous session. The trade happens at the close of the current session.
- 95% of the portfolio is invested. The rest covers costs and price changes between decision and trade. Cash earns nothing.
- Whole shares only. Any order size is filled at the closing price: there is no slippage or volume limit.
- **BIST price limits:** nothing is bought at the upper limit or sold at the lower one. The order is not repeated until the next month.
- Settlement is not simulated. These rules never go short or borrow, so it does not affect them.
- Price steps are not simulated. Closing prices already lie on them.
- A share that is delisted while held keeps its last price in Qlib. Check such cases by hand.
- Without dividends in the data, returns are price changes only.

There is no comparison with an index yet, because index levels need licensed data. Compare the rules with equal-weight, buy and hold.

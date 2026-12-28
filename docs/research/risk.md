# Risk engine

`qlib_bist/risk/` reviews every paper order before it is simulated. It does not know predictions or signals, and it can reduce or reject any order. What it cannot check, it rejects.

The [paper-trading engine](paper-trading.md) passes every order through it. `limit_weights` can also be applied to decisions before `simulate`.

## Profiles

These are configurable research assumptions, not investment recommendations. The first three rows were chosen by the user; the others are assumptions of this project.

| Limit | Conservative | **Balanced (default)** | Aggressive research |
|---|---|---|---|
| Position | 5% | 10% | 15% |
| Sector | 20% | 30% | 40% |
| Minimum cash | 20% | 10% | 5% |
| Drawdown from the highest value | 10% | 15% | 25% |
| Daily loss | 2% | 3% | 5% |
| Single order | 5% | 10% | 15% |
| Daily turnover | 20% | 40% | 60% |
| Yearly volatility above which positions shrink | 40% | 60% | 80% |

For all profiles: at most 1% of the average daily volume, correlation above 0.8 counts as one group, prices from the latest session only, and 60 sessions of returns before a first purchase. Change a value with `dataclasses.replace(PROFILES["balanced"], ...)`.

## Rules

| Rule | Purchase | Sale |
|---|---|---|
| Emergency halt active | Rejected | Rejected |
| Price missing or not from the latest session, volume unknown | Rejected | Rejected |
| More than is held (short selling) | n/a | Rejected |
| More than 1% of the daily volume | Reduced | Reduced |
| Drawdown or daily loss limit broken | Rejected | Allowed |
| Value of any holding unknown | Rejected | Allowed |
| Sector unknown, or less than 60 returns | Rejected | Allowed |
| Position, sector, correlated group, cash, order size, turnover | Reduced to the limit | Allowed |
| Money from sales that has not settled | Cannot be spent | n/a |

- Sales are reviewed first, and every decision counts for the next one. Sales of a round cannot pay for its purchases.
- Commission and slippage are part of the cash check.
- An unknown correlation counts as a high one.
- Every decision has a code and a Turkish explanation.

## Emergency halt

`HaltSwitch` stores its state in a file, `HALTED.json`. `assess` activates it when the drawdown limit is broken; it can also be activated by hand. It survives restarts, does not end when prices recover, and counts as active if the file is damaged. Only `release(reason)` ends it, which a person has to decide. Both events are logged. The paper-trading bot keeps the same kind of halt in its database: one for all portfolios and one for each.

## Example

```python
from qlib_bist.backtesting import ASSUMPTIONS, market_history
from qlib_bist.risk import HaltSwitch, Order, RiskEngine, market_view

view = market_view(market_history(data), session, sectors={"THYAO": "Ulaştırma"})
engine = RiskEngine(ASSUMPTIONS["BIST"], halt=HaltSwitch(paths.risk))
for decision in engine.review([Order("THYAO", 100)], state, view):
    print(decision.explanation)
```

## Limits of this engine

- **Risk is measured once a day**, after the close. Losses during the day are not seen, and a halt cannot act before the next session.
- A halt stops sales too. Nothing is ever sold automatically, because the price would have to be invented.
- **Limits are not guarantees.** They are checked at the last close. The next open can be far away, and at a BIST price limit a sale may be impossible. Stop orders have the same problem, which is why none are simulated.
- Volatility and correlation describe the past and rise in a crisis.
- Sectors must be supplied; no permitted source for BIST sectors has been found yet.
- Returns are adjusted for splits, not for dividends.

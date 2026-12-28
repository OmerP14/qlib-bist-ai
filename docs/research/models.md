# Return-ranking models

**Status of all current models: UNVALIDATED** (see [governance](governance.md)). They have shown no skill that chance or volatility could not explain.

`qlib_bist/models/` estimates which shares will do better than the average of the universe over the next 5 or 20 sessions.

## Running

```powershell
.venv\Scripts\python.exe -m qlib_bist.models select us-77 --years 2013 2020
.venv\Scripts\python.exe -m qlib_bist.models evaluate us-77 --years 2021 2026 --benchmark SPY
.venv\Scripts\python.exe -m qlib_bist.models signals us-77 --horizon 20
```

Models trained on Google Colab are added with `import`, tried on invented prices with `try`, then used with `signals --model`; see the [Colab guide in Turkish](../colab/kurulum.md).

Results are written to `var/research/<snapshot>/` and never replaced. `evaluate` refuses to run a second time on the same data. Deleting its result and trying other settings would turn the test years into validation years.

## Inputs

| Group | Number | Content |
|---|---|---|
| Alpha158 | 157 | Qlib's set: candles, momentum, volatility, moving averages, trend, volume. Without `VWAP0`, because our US data has no traded value |
| Slower measures | 12 | Momentum up to 12 months, 200-day trend, distance from the 52-week high, volatility, traded value |
| Ranks | 12 | Position of each slower measure among all shares that day |
| Relative strength | 4 | Return minus the median share that day |

- Slower measures, ranks and relative strength (28 inputs) are also computed without Qlib in `models/panel.py`. Colab uses these, and tests confirm that both ways agree.
- A share is used after 252 sessions of history.
- Qlib's adjusted prices keep splits out of inputs and labels.
- Limits for outliers, medians for gaps, means and spreads are learnt from the training rows of each fold only.

## Label

Return from the open of the **next** session to the open 5 or 20 sessions later, minus the average of all shares. The models therefore rank shares; they say nothing about the direction of the market.

## Models

Linear regression, ridge regression, random forest and histogram gradient boosting, all from scikit-learn, which was already installed. There are seven configurations in total. They were fixed before any result was seen.

- Random seeds are fixed. Training twice gives the same predictions.
- Early stopping is off, because scikit-learn would hold out random rows.
- **Fitted models are never pickled.** Training again takes seconds, and `model_version` identifies the data, settings and library versions. `models/portable.py` can write the four families as plain numbers in JSON.
- **LightGBM is not used.** CVE-2026-92786 affects every release up to the current 4.7.0 and has no fix. It is triggered by manipulated model files, so training our own models would probably be safe. But the package would fail our dependency audit, and scikit-learn offers the same kind of model.

## Model files

| Property | How |
|---|---|
| Cannot run code | JSON with coefficients or tree tables; predictions are computed with NumPy |
| Same predictions | Checked before the file is written. Models trained with Colab's library versions gave the same predictions here, within 2e-17 |
| Integrity | SHA-256, which must be copied from where the model was exported, not from the file |
| Contents | Every number, node and name is checked, even if the digest is right |
| Status | Always UNVALIDATED on import, whatever the file says |

ONNX, skops and safetensors were considered. They would add a dependency for what these small models do not need.

## Roadmap for further models

A more complex model is not assumed to be better. The order is: permitted BIST data with historical members, then the basic models, then the following, each counted as another trial.

| Model | State | Condition |
|---|---|---|
| Linear, ridge, random forest, gradient boosting | Implemented, UNVALIDATED | |
| Ensemble of the above | Colab notebook 04, ran on synthetic data | Basic models show skill first |
| XGBoost 3.5.0 | Colab notebook 04, ran on synthetic data. No known vulnerability on 2026-12-28 | Same. No export yet |
| LSTM, GRU, transformer | Colab notebook 04, switched off. **Code has never been run**, because PyTorch is not installed here | Same, and enough data; GPU useful |
| LightGBM | Blocked by CVE-2026-92786 | A fixed release |

The local application imports none of the research models. `register_family` lets a notebook add one, which then goes through the same validation.

## Validation

1. **Walk forward.** For each year, a model is trained on everything before it. Nothing is ever split at random.
2. **Gap.** Training days whose label would reach into the predicted year are left out: the last 6 or 21 sessions.
3. **Selection, 2013 to 2020.** The highest rank IC wins. Profit plays no part.
4. **Test, 2021 to 2026.** Used once, after the selection was written to a file.

The information coefficient (IC) is the correlation between predictions and later returns across shares, per day. Its t-value allows for overlapping labels (Newey-West). Values above about 2 are hard to explain by chance, if only one model was tried.

Portfolios hold the ten highest predictions and are rebuilt every 5 or 20 sessions, under the rules in [simulation](simulation.md). Five different start days show how much luck is in the schedule.

## Signals

| Field | Meaning |
|---|---|
| `symbol`, `market`, `timestamp`, `horizon` | What, where, after which close, for how many sessions |
| `predicted_return` | In excess of the average share |
| `rank`, `universe_size` | 1 is the highest prediction |
| `classification` | BUY: top ten and positive. SELL: bottom ten and negative. Otherwise HOLD. Always HOLD if the data has a problem |
| `explanation` | The three inputs whose replacement by the average changes the prediction most |
| `data_quality` | `ok`, or the problems found |
| `model_version`, `evidence` | Which model, and what the test years showed |

`model_status` is the status from the registry; suspended and retired models give no signals.

There is **no confidence figure**, because nothing was calibrated. Signals are research output. No code in this repository can send an order.

## Results on `us-77`, 2026-12-28

**No model showed skill beyond buying volatile shares. Do not use them for decisions.**

> BIASED UNIVERSE, not historical performance: 77 large companies of today, chosen with hindsight. Returns are price changes without dividends. Costs are assumed.

### Information coefficients, test years 2021 to 2026

| Model | Rank IC, 5 days | t | Rank IC, 20 days | t |
|---|---|---|---|---|
| Linear regression | 0.018 | 2.1 | 0.025 | 1.5 |
| Ridge | 0.018 | 1.7 | 0.027 | 1.3 |
| **Random forest (selected)** | 0.022 | 2.2 | 0.028 | 1.4 |
| Gradient boosting | 0.016 | 1.8 | 0.021 | 1.1 |
| *Volatility alone, no model* | 0.024 | 1.6 | 0.039 | 1.5 |
| *12-month momentum alone* | 0.011 | 0.9 | 0.005 | 0.2 |

After removing volatility and momentum from the predictions, the rank IC lies between -0.001 and 0.011, with t-values from -0.1 to 1.6. In the validation years, the selected models had 0.032 and 0.049.

### Portfolios, 2021 to 2026, 10,000 USD, after costs, fractional shares

| Strategy | Return a year | Drawdown | Sharpe | Sortino | Turnover a year | Costs (USD) | Excess over equal weight a year (95% interval) |
|---|---|---|---|---|---|---|---|
| equal weight, monthly | 14.0% | -22.9% | 0.94 | 1.37 | 0.8x | 110 | - |
| equal weight, buy and hold | 14.2% | -23.3% | 0.88 | 1.27 | 0.1x | 15 | +0.5% (-3.2% to +3.9%) |
| momentum 12-1, top 10 | 17.8% | -30.1% | 0.74 | 1.07 | 6.4x | 948 | +5.8% (-9.1% to +21.5%) |
| above 200-day average | 7.6% | -13.8% | 0.89 | 1.27 | 2.4x | 281 | -6.5% (-12.7% to +0.2%) |
| SPY, buy and hold | 11.9% | -24.4% | 0.77 | 1.12 | 0.1x | 14 | -1.6% (-5.2% to +1.9%) |
| linear 5d | 8.1% | -28.5% | 0.44 | 0.64 | 58.0x | 6,101 | -3.4% (-14.3% to +7.4%) |
| ridge 5d | 7.0% | -33.7% | 0.39 | 0.56 | 52.6x | 5,131 | -4.0% (-16.3% to +8.6%) |
| random_forest 5d | 14.7% | -28.1% | 0.64 | 0.93 | 42.7x | 5,557 | +3.0% (-8.7% to +14.6%) |
| hist_gradient_boosting 5d | 10.2% | -29.5% | 0.51 | 0.73 | 50.3x | 5,810 | -1.4% (-13.1% to +10.3%) |
| linear 20d | 21.1% | -24.9% | 0.86 | 1.27 | 13.6x | 2,196 | +8.3% (-2.9% to +20.3%) |
| ridge 20d | 27.2% | -26.7% | 0.99 | 1.46 | 9.9x | 1,842 | +13.9% (+0.3% to +27.8%) |
| random_forest 20d | 24.3% | -27.8% | 0.90 | 1.32 | 8.9x | 1,706 | +11.6% (-1.8% to +25.2%) |
| hist_gradient_boosting 20d | 23.8% | -27.2% | 0.92 | 1.35 | 11.6x | 2,208 | +10.8% (-0.8% to +22.6%) |

### How to read this

- **The profit comes from volatility, not from skill.** The 20-day models look good in the table. But the ten most volatile shares, without any model, returned 37% a year over the same period, more than every model. Measured against that portfolio, the models lost 2% to 5% a year, which is within chance.
- **Volatility looks good because of the hindsight.** Volatile companies that failed are not in the list; only winners such as NVDA are.
- **Weekly trading does not pay.** Turnover of about 40 to 60 times a year cost more than half of the initial capital.
- **Ridge is the only 20-day model whose interval excludes zero.** It was not the selected model, eight were compared, and its other start days returned 17% to 21% instead of 27%.
- **The sample is small.** Six years contain about 75 independent 20-day periods. Most of the 20-day IC comes from 2025; it was negative in 2026.
- **10,000 USD is little for 77 whole shares.** The equal-weight portfolio could invest only 29% of the money. The table therefore uses fractions; `evaluation.json` has both.
- The volatility portfolio and the analysis of remaining IC were made after the test, as an explanation. No model was changed because of them.

What would help: a universe with historical members, including delisted companies. Trying more models on the same data would not.

# Model governance

`qlib_bist/models/governance.py` decides what a model may be called.

**All current models are UNVALIDATED**, including every model imported from Colab. A model that is not in the registry is UNVALIDATED too.

| Status | Meaning | Research signals | Isolated paper portfolio |
|---|---|---|---|
| EXPERIMENTAL | Being developed, no out-of-sample result | Yes, labelled | Yes, labelled |
| UNVALIDATED | Tested, but requirements are not met | Yes, labelled | Yes, labelled |
| VALIDATED | Every requirement below is met | Yes | Yes |
| SUSPENDED | Stopped because of drift, data problems or an error | No | No |
| RETIRED | Final | No | No |

A suspended model must pass through UNVALIDATED again. The history in `var/models/registry.jsonl` is only ever added to. Even VALIDATED does not promise future results.

## Requirements for VALIDATED

Set on 2026-12-28, before any model was measured against them. Something that was not measured counts as not met.

| Requirement | Threshold |
|---|---|
| Data quality | Real data, point-in-time universe, no errors |
| Out-of-sample performance | At least 252 sessions nobody has looked at, positive rank IC |
| Statistical uncertainty | One-sided p at most 5%, allowing for overlapping labels |
| Multiple testing | The same after multiplying by the number of all trials, including discarded ones |
| Benchmark | Lower end of the 95% interval of the yearly excess return above 0 |
| Transaction costs | Included |
| Risk-adjusted return | Sharpe ratio positive and above the benchmark's |
| Stability | Positive rank IC in at least 60% of the periods |
| Drift | Largest population stability index of an input at most 0.25 |
| Forward paper trading | At least 126 sessions after the model was fixed, positive excess return |

## The period 2021 to 2026 is used up

The US results for 2021-01-01 to 2026-12-28 have been seen. That period can never again be an untouched test. `is_exploratory` recognises it, and every new evaluation that touches it is labelled `EXPLORATORY`. The recorded results in `var/research/us-77/` stay as they are, including the negative ones.

## Prospective evaluation

The only clean test left for US data is the future. For BIST, no data has been seen yet, so the first data set must be split **before** anyone looks at results.

Before the first BIST model is trained, write down:

1. The training, validation and test years. The last two full years are for the test, used once.
2. The candidates, the primary horizon (20 sessions) and the primary figure (rank IC).
3. The benchmark: equal weight of the same shares, and BIST 100 with dividends if available.
4. Costs, capital (100,000 TRY) and risk profile (balanced).

For forward paper trading ([running since Phase 7](paper-trading.md#prospective-evaluation) once data are connected, evaluated in Phase 10):

1. Fix the model. Record its version, file digest, inputs and settings.
2. Store every prediction before the session it applies to. A prediction stored late does not count.
3. Change nothing for at least 126 sessions. A changed model is a new model and starts again.
4. Do not decide early because of good or bad interim results. Stop only for a halt, a data error or drift.
5. Compare with the same benchmarks under the same costs, and report the result whatever it is.

126 sessions are about six independent 20-day periods. They can expose a broken model, but cannot prove skill on their own.

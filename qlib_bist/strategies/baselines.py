"""Simple, fixed rules that any later model has to beat.

The parameters are common textbook values and were not tuned on our data. A
decision uses closing prices up to the previous session and trades at the close
of the current one, so no rule sees a price before it could have been known.
"""

from dataclasses import dataclass
from typing import Any, Dict, Mapping, Optional, Tuple

import pandas as pd
from qlib.backtest import backtest
from qlib.backtest.decision import TradeDecisionWO
from qlib.contrib.strategy.signal_strategy import WeightStrategyBase
from qlib.data import D

from qlib_bist.data import UniverseDisclosure
from qlib_bist.markets import TransactionCosts, exchange_kwargs, get_market

# Share of the portfolio that is invested. The rest covers costs and price changes
# between the decision and the trade. It is the same for every rule.
INVESTED = 0.95


@dataclass(frozen=True)
class BaselineRule:
    """Choose shares by a score and hold them with equal weights."""

    name: str
    score: str  # Qlib expression; empty values exclude the share
    history: int  # sessions needed before the first decision
    top: Optional[int] = None  # hold only the shares with the highest scores
    only_positive: bool = False  # keep the weight of other shares in cash
    monthly: bool = True  # otherwise buy once and hold

    def weights(self, scores: pd.Series) -> Dict[str, float]:
        """Return target weights. They sum to at most 1; the rest is cash."""
        # Sorting by name first makes ties reproducible.
        known = scores.dropna().sort_index().sort_values(ascending=False, kind="stable")
        chosen = known if self.top is None else known.head(self.top)
        slots = self.top or len(known)
        if self.only_positive:
            chosen = chosen[chosen > 0]
        return {str(code): 1 / slots for code in chosen.index}


BASELINES: Tuple[BaselineRule, ...] = (
    BaselineRule("equal-weight, buy and hold", "$close/$close", history=1, monthly=False),
    BaselineRule("equal-weight, monthly", "$close/$close", history=1),
    # Return over twelve months without the most recent one.
    BaselineRule("momentum 12-1, top 3", "Ref($close, 21)/Ref($close, 252)-1", history=253, top=3),
    # Qlib averages whatever exists, so the second term excludes shares with a shorter history.
    BaselineRule(
        "above 200-day average", "$close/Mean($close, 200)-1+0*Ref($close, 199)", history=200, only_positive=True
    ),
)


class RuleStrategy(WeightStrategyBase):
    """Trade a rule on the first session, and then on the first session of each month if it asks for that.

    An order that the market does not allow, for example at a price limit, is not
    repeated until the next rebalancing.
    """

    def __init__(self, *, rule: BaselineRule, **kwargs: Any):
        super().__init__(risk_degree=INVESTED, **kwargs)
        self.rule = rule

    def generate_target_weight_position(
        self, score: Any, current: Any, trade_start_time: pd.Timestamp, trade_end_time: pd.Timestamp
    ) -> Dict[str, float]:
        return self.rule.weights(score.iloc[:, 0] if isinstance(score, pd.DataFrame) else score)

    def generate_trade_decision(self, execute_result: Any = None) -> TradeDecisionWO:
        step = self.trade_calendar.get_trade_step()
        today, previous = (self.trade_calendar.get_step_time(step, shift=shift)[0] for shift in (0, 1))
        new_month = (today.year, today.month) != (previous.year, previous.month)
        if step == 0 or (self.rule.monthly and new_month):
            return super().generate_trade_decision(execute_result)
        return TradeDecisionWO([], self)


@dataclass(frozen=True)
class BaselineResult:
    """Outcome of one rule. Show ``label`` next to every figure."""

    rule: BaselineRule
    label: str
    currency: str
    account: pd.Series  # value after costs at the end of each session, starting with the initial amount
    costs: float
    turnover: float  # traded value

    @property
    def total_return(self) -> float:
        return float(self.account.iloc[-1] / self.account.iloc[0] - 1)

    @property
    def max_drawdown(self) -> float:
        return float((self.account / self.account.cummax() - 1).min())


def run_baseline(
    rule: BaselineRule,
    manifest: Mapping[str, Any],
    universe: UniverseDisclosure,
    costs: TransactionCosts,
    *,
    account: float,
    instruments: str = "all",
) -> BaselineResult:
    """Simulate ``rule`` for the period of ``universe`` on the data that ``init_qlib`` returned ``manifest`` for."""
    if manifest["is_synthetic"] != universe.is_synthetic:
        raise ValueError("The universe description does not belong to this data")
    sessions = [day.date() for day in D.calendar()]
    period = [day for day in sessions if universe.start <= day <= universe.end]
    if not period or sessions.index(period[0]) < rule.history:
        raise ValueError(f"{rule.name!r} needs {rule.history} sessions of prices before the start")
    if period[-1] == sessions[-1]:
        raise ValueError("The period must end before the last session of the data; Qlib needs the following one")
    before = pd.Timestamp(sessions[sessions.index(period[0]) - 1])
    signal = D.features(D.instruments(instruments), [rule.score]).iloc[:, 0]
    report, _ = backtest(
        start_time=str(period[0]),
        end_time=str(period[-1]),
        strategy=RuleStrategy(rule=rule, signal=signal),
        executor={
            "class": "SimulatorExecutor",
            "module_path": "qlib.backtest.executor",
            "kwargs": {"time_per_step": "day", "generate_portfolio_metrics": True},
        },
        # Rules are compared with each other. An index would need licensed data.
        benchmark=pd.Series(0.0, index=pd.to_datetime(period)),
        account=account,
        # Orders are sized with the previous close. Qlib loads quotes from the first trading
        # session only, and would then silently skip every order of that session.
        exchange_kwargs={**exchange_kwargs(get_market(manifest["market"]), costs), "start_time": before},
    )
    metrics = report["1day"][0]
    return BaselineResult(
        rule=rule,
        label=universe.label,
        currency=manifest["currency"],
        account=pd.concat([pd.Series({before: float(account)}), metrics["account"]]),
        costs=float(metrics["total_cost"].iloc[-1]),
        turnover=float(metrics["total_turnover"].iloc[-1]),
    )

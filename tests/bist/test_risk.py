"""Risk limits on invented prices. Every rule is checked at its boundary."""

import ast
from dataclasses import replace
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from synthetic_market import DELISTING_DAY, SPLIT_DAY, build, synthetic_rows

import qlib_bist.risk
from qlib_bist.backtesting import ASSUMPTIONS, market_history, simulate
from qlib_bist.markets import get_market
from qlib_bist.risk import (
    PROFILES,
    HaltSwitch,
    MarketView,
    Order,
    PortfolioState,
    RiskEngine,
    RiskProfile,
    limit_weights,
    market_view,
)

CODES = ["A", "B", "C", "D", "E", "F"]
SECTORS = {"A": "Banka", "B": "Banka", "C": "Banka", "D": "Banka", "E": "Enerji", "F": "Enerji"}
FREE = replace(ASSUMPTIONS["BIST"], commission=0.0, slippage=0.0)
DAYS = [date(2026, 1, 1) + timedelta(days=n) for n in range(100)]


def view(**changes):
    returns = pd.DataFrame(np.random.default_rng(0).normal(0, 0.01, (100, 6)), index=DAYS, columns=CODES)
    options = dict(
        market=get_market("BIST"),
        session=DAYS[-1],
        price=dict.fromkeys(CODES, 10.0),
        price_age=dict.fromkeys(CODES, 0),
        average_volume=dict.fromkeys(CODES, 1e9),
        returns=returns,
        sectors=SECTORS,
    )
    return MarketView(**{**options, **changes})


def state(cash=100_000.0, shares=None, past=(100_000.0,), **changes):
    account = pd.Series(list(past), index=DAYS[: len(past)], dtype=float)
    return PortfolioState(cash, changes.pop("unsettled", 0.0), shares or {}, account, **changes)


def decide(order, st=None, vw=None, profile="balanced", costs=FREE, halt=None):
    engine = RiskEngine(costs, PROFILES[profile] if isinstance(profile, str) else profile, halt)
    return engine.review([order], st or state(), vw or view())[0]


def codes(decision):
    return {reason.code for reason in decision.reasons}


def test_profiles_have_the_limits_the_user_chose():
    chosen = {n: (p.max_position, p.max_sector, p.min_cash) for n, p in PROFILES.items()}
    assert chosen == {
        "conservative": (0.05, 0.20, 0.20),
        "balanced": (0.10, 0.30, 0.10),
        "aggressive_research": (0.15, 0.40, 0.05),
    }
    assert RiskEngine(FREE).profile.name == "balanced"
    with pytest.raises(ValueError):
        replace(PROFILES["balanced"], max_position=0.5)
    with pytest.raises(ValueError):
        replace(PROFILES["balanced"], daily_loss_limit=0)


@pytest.mark.parametrize("profile, most", [("conservative", 500), ("balanced", 1000), ("aggressive_research", 1500)])
def test_position_limit(profile, most):
    exact = decide(Order("A", most), profile=profile)
    assert (exact.outcome, exact.shares, exact.reasons) == ("ACCEPTED", most, ())
    more = decide(Order("A", most + 1), profile=profile)
    assert (more.outcome, more.shares) == ("REDUCED", most) and "position" in codes(more)
    held = decide(Order("A", 10), state(100_000 - most * 10, {"A": most}), profile=profile)
    assert held.outcome == "REJECTED" and "position" in codes(held)


def test_sector_limit_counts_holdings_and_earlier_orders_of_the_same_round():
    st = state(75_000, {"A": 1000, "B": 1000, "C": 500})
    decision = decide(Order("D", 1000), st)
    assert decision.shares == 500 and "sector" in codes(decision) and "Banka" in decision.explanation
    round_ = RiskEngine(FREE).review([Order(c, 1000) for c in "ABCD"], state(), view())
    assert [d.shares for d in round_] == [1000, 1000, 1000, 0]
    assert decide(Order("E", 1000), st).shares == 1000


def test_correlated_shares_count_as_one_group():
    returns = view().returns.copy()
    for code in "BE":
        returns[code] = returns["A"] + np.random.default_rng(ord(code)).normal(0, 0.001, 100)
    sectors = {c: f"S{c}" for c in CODES}
    st = state(75_000, {"A": 1500, "B": 1000})
    vw = view(returns=returns, sectors=sectors)
    decision = decide(Order("E", 1000), st, vw)
    assert decision.shares == 500 and codes(decision) == {"correlation"}
    assert decide(Order("F", 1000), st, vw).outcome == "ACCEPTED"
    # An unknown correlation is treated like a high one.
    returns.loc[DAYS[:60], "A"] = np.nan
    unknown = decide(Order("F", 1000), state(75_000, {"A": 2500}), vw)
    assert unknown.shares == 500 and codes(unknown) == {"correlation"}


def test_volatile_shares_get_smaller_positions():
    returns = view().returns.copy()
    returns["A"] *= 6
    volatility = returns["A"].std() * np.sqrt(252)
    decision = decide(Order("A", 1000), vw=view(returns=returns))
    assert volatility > 0.6 and decision.shares == np.floor(1000 * 0.6 / volatility)
    assert "oynaklık" in decision.explanation


def test_cash_reserve_settlement_and_costs():
    shares = {"A": 1000, "B": 1000, "C": 1000, "E": 1000, "F": 1000}
    wide = replace(PROFILES["balanced"], max_sector=1.0)
    reserve = decide(Order("D", 1000), state(15_000, {**shares, "A": 3500}, (90_000,)), profile=wide)
    assert reserve.shares == 600 and "cash" in codes(reserve)
    # Money from sales that has not arrived counts as cash, but cannot be spent.
    late = decide(Order("E", 1000), state(3_000, {"A": 1000}, unsettled=87_000))
    assert late.shares == 300 and codes(late) == {"settlement"}
    real = ASSUMPTIONS["BIST"]
    paid = decide(Order("E", 1000), state(3_000, {"A": 1000}, unsettled=87_000), costs=real)
    assert paid.shares * 10 * 1.0005 * 1.00205 <= 3_000 < (paid.shares + 1) * 10 * 1.0005 * 1.00205
    assert paid.estimated_cost == pytest.approx(paid.shares * 10 * 0.00255)


def test_sales_do_not_pay_for_purchases_of_the_same_round():
    st = state(0.0, {"A": 1000, "B": 9000})
    engine = RiskEngine(FREE, PROFILES["balanced"])
    buy, sell = engine.review([Order("E", 100), Order("A", -1000)], st, view())
    assert sell.outcome == "ACCEPTED" and buy.outcome == "REJECTED" and "settlement" in codes(buy)


def test_order_size_turnover_and_liquidity():
    small = replace(PROFILES["balanced"], max_order=0.03)
    assert codes(decide(Order("A", 1000), profile=small)) == {"order_size"}
    busy = decide(Order("A", 1000), state(traded_today=38_000.0))
    assert busy.shares == 200 and codes(busy) == {"turnover"}
    thin = view(average_volume=dict.fromkeys(CODES, 5_050))
    assert decide(Order("A", 1000), vw=thin).shares == 50
    sale = decide(Order("A", -1000), state(90_000, {"A": 1000}), thin)
    assert (sale.outcome, sale.shares, codes(sale)) == ("REDUCED", -50, {"liquidity"})


def test_no_short_selling_no_leverage_and_no_nonsense():
    assert codes(decide(Order("A", -1))) == {"short_sale"}
    assert codes(decide(Order("A", -11), state(99_900, {"A": 10}))) == {"short_sale"}
    for amount in (0, 0.5, float("nan"), float("inf"), float("-inf")):
        decision = decide(Order("A", amount))
        assert decision.outcome == "REJECTED" and codes(decision) == {"invalid"}
    everything = RiskEngine(FREE, PROFILES["aggressive_research"]).review(
        [Order(c, 10**9) for c in CODES], state(), view()
    )
    assert sum(d.shares for d in everything) * 10 <= 95_000
    twice = RiskEngine(FREE).review([Order("A", 1000), Order("A", 1000)], state(), view())
    assert twice[0].shares == 1000 and codes(twice[1]) == {"duplicate"}


@pytest.mark.parametrize(
    "changes, code",
    [
        ({"price": {c: 10.0 for c in CODES if c != "A"}}, "missing_price"),
        ({"price": {**dict.fromkeys(CODES, 10.0), "A": float("nan")}}, "missing_price"),
        ({"price_age": {**dict.fromkeys(CODES, 0), "A": 1}}, "stale_price"),
        ({"average_volume": {}}, "missing_volume"),
        ({"average_volume": {"A": float("nan")}}, "missing_volume"),
        ({"sectors": {}}, "unknown_sector"),
        ({"returns": pd.DataFrame(index=DAYS)}, "short_history"),
    ],
)
def test_missing_or_stale_data_is_rejected(changes, code):
    decision = decide(Order("A", 10), vw=view(**changes))
    assert decision.outcome == "REJECTED" and codes(decision) == {code}


def test_a_holding_without_a_price_blocks_purchases_but_not_other_sales():
    vw = view(price_age={**dict.fromkeys(CODES, 0), "B": 3})
    st = state(50_000, {"A": 1000, "B": 1000})
    assert codes(decide(Order("E", 10), st, vw)) == {"unknown_value"}
    assert decide(Order("A", -10), st, vw).outcome == "ACCEPTED"
    assert codes(decide(Order("B", -10), st, vw)) == {"stale_price"}
    assert codes(decide(Order("E", 10), state(float("nan")))) == {"unknown_value"}


def test_drawdown_and_daily_loss(tmp_path):
    engine = RiskEngine(FREE)
    report = engine.assess(state(85_000, past=(80_000, 100_000, 90_000)), view())
    assert report.drawdown == pytest.approx(-0.15) and report.daily_return == pytest.approx(85 / 90 - 1)
    assert {w.code for w in report.warnings} == {"drawdown", "daily_loss"}
    calm = engine.assess(state(85_100, past=(100_000, 85_100)), view())
    assert calm.drawdown == pytest.approx(-0.149) and not calm.warnings
    st = state(80_000, {"A": 400}, past=(100_000, 84_000))
    assert codes(decide(Order("E", 10), st)) == {"drawdown"}
    assert decide(Order("A", -10), st).outcome == "ACCEPTED"  # risk can still be reduced
    falling = state(96_900, past=(100_000,))
    assert codes(decide(Order("E", 10), falling)) == {"daily_loss"}
    assert decide(Order("E", 10), state(97_100, past=(100_000,))).outcome == "ACCEPTED"


def test_emergency_halt(tmp_path):
    halt = HaltSwitch(tmp_path / "risk")
    assert halt.reason is None
    # Breaking the drawdown limit stops everything, and the stop survives a restart and a recovery.
    RiskEngine(FREE, halt=halt).assess(state(80_000), view())
    again = HaltSwitch(tmp_path / "risk")
    assert "Zirveden düşüş %20,0" in again.reason
    for order in (Order("E", 10), Order("A", -10)):
        decision = decide(order, state(99_000, {"A": 100}), halt=again)
        assert decision.outcome == "REJECTED" and codes(decision) == {"halted"}
    again.trip("second reason")
    assert "Zirveden" in again.reason
    with pytest.raises(ValueError):
        again.release(" ")
    again.release("incelendi")
    assert halt.reason is None and decide(Order("E", 10), halt=halt).outcome == "ACCEPTED"
    assert (tmp_path / "risk" / "halt-log.jsonl").read_text(encoding="utf-8").count("\n") == 2
    # A damaged file must not switch trading back on.
    halt.path.write_text("{broken")
    assert decide(Order("E", 10), halt=halt).outcome == "REJECTED"


def test_explanations_are_complete_and_decisions_repeatable():
    orders = [Order(c, 5000) for c in CODES]
    runs = [RiskEngine(ASSUMPTIONS["BIST"]).review(orders, state(), view()) for _ in range(2)]
    assert runs[0] == runs[1]
    for decision in runs[0]:
        assert decision.outcome != "ACCEPTED" and decision.reasons and decision.explanation.startswith("Emir ")
    with pytest.raises(ValueError, match="USD"):
        RiskEngine(ASSUMPTIONS["US"]).review(orders, state(), view())


def test_risk_report():
    st = state(70_000, {"A": 2000, "E": 1000})
    report = RiskEngine(FREE).assess(st, view())
    assert report.value == 100_000 and report.cash_share == 0.7
    assert report.positions == {"A": 0.2, "E": 0.1} and report.sectors == {"Banka": 0.2, "Enerji": 0.1}
    returns = view().returns
    expected = (0.2 * returns["A"] + 0.1 * returns["E"]).std() * np.sqrt(252)
    assert report.volatility == pytest.approx(expected)
    assert report.highest_correlation == pytest.approx(returns["A"].corr(returns["E"]))
    assert [w.code for w in report.warnings] == ["position"]


def test_orders_for_targets():
    engine = RiskEngine(FREE)
    st = state(90_000, {"A": 1000})
    orders = engine.orders_for({"E": 0.0555}, st, view())
    assert orders == [Order("A", -1000), Order("E", 555)]
    assert engine.orders_for({"A": 0.1}, st, view()) == []
    missing = engine.orders_for({"X": 0.1}, state(), view())
    assert codes(engine.review(missing, state(), view())[0]) == {"missing_price"}


def test_market_view_sees_nothing_after_its_session():
    rows = synthetic_rows()
    history = market_history(build(rows))
    seen = market_view(history, SPLIT_DAY, SECTORS)
    changed = [dict(r) for r in rows["daily_prices"]]
    for row in changed:
        if row["date"] > SPLIT_DAY:
            for name in ("open", "high", "low", "close"):
                row[name] *= 1.05
            row["volume"] *= 3
    later = market_view(market_history(build({**rows, "daily_prices": changed})), SPLIT_DAY, SECTORS)
    assert seen.price == later.price and seen.average_volume == later.average_volume
    pd.testing.assert_frame_equal(seen.returns, later.returns)
    assert abs(seen.returns["I-SPLIT"].iloc[-1]) < 0.03  # a split is not a loss
    assert market_view(history, date(2024, 2, 21), {}).price_age["I-GONE"] == 2
    assert DELISTING_DAY < date(2024, 2, 21)


def test_limited_weights_keep_a_simulation_inside_the_limits():
    weights = pd.DataFrame([[0.5, 0.3, 0.2, 0.0, 0.4, 0.4]], columns=CODES)
    limited = limit_weights(weights, SECTORS, PROFILES["conservative"])
    assert limited.max(axis=None) <= 0.05 and limited.sum(axis=1).item() <= 0.8
    wide = RiskProfile("t", 0.3, 0.4, 0.3, 0.2, 0.2, 0.5, 1.0, 1.0)
    limited = limit_weights(weights, SECTORS, wide)
    assert limited[list("ABCD")].sum(axis=1).item() == pytest.approx(0.35)
    assert limited.sum(axis=1).item() == pytest.approx(0.7)
    assert limit_weights(weights, {}, wide).to_numpy().sum() == 0
    with pytest.raises(ValueError):
        limit_weights(-weights, SECTORS, wide)
    history = market_history(build(synthetic_rows()))
    names = {"I-PLAIN": "X", "I-SPLIT": "X"}
    target = pd.DataFrame([[0.6, 0.4]], index=[date(2024, 1, 10)], columns=list(names))
    loose = replace(ASSUMPTIONS["BIST"], max_position=1.0, max_participation=1000.0)
    result = simulate(
        history, limit_weights(target, names, PROFILES["balanced"]), loose, date(2024, 1, 11), date(2024, 1, 12)
    )
    assert 0.18 < result.invested.iloc[-1] < 0.21


def test_the_engine_is_independent_of_predictions():
    for path in Path(qlib_bist.risk.__file__).parent.glob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.ImportFrom):
                assert "models" not in (node.module or "") and "strategies" not in (node.module or "")

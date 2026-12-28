"""Portfolio simulation, checked against calculations by hand and against Qlib. All prices are invented."""

from dataclasses import replace
from datetime import date

import numpy as np
import pandas as pd
import pytest
from synthetic_market import build
from test_baselines import FIRST, LAST, GROWTH, YOUNG_SINCE, market_rows

from qlib_bist.backtesting import ASSUMPTIONS, Assumptions, MarketHistory, market_history, performance, simulate
from qlib_bist.backtesting.metrics import information_coefficients, newey_west_t
from qlib_bist.backtesting.simulator import round_price
from qlib_bist.markets import get_market

DAYS = [date(2024, 1, day) for day in (2, 3, 4, 5, 8, 9, 10, 11)]
IDEAL = Assumptions("USD", 10_000, 0, 0, "test", max_position=1, max_participation=1, wait_for_settlement=False)


def history(market="US", **changes):
    """One share A at 100 and one share B at 50, with changes given as {field: {(day number, code): value}}."""
    prices = pd.DataFrame({"A": 100.0, "B": 50.0}, index=DAYS)
    same = lambda value: pd.DataFrame(value, index=DAYS, columns=["A", "B"])  # noqa: E731
    tables = {
        "open": prices.copy(),
        "close": prices.copy(),
        "volume": same(1e6),
        "share_ratio": same(1.0),
        "cash": same(0.0),
        "limit": same(0.1) if market == "BIST" else None,
    }
    for name, cells in changes.items():
        for (day, code), value in cells.items():
            tables[name].loc[DAYS[day], code] = value
    return MarketHistory(get_market(market), last_day={}, **tables)


def decide(**weights_by_day):
    return pd.DataFrame({DAYS[int(day[1:])]: weights for day, weights in weights_by_day.items()}).T


def run(prices, decisions, assumptions=IDEAL, start=1):
    return simulate(prices, decisions, assumptions, DAYS[start], DAYS[-1])


def fills(result):
    return [(DAYS.index(t.date), t.instrument, t.shares, t.price) for t in result.trades.itertuples()]


def test_a_decision_is_filled_at_the_next_open_and_never_in_the_same_session():
    prices = history(open={(1, "A"): 103.0, (0, "A"): 1.0}, close={(1, "A"): 110.0})
    result = run(prices, decide(d0={"A": 0.5}))
    assert fills(result) == [(1, "A", 50, 103.0)]  # sized with the close of day 0, filled at the open of day 1
    assert result.account.iloc[1] == 10_000 + 50 * (110 - 103)


def test_costs_and_price_steps_are_always_unfavourable():
    assumptions = replace(IDEAL, commission=0.001, slippage=0.0005)
    result = run(history(), decide(d0={"A": 0.5}, d2={"A": 0.0}), assumptions)
    assert fills(result) == [(1, "A", 50, 100.05), (3, "A", -50, 99.95)]
    assert result.costs == pytest.approx(0.001 * 50 * (100.05 + 99.95) + 50 * 0.1)
    assert result.account.iloc[-1] == pytest.approx(10_000 - result.costs)


@pytest.mark.parametrize(
    "market, price, down, up",
    [
        ("BIST", 19.994, 19.99, 20.0),
        ("BIST", 20.01, 20.0, 20.02),
        ("BIST", 99.97, 99.95, 100.0),
        ("BIST", 100.07, 100.0, 100.1),
        ("BIST", 333.3, 333.25, 333.5),
        ("BIST", 2501.0, 2500.0, 2502.5),
        ("US", 12.345, 12.34, 12.35),
        ("US", 0.12345, 0.1234, 0.1235),
        ("US", 1.1, 1.1, 1.1),
    ],
)
def test_price_steps(market, price, down, up):
    rounded = [round_price(get_market(market), np.array([price]), up=side)[0] for side in (False, True)]
    assert rounded == pytest.approx([down, up], abs=1e-9)


@pytest.mark.parametrize("market, days, today", [("US", 2, False), ("US", 1, True), ("BIST", 2, False)])
def test_sale_proceeds_buy_nothing_before_they_settle(market, days, today):
    prices = history(market)  # January 2024, when US trades still settled after two days
    if today:
        prices = replace(prices, market=replace(prices.market, earlier_settlement=()))
    decisions = decide(d0={"A": 1.0}, d2={"B": 1.0})
    waiting = replace(IDEAL, currency=prices.market.currency, wait_for_settlement=True)
    assert fills(run(prices, decisions, waiting)) == [(1, "A", 100, 100), (3, "A", -100, 100), (3 + days, "B", 200, 50)]
    assert fills(run(prices, decisions, replace(waiting, wait_for_settlement=False)))[-1] == (3, "B", 200, 50)
    assert (run(prices, decisions, waiting).account == 10_000).all()  # money in transit still counts


def test_settlement_follows_the_rule_of_the_day():
    us, bist = get_market("US"), get_market("BIST")
    days = [date(2017, 9, 1), date(2017, 9, 5), date(2024, 5, 24), date(2024, 5, 28), date(2026, 12, 28)]
    assert [us.settlement_on(day) for day in days] == [3, 2, 2, 1, 1]
    assert {bist.settlement_on(day) for day in days} == {2}


def test_large_orders_are_spread_over_sessions():
    # The volume of day 2 itself is not known when trading, so it must not matter.
    prices = history(volume={(0, "A"): 1000.0, (1, "A"): 3000.0, (2, "A"): 9e9})
    result = run(prices, decide(d0={"A": 1.0}), replace(IDEAL, max_participation=0.02, volume_window=2))
    assert fills(result)[:3] == [(1, "A", 20, 100), (2, "A", 40, 100), (3, "A", 40, 100)]


def test_position_limit_and_whole_shares():
    result = run(history(), decide(d0={"A": 0.9, "B": 0.0333}), replace(IDEAL, max_position=0.1))
    assert [f[2] for f in fills(result)] == [10, 6]  # 10% instead of 90%; 6.66 shares become 6
    result = run(history(), decide(d0={"B": 0.0333}), replace(IDEAL, whole_shares=False))
    assert fills(result)[0][2] == pytest.approx(6.66)


def test_split_changes_shares_but_not_value():
    after = {(day, "A"): 25.0 for day in range(3, 8)}
    prices = history(open=after, close=after, share_ratio={(3, "A"): 4.0})
    result = run(prices, decide(d0={"A": 0.5}, d5={"A": 0.0}))
    assert (result.account == 10_000).all()
    assert fills(result) == [(1, "A", 50, 100), (6, "A", -200, 25)]
    # Split without the corporate action: this is what corrupted data would look like.
    assert run(history(open=after, close=after), decide(d0={"A": 0.5})).account.iloc[-1] == 6250


def test_split_between_decision_and_trade_during_a_halt():
    prices = history(
        open={(1, "A"): np.nan, **{(d, "A"): 50.0 for d in range(2, 8)}},
        close={(1, "A"): np.nan, **{(d, "A"): 50.0 for d in range(2, 8)}},
        share_ratio={(1, "A"): 2.0},
    )
    assert fills(run(prices, decide(d0={"A": 0.5}))) == [(2, "A", 100, 50)]


def test_reverse_split_pays_out_fractions():
    after = {(day, "A"): 300.0 for day in range(3, 8)}
    result = run(history(open=after, close=after, share_ratio={(3, "A"): 1 / 3}), decide(d0={"A": 0.5}))
    assert list(result.account) == pytest.approx([10_000] * 8)
    assert result.invested.iloc[-1] == pytest.approx(16 * 300 / 10_000)


def test_dividends_are_paid_on_shares_held_before_the_ex_date():
    after = {(day, "A"): 98.0 for day in range(3, 8)}
    result = run(history(open=after, close=after, cash={(3, "A"): 2.0}), decide(d0={"A": 0.5}))
    assert result.dividends == 100 and result.account.iloc[-1] == 10_000


def test_price_limits_block_the_side_without_counterparties():
    prices = history("BIST", open={(1, "A"): 110.0, (3, "B"): 45.0}, close={(1, "A"): 110.0})
    assumptions = replace(IDEAL, currency="TRY")
    result = run(prices, decide(d0={"A": 0.5, "B": 0.5}, d2={"A": 0.5}), assumptions)
    # Day 1: A opens at the upper limit. Day 2: bought after all. Day 3: B opens at the lower limit.
    assert [(f[0], f[1], f[2] > 0) for f in fills(result)] == [(1, "B", True), (2, "A", True), (4, "B", False)]


def test_halted_and_delisted_shares():
    prices = history(open={(3, "A"): np.nan}, close={(3, "A"): np.nan})
    assert fills(run(prices, decide(d0={"A": 0.5}, d2={"A": 0.0})))[-1][0] == 4
    gone = {(day, "A"): np.nan for day in range(5, 8)}
    prices = replace(history(open=gone, close=gone), last_day={"A": DAYS[4]})
    result = run(prices, decide(d0={"A": 0.5}))
    assert result.account.iloc[-1] == 10_000 and "A was delisted" in result.notes[0]


@pytest.mark.parametrize(
    "decisions, message",
    [
        (decide(d0={"A": -0.1}), "short"),
        (decide(d0={"A": 0.7, "B": 0.7}), "more than 1"),
        (decide(d0={"X": 0.1}), "No prices"),
        (decide(d0={"A": 0.1}).rename({DAYS[0]: date(2024, 1, 6)}), "trading sessions"),
    ],
)
def test_impossible_decisions_are_refused(decisions, message):
    with pytest.raises(ValueError, match=message):
        run(history(), decisions)


def test_default_assumptions():
    us, bist = ASSUMPTIONS["US"], ASSUMPTIONS["BIST"]
    assert (us.capital, us.currency, us.commission, us.slippage) == (10_000, "USD", 0.001, 0.0005)
    assert (bist.capital, bist.currency, bist.commission, bist.slippage) == (100_000, "TRY", 0.00205, 0.0005)
    assert us.max_position == bist.max_position == 0.1 and "not a verified" in us.source


def test_same_result_as_qlib_without_the_additional_rules(tmp_path):
    from qlib.data import D

    from qlib_bist.config import RuntimePaths, init_qlib
    from qlib_bist.data import describe_universe, export_qlib, save_snapshot
    from qlib_bist.markets import TransactionCosts
    from qlib_bist.strategies import baselines

    data, paths = build(market_rows()), RuntimePaths(tmp_path)
    save_snapshot(data, paths.snapshots, "m")
    manifest = init_qlib(export_qlib(paths.snapshots, "m", paths.qlib_data), paths=paths)
    universe = describe_universe(data, "all", FIRST, LAST, expected_size=len(GROWTH))
    rule = next(r for r in baselines.BASELINES if r.name.startswith("above"))
    costs = TransactionCosts("TRY", 0.001, 0.001, 0, date(2024, 1, 1), "invented")
    expected = baselines.run_baseline(rule, manifest, universe, costs, account=1e9).account

    prices = market_history(data)
    prices = replace(prices, market=replace(prices.market, price_steps=((0.0, 1e-6),)))
    sessions = prices.close.index
    scores = D.features(D.instruments("all"), [rule.score]).iloc[:, 0].unstack("instrument")
    period = [day for day in sessions if FIRST <= day <= LAST]
    made = [
        before
        for before, day in zip(sessions, sessions[1:])
        if day in period and (day == period[0] or day.month != before.month)
    ]
    decisions = pd.DataFrame(
        {day: rule.weights(scores.loc[pd.Timestamp(day)]) for day in made}, index=list(GROWTH)
    ).T.fillna(0)
    options = replace(IDEAL, currency="TRY", capital=1e9, commission=0.001, max_participation=1e9)
    result = simulate(prices, decisions * baselines.INVESTED, options, FIRST, LAST)
    assert YOUNG_SINCE < FIRST and len(result.account) == len(expected)
    np.testing.assert_allclose(result.account.to_numpy(), expected.to_numpy(), rtol=2e-6)


def test_performance_figures():
    account = pd.Series([100.0, 110.0, 99.0, 108.9], index=DAYS[:4])
    result = replace(run(history(), decide(d0={"A": 0.5})), account=account, invested=account * 0 + 1)
    figures = performance(result, account)
    returns = np.array([0.1, -0.1, 0.1])
    assert figures["net_return"] == pytest.approx(0.089)
    assert figures["annual_return"] == pytest.approx(1.089 ** (252 / 3) - 1)
    assert figures["max_drawdown"] == pytest.approx(-0.1)
    assert figures["sharpe"] == pytest.approx(returns.mean() / returns.std(ddof=1) * 252**0.5)
    assert figures["sortino"] == pytest.approx(returns.mean() / (0.01 / 3) ** 0.5 * 252**0.5)
    assert figures["annual_excess"] == figures["excess_low"] == figures["excess_high"] == 0


def test_information_coefficients():
    days = pd.date_range("2024-01-01", periods=40)
    index = pd.MultiIndex.from_product([days, list("ABCDEF")], names=["datetime", "instrument"])
    random = np.random.default_rng(0)
    outcome = pd.Series(random.normal(size=len(index)), index=index)
    exact = information_coefficients(np.exp(outcome), outcome, 1)
    assert exact["rank_ic"] == pytest.approx(1) and exact["ic"] < 1 and exact["days"] == 40
    noisy = outcome + random.normal(size=len(index))
    by_hand = [noisy[day].corr(outcome[day]) for day in days]
    assert information_coefficients(noisy, outcome, 1)["ic"] == pytest.approx(np.mean(by_hand))
    noise = information_coefficients(pd.Series(random.normal(size=len(index)), index=index), outcome, 1)
    assert abs(noise["ic_t"]) < 3
    # Repeating every value five times adds no information, and the t-value must show that.
    values = pd.Series(random.normal(0.3, 1, 100))
    repeated = pd.Series(np.repeat(values.to_numpy(), 5))
    assert newey_west_t(repeated, 10) < 1.3 * newey_west_t(values, 0) < 0.7 * newey_west_t(repeated, 0)

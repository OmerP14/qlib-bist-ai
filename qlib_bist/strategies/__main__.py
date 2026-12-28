"""Command line for the baseline strategies: ``python -m qlib_bist.strategies --help``."""

import argparse
import sys
from datetime import date
from typing import List, Optional

from qlib_bist.config import RuntimePaths, init_qlib
from qlib_bist.data import describe_universe, load_snapshot
from qlib_bist.markets import TransactionCosts


def main(arguments: Optional[List[str]] = None, *, paths: RuntimePaths = RuntimePaths()) -> int:
    parser = argparse.ArgumentParser(prog="python -m qlib_bist.strategies", description="Simulate the baseline rules.")
    parser.add_argument("name", help="snapshot that was exported with python -m qlib_bist.data export")
    parser.add_argument("--start", type=date.fromisoformat, required=True)
    parser.add_argument("--end", type=date.fromisoformat, required=True)
    parser.add_argument("--account", type=float, default=100_000, help="initial amount in the market's currency")
    parser.add_argument("--buy-rate", type=float, required=True, help="cost as a fraction, for example 0.001")
    parser.add_argument("--sell-rate", type=float, required=True)
    parser.add_argument("--minimum", type=float, default=0.0, help="minimum cost of an order")
    parser.add_argument("--cost-source", required=True, help="where the costs come from, or that they are assumed")
    options = parser.parse_args(arguments)

    data = load_snapshot(paths.snapshots, options.name)
    manifest = init_qlib(paths.qlib_data / options.name, paths=paths)
    if manifest["snapshot"]["name"] != options.name:
        parser.error("the Qlib data was exported from another snapshot")
    shares = {row["instrument_id"] for row in data.instruments.to_pylist() if row["kind"] != "index"}
    universe = describe_universe(data, "all", options.start, options.end, expected_size=len(shares))
    costs = TransactionCosts(
        manifest["currency"],
        options.buy_rate,
        options.sell_rate,
        options.minimum,
        as_of=date.today(),
        source=options.cost_source,
    )

    from .baselines import BASELINES, run_baseline  # after init_qlib, which prepares the environment

    print(universe.label)
    print(f"{len(shares)} instruments. Costs: buy {costs.buy_rate:.3%}, sell {costs.sell_rate:.3%} ({costs.source})")
    if "cash_dividend" not in data.corporate_actions["action_type"].to_pylist():
        print("No dividends in the data: returns are price changes only")
    print(f"{'rule':<30}{'return':>10}{'drawdown':>10}{'costs ' + costs.currency:>12}{'turnover':>10}")
    for rule in BASELINES:
        result = run_baseline(rule, manifest, universe, costs, account=options.account)
        print(
            f"{rule.name:<30}{result.total_return:>10.1%}{result.max_drawdown:>10.1%}"
            f"{result.costs:>12,.0f}{result.turnover / options.account:>9.1f}x"
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())

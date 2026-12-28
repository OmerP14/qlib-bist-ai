"""Command line for local market data: ``python -m qlib_bist.data --help``."""

import argparse
import sys
from collections import Counter
from datetime import date
from pathlib import Path
from typing import List, Optional

import pyarrow as pa

from qlib_bist.config.paths import RuntimePaths

from .importer import import_dataset, read_dataset
from .providers import collect
from .qlib_export import export_qlib
from .quality import DataQualityError, check_quality
from .schemas import MarketData
from .store import save_snapshot


def _print_report(report: pa.Table) -> None:
    counts = Counter((row["severity"], row["dataset"], row["check"]) for row in report.to_pylist())
    for (severity, dataset, check), count in sorted(counts.items()):
        print(f"{severity}: {dataset}.{check}: {count}")
    print(f"{report.num_rows} findings")


def _save(data: MarketData, paths: RuntimePaths, name: str) -> int:
    if data.is_synthetic:
        print("SYNTHETIC DATA: not market data")
    try:
        report = save_snapshot(data, paths.snapshots, name)
    except DataQualityError as error:
        _print_report(check_quality(data))
        print(f"Not saved. {error}")
        return 1
    _print_report(report)
    print(f"Saved snapshot {name} ({data.market.code}, {data.daily_prices.num_rows} prices)")
    return 0


def main(arguments: Optional[List[str]] = None, *, paths: RuntimePaths = RuntimePaths()) -> int:
    parser = argparse.ArgumentParser(prog="python -m qlib_bist.data")
    commands = parser.add_subparsers(dest="command", required=True)
    for command, text in (
        ("import", "check a local dataset directory and save it as a snapshot"),
        ("download", "like import, but get US prices from Twelve Data (needs a free API key)"),
    ):
        sub = commands.add_parser(command, help=text)
        sub.add_argument("directory", type=Path)
        sub.add_argument("name", help="name of the new snapshot")
        if command == "download":
            sub.add_argument("--start", type=date.fromisoformat, required=True)
            sub.add_argument("--end", type=date.fromisoformat, required=True)
    export = commands.add_parser("export", help="convert a snapshot into a Qlib data directory")
    export.add_argument("name")
    options = parser.parse_args(arguments)

    if options.command == "import":
        return _save(import_dataset(options.directory), paths, options.name)
    if options.command == "download":
        from .twelve_data import TwelveDataProvider

        provider = TwelveDataProvider(read_dataset(options.directory), cache=paths.responses)
        data = collect(provider, options.start, options.end)
        for instrument, reason in provider.unavailable.items():
            print(f"No prices for {instrument}: {reason}")
        return _save(data, paths, options.name)
    print(export_qlib(paths.snapshots, options.name, paths.qlib_data))
    return 0


if __name__ == "__main__":
    sys.exit(main())

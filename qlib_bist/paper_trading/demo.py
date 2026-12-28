"""A complete run on invented prices, in a folder of its own. Nothing in it says anything about a real market."""

import csv
import shutil
from datetime import timedelta
from pathlib import Path
from typing import Callable

from qlib_bist.config.paths import RuntimePaths
from qlib_bist.data.synthetic import synthetic_market
from qlib_bist.models.governance import ModelRegistry
from qlib_bist.news.companies import Directory
from qlib_bist.news.kap import SYNTHETIC_TERMS, KapProvider, SyntheticKap
from qlib_bist.news.service import refresh

from .database import Database
from .engine import market_clock, run_cycle, set_up
from .market import build_context, latest_snapshot, read_sectors
from .reports import FileSink, build_report
from .settings import load_settings
from .updates import store

DATABASE = "paper.db"
_SECTORS = ("Banka", "Sanayi", "Enerji", "Perakende", "Teknoloji", "Ulaştırma", "Gıda", "Kimya")


def demo_paths(paths: RuntimePaths) -> RuntimePaths:
    return RuntimePaths(paths.paper / "demo")


def run_demo(paths: RuntimePaths, show: Callable[[str], None], *, sessions: int = 45, shares: int = 40) -> str:
    """Replay invented sessions one after the other, as the bot would meet them. Return the path of the report."""
    if not 2 <= sessions <= 250:
        raise ValueError("Seans sayısı 2 ile 250 arasında olmalı")
    own = demo_paths(paths)
    folder = own.paper
    if own.root.exists():  # only ever contains the previous demo
        shutil.rmtree(own.root)
    folder.mkdir(parents=True)
    show("SENTETİK DEMO: fiyatlar uydurmadır, sonuçların hiçbir anlamı yoktur.")
    data = synthetic_market(shares)
    clock, settings = market_clock("BIST"), load_settings(folder)["BIST"]
    with (folder / "sektorler-BIST.csv").open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(["instrument_id", "sector"])
        for number, code in enumerate(sorted(set(data.daily_prices["instrument_id"].to_pylist()))):
            writer.writerow([code, _SECTORS[number % len(_SECTORS)]])
    last = max(data.daily_prices["date"].to_pylist())
    days = [session.day for session in clock.sessions if session.day <= last][-sessions:]
    registry, models = ModelRegistry(own.models / "registry.jsonl"), folder / "modeller"
    with Database(folder / DATABASE) as db:
        start = clock.ready_at(days[0])
        show(store(db, data, "sentetik-demo", start, snapshots=own.snapshots, synthetic=True))
        entry = latest_snapshot(db, "BIST")
        assert entry is not None
        sectors = read_sectors(folder / "sektorler-BIST.csv")
        codes = sorted(sectors)
        announcements = KapProvider(SyntheticKap(codes), SYNTHETIC_TERMS, is_synthetic=True)
        directory = Directory({code: () for code in codes})
        context = None
        for number, day in enumerate(days):
            now = clock.ready_at(day) + timedelta(minutes=5)
            context = build_context(clock, entry["name"], data, now, sectors=sectors)
            if number == 0:
                for message in set_up(db, settings, context, now, models=models, registry=registry):
                    show(message)
            result = run_cycle(db, context, now, models=models, registry=registry)
            refresh(db, [announcements], directory, lambda: now, force=True)
            if result.waiting:
                raise RuntimeError(f"Demo durdu: {result.waiting}")
            if (number + 1) % 10 == 0 or number + 1 == len(days):
                show(f"{number + 1}/{len(days)} seans işlendi ({day}).")
        return FileSink(Path(folder) / "raporlar").deliver(build_report(db, clock, now, context=context, models=models))

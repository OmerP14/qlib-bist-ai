"""Command line for the models: ``python -m qlib_bist.models --help``.

``select`` sees the validation years only and writes down its choice. ``evaluate``
needs that file and runs once. ``signals`` needs the evaluation, or a model file
that ``import`` has checked, for example one trained on Google Colab.
"""

import argparse
import hashlib
import json
import sys
from dataclasses import asdict, replace
from datetime import date
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import pandas as pd

from qlib_bist.backtesting import ASSUMPTIONS, market_history
from qlib_bist.config import RuntimePaths, init_qlib
from qlib_bist.data import MarketData, check_quality, describe_universe, load_snapshot

from .governance import ModelRegistry, Status, is_exploratory
from .panel import RELATIVE, SLOW, input_names, label_name
from .portable import import_model
from .regressors import FittedModel

HORIZONS = (5, 20)


def _write_once(path: Path, content: Dict[str, Any]) -> None:
    with path.open("x", encoding="utf-8") as stream:  # an existing result is never replaced
        json.dump(content, stream, indent=1, default=str)


def _shares(data: MarketData) -> List[str]:
    return sorted({row["instrument_id"] for row in data.instruments.to_pylist() if row["kind"] == "share"})


def _panel(data: MarketData, directory: Path, digest: str) -> pd.DataFrame:
    from .features import build_panel, feature_config

    key = hashlib.sha256(json.dumps([digest, feature_config(), HORIZONS]).encode()).hexdigest()[:12]
    stored = directory / f"panel-{key}.parquet"
    if stored.is_file():
        return pd.read_parquet(stored)
    panel = build_panel(_shares(data), HORIZONS)
    panel.to_parquet(stored)
    return panel


def _registry(paths: RuntimePaths) -> ModelRegistry:
    return ModelRegistry(paths.models / "registry.jsonl")


def check_file(file: Path, sha256: str) -> Tuple[FittedModel, Dict[str, Any]]:
    """Read a model file from Google Colab and check it, without keeping it."""
    from .features import feature_config

    known = [*feature_config()[1], *(f"RANK_{n}" for n in SLOW), *(f"RELATIVE_{n}" for n in RELATIVE)]
    return import_model(file, sha256=sha256, known_inputs=known)


def import_file(file: Path, sha256: str, paths: RuntimePaths) -> Dict[str, Any]:
    """Check a model file, keep a copy and record it as unvalidated. Return what it says about itself."""
    model, description = check_file(file, sha256)
    paths.models.mkdir(parents=True, exist_ok=True)
    registry = _registry(paths)
    with (paths.models / f"{model.version}.json").open("xb") as stream:  # an imported model is never replaced
        stream.write(file.read_bytes())
    if not registry.history(model.version):
        registry.record(model.version, Status.UNVALIDATED, f"imported; SHA-256 {sha256.strip().lower()}")
    return {"model_version": model.version, "status": registry.status(model.version).value, **description}


def load_imported(version: str, paths: RuntimePaths, *, known_inputs: Sequence[str]) -> Tuple[FittedModel, Dict]:
    """Load a model again with the digest recorded when it was imported."""
    entries = [e["reason"] for e in _registry(paths).history(version) if e["reason"].startswith("imported; SHA-256 ")]
    if not entries:
        raise ValueError(f"{version} was not imported")
    path = paths.models / f"{version}.json"
    return import_model(path, sha256=entries[0].rsplit(" ", 1)[1], known_inputs=known_inputs)


def _imported_model(version: str, horizon: int, market: str, panel: pd.DataFrame, paths: RuntimePaths) -> FittedModel:
    model, about = load_imported(version, paths, known_inputs=input_names(panel))
    if (about["market"], about["horizon"]) != (market, horizon):
        raise ValueError(f"{version} was trained for {about['market']} and {about['horizon']} sessions")
    return model


def main(arguments: Optional[List[str]] = None, *, paths: RuntimePaths = RuntimePaths()) -> int:
    parser = argparse.ArgumentParser(prog="python -m qlib_bist.models")
    commands = parser.add_subparsers(dest="command", required=True)
    for command, text in (
        ("select", "compare the candidate models on validation years"),
        ("evaluate", "test the selected models once on later years"),
        ("signals", "rank the shares on the last session of the data"),
    ):
        sub = commands.add_parser(command, help=text)
        sub.add_argument("name", help="snapshot that was exported with python -m qlib_bist.data export")
        if command != "signals":
            sub.add_argument("--years", type=int, nargs=2, required=True, metavar=("FIRST", "LAST"))
        if command == "evaluate":
            sub.add_argument("--benchmark", help="instrument to compare with, for example an index fund")
        if command == "signals":
            sub.add_argument("--horizon", type=int, choices=HORIZONS, default=HORIZONS[-1])
            sub.add_argument("--model", help="version of an imported model to use instead of training one")
    imported = commands.add_parser("import", help="check a model file from Google Colab and keep a copy")
    imported.add_argument("file", type=Path)
    imported.add_argument("--sha256", required=True, help="digest shown where the model was exported")
    tried = commands.add_parser("try", help="rank invented shares with an imported model, to see that it works here")
    tried.add_argument("version")
    options = parser.parse_args(arguments)
    if options.command == "import":
        print(json.dumps(import_file(options.file, options.sha256, paths)))
        return 0
    if options.command == "try":
        from .trial import try_model

        trial = try_model(options.version, paths)
        print(json.dumps(trial.description))
        print(f"SYNTHETIC prices after {trial.session}, {trial.inputs} inputs. The ranking means nothing.")
        for signal in trial.signals[:5]:
            print(f"{signal.rank:3} {signal.symbol} {signal.predicted_return:+.5f} {signal.model_status}")
        return 0

    directory = paths.research / options.name
    directory.mkdir(parents=True, exist_ok=True)
    data = load_snapshot(paths.snapshots, options.name)
    manifest = init_qlib(paths.qlib_data / options.name, paths=paths)
    digest = manifest["snapshot"]["manifest_sha256"]
    from . import evaluation  # after init_qlib, which prepares the environment

    panel = _panel(data, directory, digest)
    if options.command == "select":
        years = range(options.years[0], options.years[1] + 1)
        # Later rows are removed, not only ignored, so that no step can use them.
        early = panel[panel.index.get_level_values("datetime").year <= max(years)].copy()
        for horizon in HORIZONS:
            late = early.index.get_level_values("datetime").unique().sort_values()[-(horizon + 1) :]
            early.loc[early.index.get_level_values("datetime").isin(late), f"label_{horizon}"] = float("nan")
        selection = evaluation.select(early, HORIZONS, years, {"snapshot": options.name, "sha256": digest})
        _write_once(directory / "selection.json", selection)
        print(pd.DataFrame(selection["trials"]).round(4).to_string(index=False))
        print({horizon: chosen["primary"] for horizon, chosen in selection["chosen"].items()})
        return 0

    if options.command == "evaluate" or not options.model:
        selection = json.loads((directory / "selection.json").read_text(encoding="utf-8"))
        if selection["data"]["sha256"] != digest:
            parser.error("the models were selected on other data")
    if options.command == "evaluate":
        years = range(options.years[0], options.years[1] + 1)
        if (directory / "evaluation.json").exists():
            parser.error("the test years were already used; repeating the test after changes would be misleading")
        predictions, quality = evaluation.predict_test_years(panel, selection, years)
        days = predictions.index.get_level_values("datetime")
        label = describe_universe(
            data, "all", days.min().date(), days.max().date(), expected_size=len(_shares(data))
        ).label
        exploratory = is_exploratory(data.market.code, days.min().date(), days.max().date()) and not data.is_synthetic
        if exploratory:
            label = f"EXPLORATORY, results of this period were seen before. {label}"
        history, assumptions = market_history(data), ASSUMPTIONS[data.market.code]
        strategies = {
            name: evaluation.compare_strategies(history, panel, predictions, used, benchmark=options.benchmark)
            for name, used in (
                ("whole shares", assumptions),
                ("fractional shares", replace(assumptions, whole_shares=False)),
            )
        }
        content = {
            "label": label,
            "exploratory": exploratory,
            "model_status": Status.UNVALIDATED.value,
            "test_years": list(years),
            "assumptions": asdict(assumptions),
            "dividends_included": "cash_dividend" in data.corporate_actions["action_type"].to_pylist(),
            "information": quality,
            "strategies": strategies,
        }
        _write_once(directory / "evaluation.json", content)
        predictions.to_parquet(directory / "predictions.parquet")
        print(label)
        print(pd.DataFrame(quality).drop(columns="rank_ic_by_year").round(4).to_string(index=False))
        for name, rows in strategies.items():
            print(f"\n{name}")
            print(pd.DataFrame(rows).drop(columns="notes").round(3).to_string(index=False))
        return 0

    from .regressors import train
    from .signals import as_records, make_signals
    from .walk_forward import TRAINING_STEP

    level = panel.index.get_level_values("datetime")
    days = level.unique().sort_values()
    if options.model:
        model = _imported_model(options.model, options.horizon, data.market.code, panel, paths)
        label = describe_universe(data, "all", days[-1].date(), days[-1].date(), expected_size=len(_shares(data))).label
        proof = "Imported model. It has no out-of-sample test in this installation"
    else:
        tested = json.loads((directory / "evaluation.json").read_text(encoding="utf-8"))
        chosen = selection["chosen"][str(options.horizon)]
        name = f"{chosen['primary']} {options.horizon}d"
        quality = next(row for row in tested["information"] if row["name"] == name)
        known = days[: -(options.horizon + 1)][::-TRAINING_STEP]
        spec = evaluation.spec_from(chosen["families"][chosen["primary"]])
        rows = panel[level.isin(known)]
        model = train(spec, rows, label_name(options.horizon), input_names(panel), selection["data"])
        label, proof = tested["label"], evaluation.evidence(quality, tested["test_years"])
    recent = str(days[-HORIZONS[-1]].date())
    findings = {
        row["subject"]: f"{row['check']} on {row['date']}"
        for row in check_quality(data).to_pylist()
        if row["subject"] and row["date"] and str(row["date"]) >= recent
    }
    signals = make_signals(
        model,
        panel[level == days[-1]],
        market=data.market.code,
        horizon=options.horizon,
        evidence=proof,
        status=_registry(paths).status(model.version),
        top=evaluation.TOP,
        today=date.today(),
        findings=findings,
    )
    records = as_records(signals)
    output = directory / f"signals-{days[-1].date()}-{options.horizon}d-{model.version}.json"
    content = {"label": label, "is_synthetic": manifest["is_synthetic"], "signals": records}
    output.write_text(json.dumps(content, indent=1), encoding="utf-8")
    print(f"{label}\nModel status: {signals[0].model_status}\n{signals[0].evidence}\n{signals[0].disclaimer}")
    columns = ["rank", "symbol", "classification", "predicted_return", "data_quality", "explanation"]
    print(pd.DataFrame(records)[columns].to_string(index=False))
    print(output)
    return 0


if __name__ == "__main__":
    sys.exit(main())

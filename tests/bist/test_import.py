"""Import of local files, on the documented template and on broken copies of it."""

import hashlib
import pickle
import shutil
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from qlib_bist.config import RuntimePaths
from qlib_bist.data import DatasetImportError, SchemaError, check_quality, import_dataset, importer, load_snapshot
from qlib_bist.data.__main__ import main

TEMPLATE = Path(__file__).resolve().parents[2] / "docs" / "data" / "template"


@pytest.fixture
def dataset(tmp_path):
    shutil.copytree(TEMPLATE, tmp_path / "dataset")
    return tmp_path / "dataset"


def edit(dataset, name, old, new):
    text = (dataset / name).read_text(encoding="utf-8")
    assert old in text
    (dataset / name).write_text(text.replace(old, new, 1), encoding="utf-8")


def test_template_imports_without_findings(dataset):
    data = import_dataset(dataset)
    assert check_quality(data, index_sizes={"XEXMP": 1}).num_rows == 0
    assert (data.market.code, data.is_synthetic, data.daily_prices.num_rows) == ("BIST", True, 3)
    session = data.trading_calendar.to_pylist()[1]
    assert (session["open_at"].hour, session["close_at"].hour) == (7, 15)  # UTC, three hours behind Istanbul


def test_provenance_names_the_exact_file(dataset):
    data = import_dataset(dataset)
    sources = {row["provenance_id"]: row for row in data.provenance.to_pylist()}
    row = sources[data.daily_prices["provenance_id"][0].as_py()]
    assert row["content_sha256"] == hashlib.sha256((dataset / "daily_prices.csv").read_bytes()).hexdigest()
    assert "Written for this repository" in row["source"]


def test_parquet_gives_the_same_table_as_csv(dataset):
    prices = import_dataset(dataset).daily_prices.drop_columns("provenance_id")
    (dataset / "daily_prices.csv").unlink()
    pq.write_table(prices, dataset / "daily_prices.parquet")
    assert import_dataset(dataset).daily_prices.drop_columns("provenance_id").equals(prices)


@pytest.mark.parametrize(
    "name, old, new, message",
    [
        ("daily_prices.csv", "turnover", "value", "columns must be exactly"),
        ("daily_prices.csv", "open,high", "open,open", "columns must be exactly"),
        ("daily_prices.csv", "150000", "150000.5", "daily_prices.csv"),
        ("daily_prices.csv", "10.20,150000", ",150000", "null values are not allowed"),
        ("daily_prices.csv", "10.20,150000", "n/a,150000", "daily_prices.csv"),
        ("daily_prices.csv", "10.20,150000", '"10,20",150000', "daily_prices.csv"),
        ("daily_prices.csv", "2024-01-03", "03.01.2024", "daily_prices.csv"),
        ("daily_prices.csv", "EXMPL,2024-01-03,", "2024-01-03,", "daily_prices.csv"),
        ("trading_calendar.csv", "18:00", "6pm", "trading_calendar.csv"),
        ("corporate_actions.csv", "18:30:00+03:00", "18:30:00", "corporate_actions.csv"),
        ("corporate_actions.csv", "split", "gift", "unknown values"),
        ("instruments.csv", "XIST", "XNAS", "unknown values"),
        ("dataset.toml", 'market = "BIST"', 'market = "MARS"', "Unknown market"),
        ("dataset.toml", "is_synthetic = true", "", "is_synthetic is missing"),
        ("dataset.toml", "is_synthetic = true", 'is_synthetic = "no"', "must be of type bool"),
        ("dataset.toml", '"Written for this repository"', '" "', "authorisation is empty"),
        ("dataset.toml", "12:00:00+03:00", "12:00:00", "time zone"),
        ("dataset.toml", 'provider = "Example"', 'provider = "Example"\ntypo = 1', "unknown entries"),
    ],
)
def test_malformed_input_is_refused(dataset, name, old, new, message):
    edit(dataset, name, old, new)
    with pytest.raises((DatasetImportError, SchemaError, ValueError), match=message):
        import_dataset(dataset)


def test_unexpected_files_are_refused(dataset):
    for name in ("daily_prices.pkl", "prices.csv", "daily_prices.parquet", "daily_prices.CSV.exe"):
        (dataset / name).write_bytes(pickle.dumps({}))
        with pytest.raises(DatasetImportError, match="Unexpected entry|both CSV and Parquet"):
            import_dataset(dataset)
        (dataset / name).unlink()


def test_required_tables(dataset):
    (dataset / "daily_prices.csv").unlink()
    with pytest.raises(DatasetImportError, match="daily_prices is missing"):
        import_dataset(dataset)


def test_absent_optional_tables_are_reported(dataset):
    for name in ("corporate_actions", "index_membership", "market_segments", "price_limits"):
        (dataset / f"{name}.csv").unlink()
    checks = {row["check"] for row in check_quality(import_dataset(dataset)).to_pylist()}
    assert checks == {"no_corporate_actions", "no_index_membership", "limit_unknown"}


def test_digests_are_verified(dataset):
    digest = hashlib.sha256((dataset / "daily_prices.csv").read_bytes()).hexdigest()
    with (dataset / "dataset.toml").open("a", encoding="utf-8") as stream:
        stream.write(f'\n[sha256]\n"daily_prices.csv" = "{digest}"\n')
    import_dataset(dataset)
    edit(dataset, "daily_prices.csv", "150000", "150001")
    with pytest.raises(DatasetImportError, match="SHA-256"):
        import_dataset(dataset)


def test_size_limits(dataset, monkeypatch):
    monkeypatch.setattr(importer, "MAX_FILE_BYTES", 100)
    with pytest.raises(DatasetImportError, match="larger than the limit"):
        import_dataset(dataset)


def test_highly_compressed_parquet_is_refused(dataset, monkeypatch):
    (dataset / "price_limits.csv").unlink()
    table = pa.table({"segment": ["yildiz"] * 100_000})
    pq.write_table(table, dataset / "price_limits.parquet", use_dictionary=False, compression="zstd")
    monkeypatch.setattr(importer, "MAX_UNCOMPRESSED_BYTES", 500_000)
    assert (dataset / "price_limits.parquet").stat().st_size < 50_000
    with pytest.raises(DatasetImportError, match="uncompressed"):
        import_dataset(dataset)


def test_command_line(dataset, tmp_path, capsys):
    paths = RuntimePaths(tmp_path / "var")
    assert main(["import", str(dataset), "example"], paths=paths) == 0
    assert "SYNTHETIC DATA" in capsys.readouterr().out
    assert load_snapshot(paths.snapshots, "example").daily_prices.num_rows == 3
    assert main(["export", "example"], paths=paths) == 0
    assert (paths.qlib_data / "example" / "qlib_bist.json").is_file()
    edit(dataset, "daily_prices.csv", "10.40", "1.40")
    assert main(["import", str(dataset), "broken"], paths=paths) == 1
    output = capsys.readouterr().out
    assert "error: daily_prices.invalid_ohlc: 1" in output and "Not saved" in output
    assert not (paths.snapshots / "broken").exists()


@pytest.mark.parametrize(
    "entry, message",
    [('EXMPL = "x"', "entries of the form"), ('[exclude_prices.EXMPL]\nsoon = "x"', "not a date")],
)
def test_malformed_exclusions_are_refused(dataset, entry, message):
    with (dataset / "dataset.toml").open("a", encoding="utf-8") as stream:
        stream.write(f"\n[exclude_prices]\n{entry}\n")
    with pytest.raises(DatasetImportError, match=message):
        import_dataset(dataset)

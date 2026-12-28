"""US calendar and the Twelve Data adapter. Responses are invented in the documented format; nothing is downloaded."""

import io
import json
import os
from dataclasses import replace
from datetime import date, datetime, timezone

import pyarrow as pa
import pytest

from qlib_bist.data import DatasetImportError, check_quality, collect, read_dataset
from qlib_bist.data.calendars import us_calendar
from qlib_bist.data.twelve_data import ProviderError, TwelveDataProvider, find_api_key
from qlib_bist.markets import get_market

KEY = "k-secret"
META = {"symbol": "TSTA", "exchange": "NASDAQ", "currency": "USD"}
START, END = date(2024, 7, 1), date(2024, 7, 5)


def test_us_calendar():
    rows = {
        r["date"]: r
        for r in us_calendar(get_market("US"), date(2024, 1, 1), date(2027, 12, 31), provenance_id="x").to_pylist()
    }
    sessions = {
        year: sum(r["session_type"] != "closed" for d, r in rows.items() if d.year == year)
        for year in (2024, 2025, 2026, 2027)
    }
    assert sessions == {2024: 252, 2025: 250, 2026: 251, 2027: 251}
    assert rows[date(2024, 7, 3)]["session_type"] == "half"
    # 9:30 in New York is 14:30 UTC in winter and 13:30 UTC in summer.
    assert rows[date(2024, 1, 2)]["open_at"].hour == 14 and rows[date(2024, 7, 2)]["open_at"].hour == 13
    with pytest.raises(ValueError, match="covers 2008 to 2027"):
        us_calendar(get_market("US"), date(2007, 1, 1), date(2024, 1, 1), provenance_id="x")
    with pytest.raises(ValueError, match="No built-in calendar"):
        us_calendar(get_market("BIST"), START, END, provenance_id="x")


def test_us_calendar_before_2024_follows_the_holiday_rules():
    rows = us_calendar(get_market("US"), date(2008, 1, 1), date(2023, 12, 31), provenance_id="x").to_pylist()
    kinds = {row["date"]: row["session_type"] for row in rows}
    sessions = [sum(kind != "closed" for day, kind in kinds.items() if day.year == year) for year in range(2008, 2024)]
    # Published session counts of the NYSE.
    assert sessions == [253, 252, 252, 252, 250, 252, 252, 252, 252, 251, 251, 252, 253, 252, 251, 250]
    closed = ["2012-10-29", "2018-12-05", "2010-04-02", "2010-12-24", "2021-12-24", "2022-06-20", "2023-01-02"]
    assert {kinds[date.fromisoformat(day)] for day in closed} == {"closed"}
    # New Year on a Saturday is not moved to the Friday before, and Juneteenth starts in 2022.
    assert {kinds[date.fromisoformat(day)] for day in ("2010-12-31", "2021-12-31", "2021-06-18")} == {"full"}
    assert {kinds[date.fromisoformat(day)] for day in ("2008-07-03", "2012-11-23", "2019-12-24")} == {"half"}
    listed, rules = us_rules_and_list()
    assert listed == rules


def us_rules_and_list():
    """Compare the rules with the official lists, except for the day of mourning in 2025."""
    from qlib_bist.data import calendars

    listed = [set(map(date.fromisoformat, text.split())) for text in (calendars._US_CLOSED, calendars._US_EARLY)]
    listed[0].discard(date(2025, 1, 9))
    years = [calendars._us_rules(year) for year in range(2024, 2028)]
    return listed, [set().union(*(year[side] for year in years)) for side in (0, 1)]


@pytest.fixture
def reference(tmp_path):
    (tmp_path / "dataset.toml").write_text("""market = "US"
provider = "Test"
source = "Invented for tests"
retrieved_at = 2026-12-28T12:00:00Z
authorisation = "Test"
redistribution_allowed = false
is_synthetic = false
[builtin_calendar]
start = 2024-07-01
end = 2024-07-05
""")
    (tmp_path / "instruments.csv").write_text(
        "instrument_id,symbol,exchange,kind,name,isin,valid_from,valid_to\n"
        "TSTA,TSTA,XNAS,share,Test A,,2020-01-01,\nTSTB,TSTB,XNYS,share,Test B,,2020-01-01,\n"
    )
    return read_dataset(tmp_path)


class FakeSession:
    """Stands in for ``requests.Session`` and records what would have been sent."""

    def __init__(self, status=200, **changes):
        self.requests, self.status, self.changes = [], status, changes

    def get(self, url, params, headers, **options):
        self.requests.append((url, params, headers, options))
        days = ["2024-07-01", "2024-07-02", "2024-07-03", "2024-07-05", "2024-07-08"]
        answer = {
            "meta": {"symbol": params["symbol"], "exchange": params["exchange"], "currency": "USD"}
            | {"mic_code": {"NASDAQ": "XNGS", "NYSE": "XNYS"}[params["exchange"]]},
            "values": [
                {"datetime": day, "open": "10.0", "high": "11.0", "low": "9.0", "close": "10.5", "volume": "100"}
                for day in days
            ],
            "status": "ok",
            **self.changes.get(params["symbol"], {}),
        }
        return FakeResponse(self.status, json.dumps(answer).encode())


class FakeResponse:
    def __init__(self, status, content):
        self.status_code, self.raw = status, self
        self._stream = io.BytesIO(content)

    def read(self, amount, decode_content):
        return self._stream.read(amount)

    def __enter__(self):
        return self

    def __exit__(self, *_):
        pass


def provider(reference, session, sleeps=None, cache=None):
    now = lambda: datetime(2026, 12, 28, tzinfo=timezone.utc)  # noqa: E731
    return TwelveDataProvider(
        reference,
        api_key=KEY,
        cache=cache,
        session=session,
        sleep=(sleeps if sleeps is not None else []).append,
        now=now,
    )


def test_download_within_the_documented_limits(reference):
    session, sleeps = FakeSession(), []
    data = collect(provider(reference, session, sleeps), START, END)
    assert data.daily_prices.num_rows == 8  # two instruments, four sessions, nothing outside the period
    assert not data.is_synthetic
    assert {r["check"] for r in check_quality(data).to_pylist()} == {"no_corporate_actions", "no_index_membership"}
    assert len(sleeps) == 1 and sleeps[0] >= 60 / 8
    for url, params, headers, options in session.requests:
        assert url.startswith("https://api.twelvedata.com/")
        assert params["adjust"] == "none"
        assert headers == {"Authorization": f"apikey {KEY}"} and KEY not in url + str(params)
        assert options["allow_redirects"] is False
    assert KEY not in str(data.provenance.to_pylist())


def test_answers_are_reused_and_checked(reference, tmp_path):
    session, sleeps, cache = FakeSession(), [], tmp_path / "cache"
    first = provider(reference, session, sleeps, cache).fetch(START, END)
    second = provider(reference, session, sleeps, cache).fetch(START, END)
    assert len(session.requests) == 2 and len(sleeps) == 1  # nothing is requested twice, and no time is lost
    assert first["daily_prices"].equals(second["daily_prices"]) and first["provenance"].equals(second["provenance"])
    assert KEY not in "".join(path.read_text() for path in cache.iterdir())
    answer = next(path for path in cache.glob("*.json") if not path.name.endswith(".meta.json"))
    answer.write_bytes(answer.read_bytes().replace(b"10.5", b"10.6"))
    with pytest.raises(ProviderError, match="has changed"):
        provider(reference, session, sleeps, cache).fetch(START, END)


def test_unavailable_symbols_are_reported_as_missing(reference):
    source = provider(reference, FakeSession(TSTB={"status": "error", "code": 404, "message": "not found"}))
    data = collect(source, START, END)
    assert list(source.unavailable) == ["TSTB"]
    missing = [r["subject"] for r in check_quality(data).to_pylist() if r["check"] == "missing_observation"]
    assert missing == ["TSTB"] * 4


@pytest.mark.parametrize(
    "session, message",
    [
        (FakeSession(status=429), "HTTP status 429"),
        (FakeSession(status=302), "HTTP status 302"),
        (FakeSession(TSTA={"status": "error", "code": 429}), "error 429"),
        (FakeSession(TSTA={"meta": {"symbol": "TSTA", "exchange": "NASDAQ", "currency": "EUR"}}), "currency USD"),
        (FakeSession(TSTA={"meta": {"symbol": "OTHER", "exchange": "NASDAQ", "currency": "USD"}}), "symbol TSTA"),
        (FakeSession(TSTA={"meta": META | {"mic_code": "XNYS"}}), "received MIC 'XNYS'"),
        (FakeSession(TSTA={"values": [{"datetime": "2024-07-01"}]}), "Unexpected values"),
        (FakeSession(TSTA={"values": [{}] * 5000}), "shorter period"),
    ],
)
def test_unexpected_answers_stop_the_download(reference, session, message):
    with pytest.raises(ProviderError, match=message) as error:
        collect(provider(reference, session), START, END)
    assert KEY not in str(error.value) and len(session.requests) == 1


def test_adapter_preconditions(reference, monkeypatch):
    monkeypatch.delenv("TWELVE_DATA_API_KEY", raising=False)
    monkeypatch.setattr("qlib_bist.data.twelve_data.find_api_key", lambda: None)
    with pytest.raises(ProviderError, match="TWELVE_DATA_API_KEY"):
        TwelveDataProvider(reference)
    with pytest.raises(ValueError, match="before today"):
        provider(reference, FakeSession()).fetch(START, date(2026, 12, 28))


def test_large_moves_are_reported_where_no_price_limit_exists(reference):
    halved = [
        {"datetime": day, "open": p, "high": p, "low": p, "close": p, "volume": "100"}
        for day, p in (("2024-07-01", "10"), ("2024-07-02", "5"), ("2024-07-03", "5"), ("2024-07-05", "5"))
    ]
    data = collect(provider(reference, FakeSession(TSTA={"values": halved})), START, END)
    moves = [(r["subject"], r["date"]) for r in check_quality(data).to_pylist() if r["check"] == "large_price_move"]
    assert moves == [("TSTA", date(2024, 7, 2))]


def test_key_is_read_from_the_env_file_and_not_exported(tmp_path, monkeypatch):
    monkeypatch.delenv("TWELVE_DATA_API_KEY", raising=False)
    env_file = tmp_path / ".env"
    assert find_api_key(env_file) is None
    env_file.write_text(f'OTHER=x\nTWELVE_DATA_API_KEY="{KEY}"\n', encoding="utf-8")
    assert find_api_key(env_file) == KEY
    assert KEY not in os.environ.values()
    monkeypatch.setenv("TWELVE_DATA_API_KEY", "from-environment")
    assert find_api_key(env_file) == "from-environment"


def test_isolated_prices_are_reported_and_can_be_left_out(reference):
    bad = [
        {"datetime": day, "open": "10", "high": "10", "low": low, "close": "10", "volume": "100"}
        for day, low in (("2024-07-01", "10"), ("2024-07-02", "2.5"), ("2024-07-03", "10"), ("2024-07-05", "10"))
    ]
    session = FakeSession(TSTA={"values": bad})
    found = check_quality(collect(provider(reference, session), START, END)).to_pylist()
    assert [(r["subject"], r["date"]) for r in found if r["check"] == "isolated_price"] == [("TSTA", date(2024, 7, 2))]

    fixed = replace(reference, excluded_prices={("TSTA", date(2024, 7, 2)): "wrong low"})
    data = collect(provider(fixed, session), START, END)
    checks = [r["check"] for r in check_quality(data).to_pylist()]
    assert "isolated_price" not in checks and "missing_observation" in checks  # the gap stays visible
    unknown = replace(reference, excluded_prices={("TSTA", date(2024, 7, 4)): "typo"})
    with pytest.raises(DatasetImportError, match="do not exist"):
        collect(provider(unknown, session), START, END)


def test_prices_before_the_listing_date_are_left_out(reference):
    rows = reference.tables["instruments"].to_pylist()
    rows[0]["valid_from"] = date(2024, 7, 3)
    instruments = pa.Table.from_pylist(rows, schema=reference.tables["instruments"].schema)
    later = replace(reference, tables={**reference.tables, "instruments": instruments})
    prices = collect(provider(later, FakeSession()), START, END).daily_prices.to_pylist()
    assert min(r["date"] for r in prices if r["instrument_id"] == "TSTA") == date(2024, 7, 3)

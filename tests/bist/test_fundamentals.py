"""Point-in-time financial statements. All companies and figures are invented."""

from datetime import date, datetime, timedelta, timezone

import pyarrow as pa
import pyarrow.csv as pa_csv
import pytest

from qlib_bist.data import DataPermissionError, ProviderTerms
from qlib_bist.fundamentals import FACTS_SCHEMA, as_known, check_facts, collect_facts, compute_metrics, read_facts
from qlib_bist.fundamentals.sec_edgar import SecEdgarProvider, parse_company_facts

FLOWS = {
    "revenue": 1000.0,
    "gross_profit": 400.0,
    "operating_profit": 200.0,
    "depreciation": 50.0,
    "net_income": 100.0,
    "eps": 2.0,
    "operating_cash_flow": 150.0,
    "capital_expenditure": 60.0,
}
STOCKS = {
    "total_assets": 2000.0,
    "total_liabilities": 1200.0,
    "equity": 800.0,
    "debt": 500.0,
    "cash": 100.0,
    "shares_outstanding": 50.0,
}


def utc(*parts):
    return datetime(*parts, tzinfo=timezone.utc)


def report(end, published, filing, *, start=None, scale=1.0, power=None, items=None, **changes):
    start = start or date(end.year, 1, 1)
    rows = []
    for item, value in {**FLOWS, **STOCKS}.items():
        if items is None or item in items:
            rows.append(
                {
                    "instrument_id": "SYN",
                    "item": item,
                    "period_start": start if item in FLOWS else None,
                    "period_end": end,
                    "value": value * (scale if item != "shares_outstanding" else 1),
                    "currency": "TRY",
                    "consolidated": True,
                    "purchasing_power_date": power,
                    "published_at": published,
                    "filing_id": filing,
                    "source": "tests",
                    "is_synthetic": True,
                    **changes,
                }
            )
    return rows


def table(*reports):
    return check_facts(pa.Table.from_pylist([row for rows in reports for row in rows], schema=FACTS_SCHEMA))


FY24 = report(date(2024, 12, 31), utc(2025, 3, 10), "F24", scale=0.8)
FY25 = report(date(2025, 12, 31), utc(2026, 3, 10), "F25")


def test_metrics():
    result = compute_metrics(table(FY24, FY25), "SYN", utc(2026, 4, 1), price=30.0, price_currency="TRY")
    values = {name: metric.value for name, metric in result.items()}
    assert "SYNTHETIC DATA" in result["report"].note and "TRY" in result["report"].note
    expected = {
        "revenue": 1000,
        "revenue_growth": 0.25,
        "net_income": 100,
        "earnings_growth": 0.25,
        "eps": 2,
        "operating_cash_flow": 150,
        "free_cash_flow": 90,
        "total_assets": 2000,
        "total_liabilities": 1200,
        "equity": 800,
        "debt": 500,
        "gross_margin": 0.4,
        "operating_margin": 0.2,
        "net_margin": 0.1,
        "return_on_equity": 0.125,
        "return_on_assets": 0.05,
        "debt_to_equity": 0.625,
        "market_cap": 1500,
        "price_to_earnings": 15,
        "price_to_book": 1.875,
        "enterprise_value": 1900,
        "ev_to_sales": 1.9,
        "ev_to_ebitda": 7.6,
    }
    assert {k: v for k, v in values.items() if k != "report"} == pytest.approx(expected)
    split = compute_metrics(table(FY25), "SYN", utc(2026, 4, 1), price=15.0, price_currency="TRY", share_ratio=2.0)
    assert split["market_cap"].value == 1500


def test_reports_count_from_their_publication_not_from_their_closing_date():
    facts = table(FY24, FY25)
    before = compute_metrics(facts, "SYN", utc(2026, 3, 9, 23))
    assert before["revenue"].value == 800 and "2024-12-31" in before["report"].note
    assert compute_metrics(facts, "SYN", utc(2026, 3, 10))["revenue"].value == 1000
    assert compute_metrics(facts, "SYN", utc(2025, 3, 9))["report"].note == "no balance sheet had been published"
    assert "too old" in compute_metrics(facts, "SYN", utc(2028, 1, 1))["report"].note
    with pytest.raises(ValueError, match="time zone"):
        as_known(facts, datetime(2026, 1, 1))


def test_a_restatement_is_unknown_until_it_is_published():
    fixed = report(date(2025, 12, 31), utc(2026, 5, 20), "F25-A", scale=0.5)
    facts = table(FY24, FY25, fixed)
    assert compute_metrics(facts, "SYN", utc(2026, 5, 19))["net_income"].value == 100
    assert compute_metrics(facts, "SYN", utc(2026, 5, 21))["net_income"].value == 50
    assert facts.num_rows == 3 * len(FY25)  # every version is kept


def test_later_facts_never_change_an_earlier_view():
    facts = table(FY24, FY25, report(date(2026, 3, 31), utc(2026, 5, 1), "Q1", scale=9))
    moment = utc(2026, 4, 1)
    kept = pa.Table.from_pylist([r for r in facts.to_pylist() if r["published_at"] <= moment], schema=FACTS_SCHEMA)
    assert compute_metrics(facts, "SYN", moment) == compute_metrics(kept, "SYN", moment)


def test_twelve_months_from_parts_of_a_year():
    now = report(date(2026, 6, 30), utc(2026, 8, 10), "H26", scale=0.7)
    before = report(date(2025, 6, 30), utc(2025, 8, 10), "H25", scale=0.4)
    result = compute_metrics(table(FY24, FY25, before, now), "SYN", utc(2026, 9, 1))
    assert result["revenue"].value == pytest.approx(1000 + 700 - 400)
    assert result["eps"].value is None and "cannot be added" in result["eps"].note
    partial = compute_metrics(table(FY25, now), "SYN", utc(2026, 9, 1))
    assert partial["revenue"].value is None and partial["total_assets"].value == pytest.approx(1400)


def test_inflation_adjusted_figures_are_never_mixed():
    end, last = date(2025, 12, 31), date(2024, 12, 31)
    adjusted = report(end, utc(2026, 3, 10), "F25", power=end)
    old = report(last, utc(2025, 3, 10), "F24", scale=0.8, power=last)
    # Without last year's figures in this year's purchasing power, growth would mostly be inflation.
    alone = compute_metrics(table(old, adjusted), "SYN", utc(2026, 4, 1))
    assert alone["revenue_growth"].value is None and "same basis" in alone["revenue_growth"].note
    assert "purchasing power of 2025-12-31" in alone["report"].note
    comparison = report(last, utc(2026, 3, 10), "F25", scale=1.25, power=end)
    both = compute_metrics(table(old, adjusted, comparison), "SYN", utc(2026, 4, 1))
    assert both["revenue_growth"].value == pytest.approx(-0.2)
    half = report(date(2026, 6, 30), utc(2026, 8, 10), "H26", scale=0.7, power=date(2026, 6, 30))
    mixed = compute_metrics(table(adjusted, half), "SYN", utc(2026, 9, 1))
    assert mixed["revenue"].value is None


def test_missing_or_meaningless_figures_stay_empty():
    without = table(report(date(2025, 12, 31), utc(2026, 3, 10), "F", items={"total_assets", "revenue", "equity"}))
    result = compute_metrics(without, "SYN", utc(2026, 4, 1), price=30.0, price_currency="TRY")
    empty = {name for name, metric in result.items() if metric.value is None and name != "report"}
    assert empty >= {"net_income", "debt_to_equity", "market_cap", "revenue_growth", "enterprise_value"}
    assert all(result[name].note for name in empty)
    loss = [{**r, "value": -5.0} if r["item"] in ("net_income", "equity") else r for r in FY25]
    result = compute_metrics(table(loss), "SYN", utc(2026, 4, 1), price=30.0, price_currency="TRY")
    assert result["net_income"].value == -5
    assert all(result[n].value is None for n in ("price_to_earnings", "price_to_book", "return_on_equity"))
    foreign = compute_metrics(table(FY25), "SYN", utc(2026, 4, 1), price=30.0, price_currency="USD")
    assert foreign["price_to_earnings"].value is None and "USD" in foreign["price_to_earnings"].note


@pytest.mark.parametrize(
    "change, problem",
    [
        ({"item": "confidence"}, "unknown item"),
        ({"published_at": utc(2025, 12, 1)}, "published before"),
        ({"value": float("nan")}, "not a number"),
        ({"purchasing_power_date": date(2025, 1, 1)}, "purchasing power"),
        ({"period_start": date(2026, 1, 1)}, "ends before"),
        ({"period_start": None}, "does not fit"),
    ],
)
def test_wrong_rows_are_refused(change, problem):
    rows = [{**FY25[0], **change}]
    with pytest.raises(ValueError, match=problem):
        check_facts(pa.Table.from_pylist(rows, schema=FACTS_SCHEMA))


def test_schema_and_files(tmp_path):
    facts = table(FY25)
    with pytest.raises(ValueError, match="duplicate"):
        table(FY25, FY25)
    with pytest.raises(ValueError, match="columns"):
        check_facts(facts.drop_columns("published_at"))
    with pytest.raises(ValueError, match="time zone"):
        check_facts(facts.set_column(8, "published_at", facts["published_at"].cast(pa.timestamp("us"))))
    pa_csv.write_csv(facts, tmp_path / "facts.csv")
    assert read_facts(tmp_path / "facts.csv").equals(facts)
    with pytest.raises(ValueError, match="supported"):
        read_facts(tmp_path / "facts.pkl")


def test_a_provider_without_confirmed_terms_is_not_used():
    class Kap:
        terms = ProviderTerms("KAP", "https://kap.org.tr", date(2026, 12, 28), None, None, False, False, "unclear")

        def fetch(self, instruments):
            raise AssertionError("must not be called")

    with pytest.raises(DataPermissionError):
        collect_facts(Kap(), ["SYN"])
    SecEdgarProvider.terms.require_collection_allowed()


def test_sec_answers():
    def fact(value, end, filed, form="10-K", start=None, accession="a-1"):
        entry = {"val": value, "end": end, "filed": filed, "form": form, "accn": accession}
        return {**entry, "start": start} if start else entry

    year = {"start": "2025-01-01", "end": "2025-12-31", "filed": "2026-02-10"}
    answer = {
        "facts": {
            "us-gaap": {
                "Revenues": {"units": {"USD": [fact(9, **year), fact(1, **year, form="8-K", accession="a-2")]}},
                "RevenueFromContractWithCustomerExcludingAssessedTax": {"units": {"USD": [fact(10, **year)]}},
                "Assets": {"units": {"USD": [fact(50, "2025-12-31", "2026-02-10")]}},
                "Unknown": {"units": {"USD": [fact(7, "2025-12-31", "2026-02-10")]}},
            }
        }
    }
    rows = parse_company_facts("SYN", answer, "test")
    facts = check_facts(pa.Table.from_pylist(rows, schema=FACTS_SCHEMA))
    assert {r["item"]: r["value"] for r in facts.to_pylist()} == {"revenue": 10.0, "total_assets": 50.0}
    # Only the day is known, so the report counts from the end of that day in New York.
    known = facts["published_at"][0].as_py()
    assert known == utc(2026, 2, 11, 4, 59, 59)
    assert as_known(facts, known - timedelta(seconds=1)).empty and len(as_known(facts, known)) == 2

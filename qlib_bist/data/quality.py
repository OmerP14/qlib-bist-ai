"""Data quality checks.

Checks report problems; they never repair data. An error means the data must not
be used. A warning needs a person to look at it, because it can be legitimate: a
missing price, for example, may be a trading halt.
"""

from typing import List, Mapping, Optional, Tuple

import duckdb
import pyarrow as pa

from .schemas import KEYS, QUALITY_REPORT_SCHEMA, MarketData

_INTERVAL_TABLES = {
    "instruments": "instrument_id",
    "index_membership": "index_code || ':' || instrument_id",
    "market_segments": "instrument_id",
    "price_limits": "segment",
}

# Half a price step around the limit, as a share of the price, is at most 0.5%
# for prices of 1 lira and above.
_LIMIT_TOLERANCE = 0.005

# (dataset, check, severity, query returning subject, date, detail)
_CHECKS = [
    (
        "daily_prices",
        "invalid_ohlc",
        "error",
        """SELECT instrument_id, date, format('open {} high {} low {} close {}', open, high, low, close)
        FROM daily_prices
        WHERE NOT (isfinite(open) AND isfinite(high) AND isfinite(low) AND isfinite(close) AND low > 0
                   AND low <= least(open, close) AND high >= greatest(open, close))""",
    ),
    (
        "daily_prices",
        "isolated_price",
        "warning",
        # Far from the close before and from the next open, in the same direction: usually an error of the source.
        """SELECT instrument_id, date, format('{} {} between a close of {} and an open of {}', field, price, before, after)
        FROM (SELECT instrument_id, date, before, after, unnest(['open', 'high', 'low', 'close']) AS field,
                     unnest([open, high, low, close]) AS price
              FROM (SELECT *, lag(close) OVER w AS before, lead(open) OVER w AS after
                    FROM daily_prices WINDOW w AS (PARTITION BY instrument_id ORDER BY date)))
        WHERE before IS NOT NULL AND after IS NOT NULL
          AND (price < 0.6 * least(before, after) OR price > greatest(before, after) / 0.6)""",
    ),
    (
        "daily_prices",
        "negative_volume",
        "error",
        "SELECT instrument_id, date, 'volume or turnover is negative' FROM daily_prices WHERE volume < 0 OR turnover < 0",
    ),
    (
        "daily_prices",
        "price_without_session",
        "error",
        """SELECT p.instrument_id, p.date, 'the market was closed, or the date is not in the calendar'
        FROM daily_prices p LEFT JOIN trading_calendar c USING (date)
        WHERE c.date IS NULL OR c.session_type = 'closed'""",
    ),
    (
        "daily_prices",
        "price_outside_listing",
        "error",
        """SELECT p.instrument_id, p.date, 'the instrument was not listed on this date'
        FROM daily_prices p WHERE NOT EXISTS (
            SELECT 1 FROM instruments i WHERE i.instrument_id = p.instrument_id
            AND p.date >= i.valid_from AND (i.valid_to IS NULL OR p.date < i.valid_to))""",
    ),
    (
        "daily_prices",
        "missing_observation",
        "warning",
        """SELECT i.instrument_id, c.date, 'no price for a trading session; possibly a halt'
        FROM instruments i JOIN trading_calendar c
            ON c.date >= i.valid_from AND (i.valid_to IS NULL OR c.date < i.valid_to)
        LEFT JOIN daily_prices p ON p.instrument_id = i.instrument_id AND p.date = c.date
        WHERE c.session_type <> 'closed' AND p.date IS NULL""",
    ),
    (
        "trading_calendar",
        "calendar_gap",
        "error",
        """SELECT NULL, date, format('{} calendar days missing after this date', next_date - date - 1)
        FROM (SELECT date, lead(date) OVER (ORDER BY date) AS next_date FROM trading_calendar)
        WHERE next_date - date > 1""",
    ),
    (
        "trading_calendar",
        "invalid_session_times",
        "error",
        # Casting a zoned timestamp to a date uses the connection's time zone, which is the market's.
        """SELECT NULL, date, 'session times are missing, unexpected, reversed or on another date'
        FROM trading_calendar
        WHERE CASE WHEN session_type = 'closed' THEN open_at IS NOT NULL OR close_at IS NOT NULL
              ELSE NOT coalesce(open_at < close_at AND open_at::DATE = date AND close_at::DATE = date, false) END""",
    ),
    (
        "corporate_actions",
        "incomplete_action",
        "error",
        """SELECT instrument_id, ex_date, action_type || ': required terms are missing or not positive'
        FROM corporate_actions
        WHERE NOT coalesce(CASE
            WHEN action_type = 'cash_dividend' THEN cash_per_share > 0
            WHEN action_type IN ('split', 'bonus_issue') THEN share_ratio > 0 AND share_ratio <> 1
            WHEN action_type = 'rights_issue' THEN share_ratio > 1 AND subscription_price > 0
            ELSE true END, false)""",
    ),
    (
        "corporate_actions",
        "announced_after_effect",
        "error",
        """SELECT instrument_id, ex_date, 'announced after the ex-date; using it would look ahead'
        FROM corporate_actions WHERE announced_at::DATE > ex_date""",
    ),
    (
        "index_membership",
        "announced_after_effect",
        "error",
        """SELECT index_code || ':' || instrument_id, valid_from, 'announced after it took effect; using it would look ahead'
        FROM index_membership WHERE announced_at::DATE > valid_from""",
    ),
    (
        "provenance",
        "mixed_synthetic_and_real",
        "error",
        """SELECT NULL, NULL, 'synthetic and real sources must not be combined'
        FROM provenance HAVING count(DISTINCT is_synthetic) > 1""",
    ),
    (
        "daily_prices",
        "price_without_volume",
        "warning",
        "SELECT instrument_id, date, 'the price changed during a session with no volume' FROM daily_prices "
        "WHERE volume = 0 AND high > low AND instrument_id NOT IN "
        "(SELECT instrument_id FROM instruments WHERE kind = 'index')",
    ),
    (
        "corporate_actions",
        "no_corporate_actions",
        "warning",
        """SELECT NULL, NULL, 'no corporate actions at all; splits and dividends would look like losses'
        FROM corporate_actions HAVING count(*) = 0""",
    ),
    (
        "index_membership",
        "no_index_membership",
        "warning",
        """SELECT NULL, NULL, 'no index membership; an unbiased index universe is not possible'
        FROM index_membership HAVING count(*) = 0""",
    ),
]

# For markets with daily price limits.
_LIMIT_CHECKS = [
    (
        "daily_prices",
        "unexplained_price_jump",
        "warning",
        # Without a segment or limit row there is nothing to compare with; see limit_unknown.
        f"""WITH moves AS (
            SELECT instrument_id, date, close, lag(close) OVER w AS previous, lag(date) OVER w AS previous_date
            FROM daily_prices WINDOW w AS (PARTITION BY instrument_id ORDER BY date))
        SELECT m.instrument_id, m.date, format('close moved {{:.1f}}%, limit is {{:.0f}}%, no corporate action',
                                               100 * (m.close / m.previous - 1), 100 * l.limit_ratio)
        FROM moves m
        JOIN market_segments s ON s.instrument_id = m.instrument_id
            AND m.date >= s.valid_from AND (s.valid_to IS NULL OR m.date < s.valid_to)
        JOIN price_limits l ON l.segment = s.segment
            AND m.date >= l.valid_from AND (l.valid_to IS NULL OR m.date < l.valid_to)
        WHERE m.previous > 0 AND abs(m.close / m.previous - 1) > l.limit_ratio + {_LIMIT_TOLERANCE}
          AND NOT EXISTS (SELECT 1 FROM corporate_actions a WHERE a.instrument_id = m.instrument_id
                          AND a.ex_date > m.previous_date AND a.ex_date <= m.date)""",
    ),
    (
        "price_limits",
        "limit_unknown",
        "warning",
        """SELECT p.instrument_id, min(p.date), format('no segment or price limit for {} prices', count(*))
        FROM daily_prices p WHERE p.instrument_id NOT IN (SELECT instrument_id FROM instruments WHERE kind = 'index')
        AND NOT EXISTS (
            SELECT 1 FROM market_segments s JOIN price_limits l USING (segment)
            WHERE s.instrument_id = p.instrument_id
            AND p.date >= s.valid_from AND (s.valid_to IS NULL OR p.date < s.valid_to)
            AND p.date >= l.valid_from AND (l.valid_to IS NULL OR p.date < l.valid_to))
        GROUP BY p.instrument_id""",
    ),
]


class DataQualityError(ValueError):
    """The data has at least one error-level finding."""


def _large_move_check(threshold: float) -> Tuple[str, str, str, str]:
    """For markets without price limits, where only the size of a move can hint at a missing split."""
    return (
        "daily_prices",
        "large_price_move",
        "warning",
        f"""SELECT m.instrument_id, m.date, format('close moved {{:.1f}}%, no corporate action', 100 * (close / previous - 1))
        FROM (SELECT instrument_id, date, close, lag(close) OVER w AS previous, lag(date) OVER w AS previous_date
              FROM daily_prices WINDOW w AS (PARTITION BY instrument_id ORDER BY date)) m
        WHERE previous > 0 AND abs(close / previous - 1) > {threshold:f}
          AND NOT EXISTS (SELECT 1 FROM corporate_actions a WHERE a.instrument_id = m.instrument_id
                          AND a.ex_date > m.previous_date AND a.ex_date <= m.date)""",
    )


def connect(data: MarketData) -> duckdb.DuckDBPyConnection:
    """Open an in-memory database on ``data`` that cannot reach files, the network or extensions."""
    connection = duckdb.connect(
        config={
            "autoinstall_known_extensions": "false",
            "autoload_known_extensions": "false",
            "enable_external_access": "false",
        }
    )
    connection.execute(f"SET TimeZone = '{data.market.timezone}'")
    for name, table in data.tables().items():
        connection.register(name, table)
    connection.execute("SET lock_configuration = true")
    return connection


def check_quality(data: MarketData, *, index_sizes: Optional[Mapping[str, int]] = None) -> pa.Table:
    """Run every check and return the findings, one row each, as ``QUALITY_REPORT_SCHEMA``.

    ``index_sizes`` gives the number of members an index must have, such as
    ``{"XU100": 100}``. It reveals errors in a reconstructed membership history.
    """
    checks: List[Tuple[str, str, str, str]] = list(_CHECKS)
    checks += _LIMIT_CHECKS if data.market.has_price_limits else [_large_move_check(data.market.review_move)]
    for name, key in KEYS.items():
        columns = " || ' ' || ".join(f"{column}::VARCHAR" for column in key)
        checks.append(
            (
                name,
                "duplicate_key",
                "error",
                f"SELECT {columns}, NULL, format('{{}} rows share this key', count(*)) "
                f"FROM {name} GROUP BY {', '.join(key)} HAVING count(*) > 1",
            )
        )
        if name != "provenance":
            checks.append(
                (
                    name,
                    "unknown_provenance",
                    "error",
                    f"SELECT DISTINCT provenance_id, NULL::DATE, 'no such provenance record' FROM {name} "
                    "WHERE provenance_id NOT IN (SELECT provenance_id FROM provenance)",
                )
            )
    for name, subject in _INTERVAL_TABLES.items():
        checks.append(
            (
                name,
                "invalid_interval",
                "error",
                f"""SELECT subject, valid_from, 'the interval is empty or overlaps the next one' FROM (
                    SELECT {subject} AS subject, valid_from, valid_to,
                           lead(valid_from) OVER (PARTITION BY {subject} ORDER BY valid_from) AS next_from FROM {name})
                WHERE valid_to <= valid_from OR next_from < valid_to OR (valid_to IS NULL AND next_from IS NOT NULL)""",
            )
        )
    with connect(data) as database:
        findings = [
            (dataset, check, severity, *row)
            for dataset, check, severity, query in checks
            for row in database.execute(query).fetchall()
        ]
        for index_code, size in (index_sizes or {}).items():
            rows = database.execute(
                """SELECT ?, c.date, format('{} members, expected {}', count(m.instrument_id), ?::INTEGER)
                FROM trading_calendar c LEFT JOIN index_membership m ON m.index_code = ?
                    AND c.date >= m.valid_from AND (m.valid_to IS NULL OR c.date < m.valid_to)
                WHERE c.session_type <> 'closed' GROUP BY c.date HAVING count(m.instrument_id) <> ?""",
                [index_code, size, index_code, size],
            ).fetchall()
            findings += [("index_membership", "unexpected_member_count", "error", *row) for row in rows]
    findings.sort(key=lambda row: (row[2], row[0], row[1], str(row[3]), str(row[4])))
    columns = list(zip(*findings)) or [()] * len(QUALITY_REPORT_SCHEMA)
    return pa.table([list(column) for column in columns], schema=QUALITY_REPORT_SCHEMA)


def require_no_errors(report: pa.Table) -> None:
    """Raise ``DataQualityError`` if the report has an error-level finding."""
    errors = [row for row in report.to_pylist() if row["severity"] == "error"]
    if errors:
        examples = "; ".join(f"{e['dataset']}.{e['check']} {e['subject']} {e['date']}" for e in errors[:5])
        raise DataQualityError(f"{len(errors)} data quality errors, for example: {examples}")

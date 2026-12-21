"""Validate a landed SWPC file and upsert it into Postgres.

An upsert is an insert that updates the existing row when the natural
key is already there, instead of failing or adding a second copy. The
key is ``(time_tag, source)``: one minute, one spacecraft. PostgreSQL
writes that as ``INSERT … ON CONFLICT DO UPDATE``. Running the same raw
file again replaces those rows in place.

https://www.postgresql.org/docs/current/sql-insert.html

Values go through ``%s`` placeholders. The spacecraft id is data, not
part of the SQL text.

One ``ingest_log`` row is written per file this run actually attempted.
Wind and mag are separate feeds, and ``ingest_log.source`` is the feed
name (``rtsw_wind_1m``), so one scheduled tick writes two log rows when
both files are fetched. A 429 that skips mag does not invent a mag row.
The GOES X-ray job is its own tick and logs ``xrays-6-hour``. The
conflict key for that table is ``(time_tag, satellite, energy)``.
The Kp and alerts job is its own tick. It logs
``planetary_k_index_1m``, ``noaa-planetary-k-index``, and ``alerts``.
Kp conflicts on ``time_tag``. Alerts conflict on
``(issue_datetime, product_id)``.
The CelesTrak job is its own tick, every two hours. It logs one
``gp-<norad_cat_id>`` source per catalog number and conflicts on
``(epoch, norad_cat_id)``.
The SATCAT job is its own daily tick. It logs one
``satcat-<norad_cat_id>`` source per catalog number and conflicts on
``norad_cat_id`` in ``satellite_status``.
``error`` is set when the file was not loaded. Rows that fail validation
increment ``rows_rejected`` and leave ``error`` empty: the file was
readable, and the count is the signal.

The upsert and its log row commit together. A failure rolls that work
back, then a second short transaction records the error.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Protocol, Self

from pydantic import ValidationError

from ti_ingest.celestrak_gp import CATALOG_NUMBERS
from ti_ingest.decay import is_confirmed_decay, status_write
from ti_ingest.gfz_kp import PRODUCT_NAME as GFZ_PRODUCT
from ti_ingest.gfz_kp import parse_gfz_text
from ti_ingest.models import (
    AlertRow,
    GfzKpRow,
    GpRow,
    Kp1mRow,
    Kp3hRow,
    MagRow,
    SatcatRow,
    SolarRvRow,
    StoredRow,
    WindRow,
    XrayRow,
)
from ti_ingest.satcat import product_name as satcat_name
from ti_ingest.solar_rv import KEEP_DAYS, SOLAR_PRODUCTS, parse_solar_csv
from ti_ingest.spacetrack_gp import product_name as gp_hist_name
from ti_ingest.swpc import FetchResult

logger = logging.getLogger(__name__)

# Placeholders stay in this order. Tests and the INSERT both use these strings.
WIND_UPSERT = """
INSERT INTO solar_wind (
    time_tag, source, active,
    proton_speed, proton_density, proton_temperature
) VALUES (%s, %s, %s, %s, %s, %s)
ON CONFLICT (time_tag, source) DO UPDATE SET
    active = EXCLUDED.active,
    proton_speed = EXCLUDED.proton_speed,
    proton_density = EXCLUDED.proton_density,
    proton_temperature = EXCLUDED.proton_temperature
""".strip()

MAG_UPSERT = """
INSERT INTO rtsw_mag_1m (
    time_tag, source, active,
    bt, bx_gse, by_gse, bz_gse, bx_gsm, by_gsm, bz_gsm
) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
ON CONFLICT (time_tag, source) DO UPDATE SET
    active = EXCLUDED.active,
    bt = EXCLUDED.bt,
    bx_gse = EXCLUDED.bx_gse,
    by_gse = EXCLUDED.by_gse,
    bz_gse = EXCLUDED.bz_gse,
    bx_gsm = EXCLUDED.bx_gsm,
    by_gsm = EXCLUDED.by_gsm,
    bz_gsm = EXCLUDED.bz_gsm
""".strip()

INGEST_LOG_SQL = """
INSERT INTO ingest_log (
    source, started_at, finished_at, http_status,
    rows_received, rows_upserted, rows_rejected, error
) VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
""".strip()

XRAY_UPSERT = """
INSERT INTO goes_xray_flux (
    time_tag, satellite, energy,
    flux, observed_flux, electron_correction, electron_contamination
) VALUES (%s, %s, %s, %s, %s, %s, %s)
ON CONFLICT (time_tag, satellite, energy) DO UPDATE SET
    flux = EXCLUDED.flux,
    observed_flux = EXCLUDED.observed_flux,
    electron_correction = EXCLUDED.electron_correction,
    electron_contamination = EXCLUDED.electron_contamination
""".strip()

KP_1M_UPSERT = """
INSERT INTO planetary_kp_1m (
    time_tag, kp_index, estimated_kp, kp
) VALUES (%s, %s, %s, %s)
ON CONFLICT (time_tag) DO UPDATE SET
    kp_index = EXCLUDED.kp_index,
    estimated_kp = EXCLUDED.estimated_kp,
    kp = EXCLUDED.kp
""".strip()

KP_3H_UPSERT = """
INSERT INTO planetary_kp_3h (
    time_tag, kp, a_running, station_count
) VALUES (%s, %s, %s, %s)
ON CONFLICT (time_tag) DO UPDATE SET
    kp = EXCLUDED.kp,
    a_running = EXCLUDED.a_running,
    station_count = EXCLUDED.station_count
""".strip()

ALERT_UPSERT = """
INSERT INTO swpc_alert (
    issue_datetime, product_id, message
) VALUES (%s, %s, %s)
ON CONFLICT (issue_datetime, product_id) DO UPDATE SET
    message = EXCLUDED.message
""".strip()


def _gp_upsert(provider: str) -> str:
    """One INSERT. ``provider`` is a fixed literal, not a request value.

    A CelesTrak row stays ``celestrak`` if Space-Track later writes the
    same epoch. A later CelesTrak write may replace ``spacetrack``.
    """
    if provider not in {"celestrak", "spacetrack"}:
        raise ValueError(f"unknown GP provider {provider}")
    return f"""
INSERT INTO satellite_gp (
    epoch, norad_cat_id, object_name, object_id,
    mean_motion, eccentricity, inclination, ra_of_asc_node,
    arg_of_pericenter, mean_anomaly, bstar, mean_motion_dot,
    perigee_altitude_km, apogee_altitude_km, provider
) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, '{provider}')
ON CONFLICT (epoch, norad_cat_id) DO UPDATE SET
    object_name = EXCLUDED.object_name,
    object_id = EXCLUDED.object_id,
    mean_motion = EXCLUDED.mean_motion,
    eccentricity = EXCLUDED.eccentricity,
    inclination = EXCLUDED.inclination,
    ra_of_asc_node = EXCLUDED.ra_of_asc_node,
    arg_of_pericenter = EXCLUDED.arg_of_pericenter,
    mean_anomaly = EXCLUDED.mean_anomaly,
    bstar = EXCLUDED.bstar,
    mean_motion_dot = EXCLUDED.mean_motion_dot,
    perigee_altitude_km = EXCLUDED.perigee_altitude_km,
    apogee_altitude_km = EXCLUDED.apogee_altitude_km,
    provider = CASE
        WHEN satellite_gp.provider = 'celestrak' THEN 'celestrak'
        ELSE EXCLUDED.provider
    END
""".strip()


GP_UPSERT = _gp_upsert("celestrak")
GP_HISTORY_UPSERT = _gp_upsert("spacetrack")

GFZ_UPSERT = """
INSERT INTO gfz_kp_3h (
    time_tag, kp, ap, definitive
) VALUES (%s, %s, %s, %s)
ON CONFLICT (time_tag) DO UPDATE SET
    kp = EXCLUDED.kp,
    ap = EXCLUDED.ap,
    definitive = EXCLUDED.definitive
""".strip()

SOLAR_RV_UPSERT = """
INSERT INTO solar_rv (
    time_tag, instrument, rv_m_s, rv_error_m_s,
    snr, exptime_s, archive_jd, archive_time_scale
) VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
ON CONFLICT (time_tag, instrument) DO UPDATE SET
    rv_m_s = EXCLUDED.rv_m_s,
    rv_error_m_s = EXCLUDED.rv_error_m_s,
    snr = EXCLUDED.snr,
    exptime_s = EXCLUDED.exptime_s,
    archive_jd = EXCLUDED.archive_jd,
    archive_time_scale = EXCLUDED.archive_time_scale
""".strip()

# After a successful solar load, drop exposures older than the keep window.
# A failed TAP call does not run this, so a bad day cannot wipe the table.
SOLAR_RV_DELETE = """
DELETE FROM solar_rv
WHERE time_tag < %s
""".strip()

SATCAT_UPSERT = """
INSERT INTO satellite_status (
    norad_cat_id, object_name, object_id, ops_status_code,
    launch_date, decay_date, orbit_type, lifetime_days,
    decay_scenario, decay_scenario_note, drag_status, drag_note,
    source, confirmed_at, updated_at
) VALUES (
    %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s
)
ON CONFLICT (norad_cat_id) DO UPDATE SET
    object_name = EXCLUDED.object_name,
    object_id = EXCLUDED.object_id,
    ops_status_code = EXCLUDED.ops_status_code,
    launch_date = EXCLUDED.launch_date,
    decay_date = EXCLUDED.decay_date,
    orbit_type = EXCLUDED.orbit_type,
    lifetime_days = EXCLUDED.lifetime_days,
    decay_scenario = EXCLUDED.decay_scenario,
    decay_scenario_note = EXCLUDED.decay_scenario_note,
    drag_status = EXCLUDED.drag_status,
    drag_note = EXCLUDED.drag_note,
    source = EXCLUDED.source,
    confirmed_at = COALESCE(
        satellite_status.confirmed_at, EXCLUDED.confirmed_at
    ),
    updated_at = EXCLUDED.updated_at
""".strip()

_UPSERTS: dict[str, tuple[type[StoredRow], str]] = {
    "rtsw_wind_1m": (WindRow, WIND_UPSERT),
    "rtsw_mag_1m": (MagRow, MAG_UPSERT),
    "xrays-6-hour": (XrayRow, XRAY_UPSERT),
    "planetary_k_index_1m": (Kp1mRow, KP_1M_UPSERT),
    "noaa-planetary-k-index": (Kp3hRow, KP_3H_UPSERT),
    "alerts": (AlertRow, ALERT_UPSERT),
    GFZ_PRODUCT: (GfzKpRow, GFZ_UPSERT),
}
_UPSERTS.update({name: (SolarRvRow, SOLAR_RV_UPSERT) for name in SOLAR_PRODUCTS})
# gp- is CelesTrak. gp-hist- is Space-Track and must not clear a celestrak tag.
_UPSERTS.update({f"gp-{catnr}": (GpRow, GP_UPSERT) for catnr in CATALOG_NUMBERS})
_UPSERTS.update(
    {gp_hist_name(catnr): (GpRow, GP_HISTORY_UPSERT) for catnr in CATALOG_NUMBERS}
)
_SATCAT_PRODUCTS = frozenset(satcat_name(catnr) for catnr in CATALOG_NUMBERS)

_ERROR_LIMIT = 500


class DBCursor(Protocol):
    """The cursor methods this loader uses. psycopg's cursor provides them."""

    def execute(self, query: str, params: Sequence[object] = ()) -> object: ...

    def executemany(
        self, query: str, params_seq: Sequence[Sequence[object]]
    ) -> object: ...

    def fetchall(self) -> Sequence[object]: ...

    def __enter__(self) -> Self: ...

    def __exit__(self, *args: object) -> None: ...


class DBConnection(Protocol):
    """Commit publishes the transaction. Rollback throws it away."""

    def cursor(self) -> DBCursor: ...

    def commit(self) -> None: ...

    def rollback(self) -> None: ...

    def close(self) -> None: ...


@dataclass(frozen=True)
class ParsedFile:
    """``parse_error`` is set only when the file itself could not be read."""

    received: int
    rows: tuple[StoredRow, ...]
    rejected: int
    parse_error: str | None


def parse_body(product: str, model: type[StoredRow], body: bytes) -> ParsedFile:
    """Split one raw file into valid rows and a reject count.

    Does not touch the database. The bytes are the landed file, unchanged.
    """
    if product == GFZ_PRODUCT:
        rows, rejected, error = parse_gfz_text(body)
        return ParsedFile(len(rows) + rejected, tuple(rows), rejected, error)
    if product in SOLAR_PRODUCTS:
        rows, rejected, error = parse_solar_csv(body, product)
        return ParsedFile(len(rows) + rejected, tuple(rows), rejected, error)

    try:
        payload = json.loads(body)
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        return ParsedFile(0, (), 0, _clip(f"{type(exc).__name__}: {exc}"))
    if not isinstance(payload, list):
        return ParsedFile(0, (), 0, "SWPC body is not a JSON array")

    rows: list[StoredRow] = []
    reasons: set[str] = set()
    for item in payload:
        try:
            rows.append(model.model_validate(item))
        except ValidationError as exc:
            err = exc.errors()[0]
            loc = ".".join(str(part) for part in err["loc"]) or "<row>"
            reasons.add(f"{loc}: {err['type']}")
    rejected = len(payload) - len(rows)
    if reasons:
        logger.warning(
            "Rejected %s %s row(s): %s",
            rejected,
            product,
            "; ".join(sorted(reasons)),
        )
    return ParsedFile(len(payload), tuple(rows), rejected, None)


def store_fetch(
    conn: DBConnection, fetch: FetchResult, *, started_at: datetime
) -> None:
    """Upsert one attempted file and write its ``ingest_log`` row.

    ``rows_upserted`` counts validated rows sent to the database, including
    a conflict that updated an existing minute. It is not "new keys only".
    """
    if fetch.product in _SATCAT_PRODUCTS:
        store_satcat(conn, fetch, started_at=started_at)
        return
    if fetch.path is None:
        _record(
            conn,
            product=fetch.product,
            started_at=started_at,
            http_status=fetch.status_code,
            received=0,
            upserted=0,
            rejected=0,
            error=fetch.error,
        )
        return

    spec = _UPSERTS.get(fetch.product)
    if spec is None:
        _record(
            conn,
            product=fetch.product,
            started_at=started_at,
            http_status=fetch.status_code,
            received=0,
            upserted=0,
            rejected=0,
            error=f"unknown product {fetch.product}",
        )
        return

    model, sql = spec
    try:
        body = fetch.path.read_bytes()
    except OSError as exc:
        _record(
            conn,
            product=fetch.product,
            started_at=started_at,
            http_status=fetch.status_code,
            received=0,
            upserted=0,
            rejected=0,
            error=_clip(f"OSError: {exc}"),
        )
        return

    parsed = parse_body(fetch.product, model, body)
    if parsed.parse_error is not None:
        _record(
            conn,
            product=fetch.product,
            started_at=started_at,
            http_status=fetch.status_code,
            received=parsed.received,
            upserted=0,
            rejected=parsed.rejected,
            error=parsed.parse_error,
        )
        return

    params = _log_params(
        product=fetch.product,
        started_at=started_at,
        http_status=fetch.status_code,
        received=parsed.received,
        upserted=len(parsed.rows),
        rejected=parsed.rejected,
        error=None,
    )
    try:
        with conn.cursor() as cur:
            if parsed.rows:
                cur.executemany(sql, [row.as_params() for row in parsed.rows])
            if fetch.product in SOLAR_PRODUCTS:
                cur.execute(
                    SOLAR_RV_DELETE,
                    (started_at - timedelta(days=KEEP_DAYS),),
                )
            cur.execute(INGEST_LOG_SQL, params)
        conn.commit()
    except Exception as exc:
        conn.rollback()
        logger.exception("Upsert failed for %s", fetch.product)
        _record(
            conn,
            product=fetch.product,
            started_at=started_at,
            http_status=fetch.status_code,
            received=parsed.received,
            upserted=0,
            rejected=parsed.rejected,
            error=_clip(f"{type(exc).__name__}: {exc}"),
        )
        return
    _log_line(params)


def store_satcat(
    conn: DBConnection, fetch: FetchResult, *, started_at: datetime
) -> None:
    """Upsert one SATCAT file into ``satellite_status`` and log the attempt.

    A confirmed decay is logged at INFO after the upsert. The first
    ``confirmed_at`` is kept on later days.
    """
    if fetch.path is None:
        _record(
            conn,
            product=fetch.product,
            started_at=started_at,
            http_status=fetch.status_code,
            received=0,
            upserted=0,
            rejected=0,
            error=fetch.error,
        )
        return

    try:
        body = fetch.path.read_bytes()
    except OSError as exc:
        _record(
            conn,
            product=fetch.product,
            started_at=started_at,
            http_status=fetch.status_code,
            received=0,
            upserted=0,
            rejected=0,
            error=_clip(f"OSError: {exc}"),
        )
        return

    parsed = parse_body(fetch.product, SatcatRow, body)
    if parsed.parse_error is not None:
        _record(
            conn,
            product=fetch.product,
            started_at=started_at,
            http_status=fetch.status_code,
            received=parsed.received,
            upserted=0,
            rejected=parsed.rejected,
            error=parsed.parse_error,
        )
        return

    writes = [
        status_write(row, now=started_at)
        for row in parsed.rows
        if isinstance(row, SatcatRow)
    ]
    params = _log_params(
        product=fetch.product,
        started_at=started_at,
        http_status=fetch.status_code,
        received=parsed.received,
        upserted=len(writes),
        rejected=parsed.rejected,
        error=None,
    )
    try:
        with conn.cursor() as cur:
            if writes:
                cur.executemany(SATCAT_UPSERT, [item.as_params() for item in writes])
            cur.execute(INGEST_LOG_SQL, params)
        conn.commit()
    except Exception as exc:
        conn.rollback()
        logger.exception("SATCAT upsert failed for %s", fetch.product)
        _record(
            conn,
            product=fetch.product,
            started_at=started_at,
            http_status=fetch.status_code,
            received=parsed.received,
            upserted=0,
            rejected=parsed.rejected,
            error=_clip(f"{type(exc).__name__}: {exc}"),
        )
        return
    _log_line(params)
    for row in parsed.rows:
        if isinstance(row, SatcatRow) and is_confirmed_decay(row):
            logger.info(
                "SATCAT confirmed decay of %s (%s) on %s; "
                "GP polls will skip this catalog number",
                row.object_name,
                row.norad_cat_id,
                row.decay_date,
            )


def _record(
    conn: DBConnection,
    *,
    product: str,
    started_at: datetime,
    http_status: int | None,
    received: int,
    upserted: int,
    rejected: int,
    error: str | None,
) -> None:
    """Commit one log row of its own. Used when there is nothing to upsert."""
    params = _log_params(
        product=product,
        started_at=started_at,
        http_status=http_status,
        received=received,
        upserted=upserted,
        rejected=rejected,
        error=error,
    )
    try:
        with conn.cursor() as cur:
            cur.execute(INGEST_LOG_SQL, params)
        conn.commit()
    except Exception:
        logger.exception("Could not write ingest_log for %s", product)
        conn.rollback()
        return
    _log_line(params)


def _log_params(
    *,
    product: str,
    started_at: datetime,
    http_status: int | None,
    received: int,
    upserted: int,
    rejected: int,
    error: str | None,
) -> tuple[object, ...]:
    return (
        product,
        started_at,
        datetime.now(UTC),
        http_status,
        received,
        upserted,
        rejected,
        error,
    )


def _log_line(params: tuple[object, ...]) -> None:
    product, _, _, http_status, received, upserted, rejected, error = params
    logger.info(
        "%s http=%s received=%s upserted=%s rejected=%s error=%s",
        product,
        http_status,
        received,
        upserted,
        rejected,
        error,
    )


def _clip(message: str) -> str:
    if len(message) <= _ERROR_LIMIT:
        return message
    return message[:_ERROR_LIMIT]

"""Read-only HTTP API (issue #36, ADR 0006; versioning issue #89, ADR 0028).

A route is one URL plus one method. These routes are all GET. The public
contract lives under ``/api/v1``. The same handlers are also mounted at
unversioned ``/api/…`` as hidden aliases during the cutover. FastAPI
builds the OpenAPI page at ``/docs`` from the type hints on the
functions. Pydantic checks each response against the model before the
bytes go out, the same way the pollers check rows on the way in.

https://fastapi.tiangolo.com/tutorial/
https://fastapi.tiangolo.com/tutorial/bigger-applications/

The database login is the read-only role. Every statement is a SELECT
in ``ti_api.queries``. A request that asks for more than seven days, or
for a ``limit`` outside the declared bounds, is rejected before a query
runs. ``GET /api/v1/kp-3h`` is the exception: the year ring needs one
call covering 365 days of 3-hour rows, so that route allows 400 days
and 3300 rows. Minute-level routes stay at seven days.
``GET /api/v1/kp-interpretation`` does not take a window. It aggregates
the stored Kp itself. ``GET /api/v1/solar-rv`` defaults to 7 days and
allows 14, which is as far back as the table is kept.
``GET /api/v1/solar-summary`` returns one hourly paragraph about solar
activity (issue #132).
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta
from typing import Annotated, Literal

import psycopg
from fastapi import APIRouter, Depends, FastAPI, HTTPException, Query
from pydantic import BaseModel

from ti_api.db import ConfigError, DatabaseSettings, connect
from ti_api.kp_interpretation import build_spans
from ti_api.queries import (
    ALERTS_SQL,
    DECAY_SQL,
    GFZ_DAY_SUMMARY_SQL,
    GFZ_KP_SQL,
    GOES_SQL,
    HEALTH_SQL,
    INGEST_LOG_SQL,
    KP_1M_SQL,
    KP_3H_SQL,
    KP_DAY_SUMMARY_SQL,
    MAG_SQL,
    PARSE_FAILURES_24H_SQL,
    PERIGEE_SQL,
    SOLAR_RV_SQL,
    SOLAR_WIND_SQL,
    SOURCES_SQL,
    STATUS_SQL,
)
from ti_api.solar_summary import (
    GOES_LONG,
    build_summary,
    facts_from_rows,
)

# One minute of solar wind, times a week, is about ten thousand rows.
# The cap is lower than that so one call stays small.
MAX_SOLAR_LIMIT = 2000
DEFAULT_SOLAR_LIMIT = 500
MAX_LOG_LIMIT = 200
DEFAULT_LOG_LIMIT = 50
MAX_SOURCE_LIMIT = 100
DEFAULT_RANGE = timedelta(hours=6)
MAX_RANGE = timedelta(days=7)
# NEID solar exposures over 14 days are a few thousand rows. 5000 covers
# both instruments for the default week. 20000 is the poller's TAP cap.
DEFAULT_SOLAR_RV_LIMIT = 5000
MAX_SOLAR_RV_LIMIT = 20000
DEFAULT_SOLAR_RV_RANGE = timedelta(days=7)
MAX_SOLAR_RV_RANGE = timedelta(days=14)
# One year of 3-hour Kp is 365 * 8 = 2920 rows. 400 days and 3300 rows
# cover that ring, including a lap that starts on 1 January, without
# opening the same window on the 1-minute tables.
MAX_KP3H_RANGE = timedelta(days=400)
MAX_KP3H_LIMIT = 3300
# Eleven years of 3-hour Kp is 11 * 365 * 8 = 32120 rows. 4200 days and
# 40000 rows cover that ring. The SWPC minute routes stay at seven days.
MAX_GFZ_RANGE = timedelta(days=4200)
MAX_GFZ_LIMIT = 40000
MAX_STATUS_LIMIT = 100
DEFAULT_STATUS_LIMIT = 20
# A decay rate needs the epoch just before the window. Fourteen days is
# enough for the two-hour CelesTrak cadence and a daily Space-Track file.
DECAY_LOOKBACK = timedelta(days=14)
MAX_DECAY_RANGE = timedelta(days=400)
MAX_DECAY_LIMIT = 5000

app = FastAPI(
    title="Tachocline Industries",
    summary="Read-only access to stored space-weather and orbit rows.",
    version="1.0.0",
    docs_url="/docs",
    redoc_url=None,
)

# Path operations are defined once on this router, then mounted under
# /api/v1 (public, in OpenAPI) and /api (hidden aliases). ADR 0028.
router = APIRouter()


class HealthBody(BaseModel):
    """``database`` is ``ok`` only after ``SELECT 1`` succeeds.

    ``parse_failures_24h`` counts JSON landings that did not parse in
    the last 24 hours. A later successful poll does not clear it.
    """

    status: Literal["ok", "degraded"]
    database: Literal["ok", "unavailable"]
    parse_failures_24h: int = 0


class SolarWindRow(BaseModel):
    """One minute from ``solar_wind``. Nulls are gaps in the feed."""

    time_tag: datetime
    source: str
    active: bool | None
    proton_speed: float | None
    proton_density: float | None
    proton_temperature: float | None


class SolarWindPage(BaseModel):
    """The window is half-open: ``time_from`` inclusive, ``time_to`` exclusive."""

    processing_level: Literal["real-time"] = "real-time"
    time_from: datetime
    time_to: datetime
    limit: int
    rows: list[SolarWindRow]


class SourceRow(BaseModel):
    """One spacecraft id stored in ``solar_wind.source``, not an ingest feed name."""

    source: str
    rows: int
    latest: datetime | None


class MagRow(BaseModel):
    """One minute of interplanetary magnetic field, nanotesla."""

    time_tag: datetime
    source: str
    active: bool
    bt: float | None
    bx_gse: float | None
    by_gse: float | None
    bz_gse: float | None
    bx_gsm: float | None
    by_gsm: float | None
    bz_gsm: float | None


class MagPage(BaseModel):
    """Same half-open window as solar wind. Values are real-time, in nT."""

    processing_level: Literal["real-time"] = "real-time"
    time_from: datetime
    time_to: datetime
    limit: int
    rows: list[MagRow]


class GoesRow(BaseModel):
    """One GOES X-ray sample. ``flux`` is watts per square metre."""

    time_tag: datetime
    satellite: int
    energy: str
    flux: float | None
    observed_flux: float | None
    electron_correction: float | None
    electron_contamination: bool | None


class GoesPage(BaseModel):
    """Real-time X-ray flux, not a flare alert."""

    processing_level: Literal["real-time"] = "real-time"
    time_from: datetime
    time_to: datetime
    limit: int
    rows: list[GoesRow]


class Kp1mRow(BaseModel):
    """One minute of estimated planetary Kp. ``kp`` is the short string."""

    time_tag: datetime
    kp_index: int | None
    estimated_kp: float | None
    kp: str | None


class Kp3hRow(BaseModel):
    """One estimated 3-hour Kp block. Not the definitive GFZ index."""

    time_tag: datetime
    kp: float | None
    a_running: int | None
    station_count: int | None


class Kp1mPage(BaseModel):
    processing_level: Literal["real-time"] = "real-time"
    time_from: datetime
    time_to: datetime
    limit: int
    rows: list[Kp1mRow]


class Kp3hPage(BaseModel):
    processing_level: Literal["real-time"] = "real-time"
    time_from: datetime
    time_to: datetime
    limit: int
    rows: list[Kp3hRow]


class GfzKpRow(BaseModel):
    """One GFZ 3-hour block. ``definitive`` is false for a nowcast."""

    time_tag: datetime
    kp: float
    ap: int | None
    definitive: bool


class GfzKpPage(BaseModel):
    """GFZ Kp, not the SWPC estimated product. Cite 10.5880/Kp.0001."""

    processing_level: Literal["gfz-kp"] = "gfz-kp"
    citation: Literal["10.5880/Kp.0001"] = "10.5880/Kp.0001"
    time_from: datetime
    time_to: datetime
    limit: int
    rows: list[GfzKpRow]


class DecayRow(BaseModel):
    """Perigee change in kilometers per day. Negative means the orbit is falling."""

    epoch: datetime
    norad_cat_id: int
    object_name: str
    object_id: str
    perigee_altitude_km: float
    km_per_day: float


class DecayPage(BaseModel):
    """Two-body perigee rate. The first epoch in a series has no rate."""

    processing_level: Literal["real-time"] = "real-time"
    altitude: Literal["two-body kilometers above the equatorial radius"] = (
        "two-body kilometers above the equatorial radius"
    )
    rate_unit: Literal["kilometers per day"] = "kilometers per day"
    time_from: datetime
    time_to: datetime
    limit: int
    rows: list[DecayRow]


class AlertRow(BaseModel):
    """One SWPC alert message. Real-time text, not a measurement."""

    issue_datetime: datetime
    product_id: str
    message: str | None


class AlertPage(BaseModel):
    processing_level: Literal["real-time"] = "real-time"
    time_from: datetime
    time_to: datetime
    limit: int
    rows: list[AlertRow]


class PerigeeRow(BaseModel):
    """Two-body altitudes in kilometers, not an SGP4 state."""

    epoch: datetime
    norad_cat_id: int
    object_name: str
    object_id: str
    perigee_altitude_km: float
    apogee_altitude_km: float


class InterpretationSpan(BaseModel):
    """One plot sentence. The numbers are the ones the sentence was built from."""

    span: Literal["day", "month", "year", "solar"]
    sentence: str
    category: Literal[
        "well_below", "below", "average", "above", "well_above", "insufficient"
    ]
    source: Literal["swpc-1m", "gfz-3h"]
    current_mean: float | None
    current_max: float | None
    current_max_time: datetime | None
    baseline_mean: float | None
    baseline_sd: float | None
    baseline_count: int
    percentile_below: int | None


class InterpretationPage(BaseModel):
    """Four comparison sentences. Computed when the route is called."""

    computed_at: datetime
    spans: list[InterpretationSpan]


class SolarRvRow(BaseModel):
    """One exposure. ``rv_m_s`` is null when the archive omitted the velocity."""

    time_tag: datetime
    instrument: Literal["neid", "expres"]
    rv_m_s: float | None
    rv_error_m_s: float | None
    snr: float | None
    exptime_s: float | None
    archive_jd: float | None
    archive_time_scale: Literal["BJD", "JD"]


class SolarRvPage(BaseModel):
    """Sun-as-a-star Level 2 radial velocity. Not a spectrum and not Kp."""

    processing_level: Literal["solar-l2-rv"] = "solar-l2-rv"
    unit: Literal["m/s"] = "m/s"
    time_from: datetime
    time_to: datetime
    limit: int
    rows: list[SolarRvRow]


class StatusRow(BaseModel):
    """One SATCAT status row. ``confirmed_at`` is set only after decay confirmation."""

    norad_cat_id: int
    object_name: str
    object_id: str
    ops_status_code: str | None
    launch_date: date | None
    decay_date: date | None
    orbit_type: str | None
    lifetime_days: int | None
    decay_scenario: str | None
    decay_scenario_note: str | None
    drag_status: str
    drag_note: str | None
    source: str
    confirmed_at: datetime | None
    updated_at: datetime


class StatusPage(BaseModel):
    """CelesTrak SATCAT status. This is not the km/day decay rate."""

    processing_level: Literal["satcat-status"] = "satcat-status"
    limit: int
    rows: list[StatusRow]


class PerigeePage(BaseModel):
    """Perigee is the series to plot. Apogee is the matching high point."""

    processing_level: Literal["real-time"] = "real-time"
    altitude: Literal["two-body kilometers above the equatorial radius"] = (
        "two-body kilometers above the equatorial radius"
    )
    time_from: datetime
    time_to: datetime
    limit: int
    rows: list[PerigeeRow]


class IngestLogRow(BaseModel):
    """One attempted file. ``error`` empty means the file was loaded."""

    source: str
    started_at: datetime
    finished_at: datetime | None
    http_status: int | None
    rows_received: int
    rows_upserted: int
    rows_rejected: int
    error: str | None


def utc_now() -> datetime:
    """Clock for the default solar-wind window. Tests replace this."""
    return datetime.now(UTC)


def get_connection() -> Iterator[psycopg.Connection]:
    """One connection per request. Closed when the response is finished."""
    try:
        conn = connect(DatabaseSettings.from_env())
    except (ConfigError, psycopg.Error) as exc:
        raise HTTPException(status_code=503, detail="database unavailable") from exc
    try:
        yield conn
    finally:
        conn.close()


def _query(
    conn: psycopg.Connection, sql: str, params: tuple[object, ...]
) -> list[dict[str, object]]:
    try:
        with conn.cursor() as cur:
            cur.execute(sql, params)
            rows = cur.fetchall()
    except psycopg.Error as exc:
        raise HTTPException(status_code=503, detail="database unavailable") from exc
    return list(rows)


def _aware(value: datetime, name: str) -> datetime:
    if value.tzinfo is None:
        raise HTTPException(
            status_code=422,
            detail=f"{name} must include a time zone, for example 2026-10-25T00:00:00Z",
        )
    return value.astimezone(UTC)


def _window(
    time_from: datetime | None,
    time_to: datetime | None,
    now: datetime,
    max_range: timedelta = MAX_RANGE,
    *,
    default_range: timedelta = DEFAULT_RANGE,
) -> tuple[datetime, datetime]:
    end = _aware(time_to, "to") if time_to is not None else now.astimezone(UTC)
    start = _aware(time_from, "from") if time_from is not None else end - default_range
    if start >= end:
        raise HTTPException(status_code=422, detail="from must be earlier than to")
    if end - start > max_range:
        days = max_range.days
        raise HTTPException(
            status_code=422, detail=f"time range must be {days} days or less"
        )
    return start, end


@router.get("/health", response_model=HealthBody)
def health(conn: Annotated[psycopg.Connection, Depends(get_connection)]) -> HealthBody:
    """Database reachability. HTTP 503 when either SELECT fails.

    ``parse_failures_24h`` is the JSON files that failed to parse in
    the last day, including ones a later poll replaced with good data.
    """
    _query(conn, HEALTH_SQL, ())
    counts = _query(conn, PARSE_FAILURES_24H_SQL, ())
    failures = int(counts[0]["parse_failures_24h"]) if counts else 0
    return HealthBody(status="ok", database="ok", parse_failures_24h=failures)


@router.get("/solar-wind", response_model=SolarWindPage)
def solar_wind(
    conn: Annotated[psycopg.Connection, Depends(get_connection)],
    now: Annotated[datetime, Depends(utc_now)],
    time_from: Annotated[datetime | None, Query(alias="from")] = None,
    time_to: Annotated[datetime | None, Query(alias="to")] = None,
    limit: Annotated[int, Query(ge=1, le=MAX_SOLAR_LIMIT)] = DEFAULT_SOLAR_LIMIT,
) -> SolarWindPage:
    """Real-time solar-wind minutes. Newest first, capped by ``limit``."""
    start, end = _window(time_from, time_to, now)
    rows = _query(conn, SOLAR_WIND_SQL, (start, end, limit))
    return SolarWindPage(
        time_from=start,
        time_to=end,
        limit=limit,
        rows=[SolarWindRow.model_validate(row) for row in rows],
    )


@router.get("/sources", response_model=list[SourceRow])
def sources(
    conn: Annotated[psycopg.Connection, Depends(get_connection)],
    limit: Annotated[int, Query(ge=1, le=MAX_SOURCE_LIMIT)] = MAX_SOURCE_LIMIT,
) -> list[SourceRow]:
    """Spacecraft ids in ``solar_wind``. Feed names are on ``/api/v1/ingest-log``."""
    rows = _query(conn, SOURCES_SQL, (limit,))
    return [SourceRow.model_validate(row) for row in rows]


@router.get("/ingest-log", response_model=list[IngestLogRow])
def ingest_log(
    conn: Annotated[psycopg.Connection, Depends(get_connection)],
    limit: Annotated[int, Query(ge=1, le=MAX_LOG_LIMIT)] = DEFAULT_LOG_LIMIT,
) -> list[IngestLogRow]:
    """Newest poller attempts. ``limit`` defaults to 50 and stops at 200."""
    rows = _query(conn, INGEST_LOG_SQL, (limit,))
    return [IngestLogRow.model_validate(row) for row in rows]


@router.get("/mag", response_model=MagPage)
def mag(
    conn: Annotated[psycopg.Connection, Depends(get_connection)],
    now: Annotated[datetime, Depends(utc_now)],
    time_from: Annotated[datetime | None, Query(alias="from")] = None,
    time_to: Annotated[datetime | None, Query(alias="to")] = None,
    limit: Annotated[int, Query(ge=1, le=MAX_SOLAR_LIMIT)] = DEFAULT_SOLAR_LIMIT,
) -> MagPage:
    """Real-time magnetic field, nanotesla. Newest first."""
    start, end = _window(time_from, time_to, now)
    rows = _query(conn, MAG_SQL, (start, end, limit))
    return MagPage(
        time_from=start,
        time_to=end,
        limit=limit,
        rows=[MagRow.model_validate(row) for row in rows],
    )


@router.get("/goes-xray", response_model=GoesPage)
def goes_xray(
    conn: Annotated[psycopg.Connection, Depends(get_connection)],
    now: Annotated[datetime, Depends(utc_now)],
    time_from: Annotated[datetime | None, Query(alias="from")] = None,
    time_to: Annotated[datetime | None, Query(alias="to")] = None,
    limit: Annotated[int, Query(ge=1, le=MAX_SOLAR_LIMIT)] = DEFAULT_SOLAR_LIMIT,
    energy: Annotated[str | None, Query(min_length=1, max_length=32)] = None,
) -> GoesPage:
    """Real-time GOES X-ray flux. ``energy`` keeps one channel, such as ``0.1-0.8nm``."""
    start, end = _window(time_from, time_to, now)
    rows = _query(conn, GOES_SQL, (start, end, energy, energy, limit))
    return GoesPage(
        time_from=start,
        time_to=end,
        limit=limit,
        rows=[GoesRow.model_validate(row) for row in rows],
    )


@router.get("/kp-1m", response_model=Kp1mPage)
def kp_1m(
    conn: Annotated[psycopg.Connection, Depends(get_connection)],
    now: Annotated[datetime, Depends(utc_now)],
    time_from: Annotated[datetime | None, Query(alias="from")] = None,
    time_to: Annotated[datetime | None, Query(alias="to")] = None,
    limit: Annotated[int, Query(ge=1, le=MAX_SOLAR_LIMIT)] = DEFAULT_SOLAR_LIMIT,
) -> Kp1mPage:
    """Real-time 1-minute estimated Kp. Not the definitive GFZ index."""
    start, end = _window(time_from, time_to, now)
    rows = _query(conn, KP_1M_SQL, (start, end, limit))
    return Kp1mPage(
        time_from=start,
        time_to=end,
        limit=limit,
        rows=[Kp1mRow.model_validate(row) for row in rows],
    )


@router.get("/kp-3h", response_model=Kp3hPage)
def kp_3h(
    conn: Annotated[psycopg.Connection, Depends(get_connection)],
    now: Annotated[datetime, Depends(utc_now)],
    time_from: Annotated[datetime | None, Query(alias="from")] = None,
    time_to: Annotated[datetime | None, Query(alias="to")] = None,
    limit: Annotated[int, Query(ge=1, le=MAX_KP3H_LIMIT)] = DEFAULT_SOLAR_LIMIT,
) -> Kp3hPage:
    """Real-time estimated 3-hour Kp. ``time_tag`` is the block start.

    The window may be 400 days so the public year ring can load in one
    call. ``limit`` stops at 3300. The default is still 500 rows.
    """
    start, end = _window(time_from, time_to, now, MAX_KP3H_RANGE)
    rows = _query(conn, KP_3H_SQL, (start, end, limit))
    return Kp3hPage(
        time_from=start,
        time_to=end,
        limit=limit,
        rows=[Kp3hRow.model_validate(row) for row in rows],
    )


@router.get("/kp-gfz", response_model=GfzKpPage)
def kp_gfz(
    conn: Annotated[psycopg.Connection, Depends(get_connection)],
    now: Annotated[datetime, Depends(utc_now)],
    time_from: Annotated[datetime | None, Query(alias="from")] = None,
    time_to: Annotated[datetime | None, Query(alias="to")] = None,
    limit: Annotated[int, Query(ge=1, le=MAX_GFZ_LIMIT)] = DEFAULT_SOLAR_LIMIT,
) -> GfzKpPage:
    """GFZ 3-hour Kp since 1932. Recent rows may still be nowcasts.

    The window may be 4200 days so an 11-year ring is one call.
    ``limit`` stops at 40000. This is not ``GET /api/v1/kp-3h``.
    """
    start, end = _window(time_from, time_to, now, MAX_GFZ_RANGE)
    rows = _query(conn, GFZ_KP_SQL, (start, end, limit))
    return GfzKpPage(
        time_from=start,
        time_to=end,
        limit=limit,
        rows=[GfzKpRow.model_validate(row) for row in rows],
    )


@router.get("/satellite-decay", response_model=DecayPage)
def satellite_decay(
    conn: Annotated[psycopg.Connection, Depends(get_connection)],
    now: Annotated[datetime, Depends(utc_now)],
    time_from: Annotated[datetime | None, Query(alias="from")] = None,
    time_to: Annotated[datetime | None, Query(alias="to")] = None,
    limit: Annotated[int, Query(ge=1, le=MAX_DECAY_LIMIT)] = DEFAULT_SOLAR_LIMIT,
    norad_cat_id: Annotated[int | None, Query(gt=0)] = None,
) -> DecayPage:
    """Kilometers per day of two-body perigee. Negative means falling.

    The query looks 14 days before ``from`` so the first point in the
    window can still see the previous epoch. A single epoch has no rate.
    The window may be 400 days. ``limit`` stops at 5000.
    """
    start, end = _window(time_from, time_to, now, MAX_DECAY_RANGE)
    rows = _query(
        conn,
        DECAY_SQL,
        (start - DECAY_LOOKBACK, norad_cat_id, norad_cat_id, start, end, limit),
    )
    return DecayPage(
        time_from=start,
        time_to=end,
        limit=limit,
        rows=[DecayRow.model_validate(row) for row in rows],
    )


@router.get("/alerts", response_model=AlertPage)
def alerts(
    conn: Annotated[psycopg.Connection, Depends(get_connection)],
    now: Annotated[datetime, Depends(utc_now)],
    time_from: Annotated[datetime | None, Query(alias="from")] = None,
    time_to: Annotated[datetime | None, Query(alias="to")] = None,
    limit: Annotated[int, Query(ge=1, le=MAX_LOG_LIMIT)] = DEFAULT_LOG_LIMIT,
) -> AlertPage:
    """Real-time SWPC alert text. The window filters ``issue_datetime``."""
    start, end = _window(time_from, time_to, now)
    rows = _query(conn, ALERTS_SQL, (start, end, limit))
    return AlertPage(
        time_from=start,
        time_to=end,
        limit=limit,
        rows=[AlertRow.model_validate(row) for row in rows],
    )


@router.get("/solar-rv", response_model=SolarRvPage)
def solar_rv(
    conn: Annotated[psycopg.Connection, Depends(get_connection)],
    now: Annotated[datetime, Depends(utc_now)],
    time_from: Annotated[datetime | None, Query(alias="from")] = None,
    time_to: Annotated[datetime | None, Query(alias="to")] = None,
    limit: Annotated[int, Query(ge=1, le=MAX_SOLAR_RV_LIMIT)] = DEFAULT_SOLAR_RV_LIMIT,
) -> SolarRvPage:
    """NEID and EXPRES Sun-as-a-star radial velocity, in meters per second.

    The default window is 7 days. The table keeps 14. ``rv_m_s`` null is
    a gap in the archive, not a velocity of zero.
    """
    start, end = _window(
        time_from,
        time_to,
        now,
        MAX_SOLAR_RV_RANGE,
        default_range=DEFAULT_SOLAR_RV_RANGE,
    )
    rows = _query(conn, SOLAR_RV_SQL, (start, end, limit))
    return SolarRvPage(
        time_from=start,
        time_to=end,
        limit=limit,
        rows=[SolarRvRow.model_validate(row) for row in rows],
    )


@router.get("/satellite-perigee", response_model=PerigeePage)
def satellite_perigee(
    conn: Annotated[psycopg.Connection, Depends(get_connection)],
    now: Annotated[datetime, Depends(utc_now)],
    time_from: Annotated[datetime | None, Query(alias="from")] = None,
    time_to: Annotated[datetime | None, Query(alias="to")] = None,
    limit: Annotated[int, Query(ge=1, le=MAX_SOLAR_LIMIT)] = DEFAULT_SOLAR_LIMIT,
    norad_cat_id: Annotated[int | None, Query(gt=0)] = None,
) -> PerigeePage:
    """Two-body perigee and apogee from CelesTrak rows only.

    ``norad_cat_id`` keeps one satellite. Space-Track rows stay out
    (issue #105).
    """
    start, end = _window(time_from, time_to, now)
    rows = _query(conn, PERIGEE_SQL, (start, end, norad_cat_id, norad_cat_id, limit))
    return PerigeePage(
        time_from=start,
        time_to=end,
        limit=limit,
        rows=[PerigeeRow.model_validate(row) for row in rows],
    )


@router.get("/satellite-status", response_model=StatusPage)
def satellite_status(
    conn: Annotated[psycopg.Connection, Depends(get_connection)],
    limit: Annotated[int, Query(ge=1, le=MAX_STATUS_LIMIT)] = DEFAULT_STATUS_LIMIT,
    norad_cat_id: Annotated[int | None, Query(gt=0)] = None,
) -> StatusPage:
    """CelesTrak SATCAT status for the tracked set.

    ``GET /api/v1/satellite-decay`` is the perigee rate in km/day.
    This route is the catalog status, including a confirmed decay.
    Space-Track is not a source for these rows.
    """
    rows = _query(conn, STATUS_SQL, (norad_cat_id, norad_cat_id, limit))
    return StatusPage(
        limit=limit,
        rows=[StatusRow.model_validate(row) for row in rows],
    )


class SolarSummaryBody(BaseModel):
    """One hourly paragraph for the landing-page lede (issue #132)."""

    processing_level: Literal["real-time"] = "real-time"
    hour_start: datetime
    computed_at: datetime
    text: str
    writer: Literal["grok", "rules"]
    goes_class: str | None
    goes_peak_class: str | None
    wind_speed_km_s: float | None
    estimated_kp: float | None
    alert_count: int


@router.get("/solar-summary", response_model=SolarSummaryBody)
def solar_summary(
    conn: Annotated[psycopg.Connection, Depends(get_connection)],
    now: Annotated[datetime, Depends(utc_now)],
) -> SolarSummaryBody:
    """Hourly assessment of solar activity from stored NOAA rows.

    Locally, Grok writes the paragraph when ``XAI_API_KEY`` is set. The
    reply must use only those numbers. Otherwise, and in production
    until a provider is chosen, fixed rules write it. The paragraph is
    cached for the UTC hour. It is not a forecast.
    """
    moment = now.astimezone(UTC)
    goes_rows = _query(
        conn,
        GOES_SQL,
        (moment - timedelta(hours=6), moment, GOES_LONG, GOES_LONG, 360),
    )
    wind_rows = _query(conn, SOLAR_WIND_SQL, (moment - timedelta(hours=6), moment, 1))
    kp_rows = _query(conn, KP_1M_SQL, (moment - timedelta(hours=6), moment, 5))
    alert_rows = _query(conn, ALERTS_SQL, (moment - timedelta(hours=24), moment, 20))
    facts = facts_from_rows(moment, goes_rows, wind_rows, kp_rows, alert_rows)
    summary = build_summary(facts, moment)
    return SolarSummaryBody(
        hour_start=summary.hour_start,
        computed_at=summary.computed_at,
        text=summary.text,
        writer=summary.writer,
        goes_class=facts.goes_class,
        goes_peak_class=facts.goes_peak_class,
        wind_speed_km_s=facts.wind_speed_km_s,
        estimated_kp=facts.estimated_kp,
        alert_count=facts.alert_count,
    )


@router.get("/kp-interpretation", response_model=InterpretationPage)
def kp_interpretation(
    conn: Annotated[psycopg.Connection, Depends(get_connection)],
    now: Annotated[datetime, Depends(utc_now)],
    span: Annotated[Literal["day", "month", "year", "solar"] | None, Query()] = None,
) -> InterpretationPage:
    """Plain-language comparison for each Kp ring (issue #96).

    The day sentence uses 1-minute estimated Kp. The other three use GFZ
    3-hour Kp. ``span`` keeps one of them. The numbers in each sentence
    are the ``current_mean`` and ``current_max`` on that object, rounded
    to two decimal places.
    """
    moment = now.astimezone(UTC)
    today = moment.replace(hour=0, minute=0, second=0, microsecond=0)
    day_rows = _query(conn, KP_DAY_SUMMARY_SQL, (today - timedelta(days=7), moment))
    gfz_rows = _query(conn, GFZ_DAY_SUMMARY_SQL, (moment,))
    spans = build_spans(moment, day_rows, gfz_rows)
    if span is not None:
        spans = [item for item in spans if item.span == span]
    return InterpretationPage(
        computed_at=moment,
        spans=[InterpretationSpan.model_validate(item.__dict__) for item in spans],
    )


app.include_router(router, prefix="/api/v1", tags=["v1"])
# Unversioned aliases for the cutover; hidden from OpenAPI (ADR 0028).
app.include_router(router, prefix="/api", include_in_schema=False)

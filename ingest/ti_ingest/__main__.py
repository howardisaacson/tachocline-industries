"""Long-running ingest process: solar wind, GOES X-ray, Kp, orbits, and SUVI stills.

Solar wind is issues #26 and #27. GOES X-ray flux is issue #31. Kp and
SWPC alerts are issue #32. CelesTrak GP is issue #34. All four are
interval jobs on one scheduler, in this one process (ADR 0008). The
orbit job is every two hours. The other three share ``SWPC_POLL_MINUTES``.

APScheduler's ``BlockingScheduler`` is the process. ``start()`` does not
return until the scheduler shuts down. Docker stops the container with
SIGTERM; that signal asks the scheduler to stop. An in-flight GET is
not cancelled and is not retried. The next container start fetches again.

Each run lands the raw JSON, validates it, upserts Postgres, and writes
``ingest_log``. Fetch and load stay separate from the scheduler so a
later orchestrator can call the same functions (ADR 0004).

Interval jobs: https://apscheduler.readthedocs.io/en/3.x/userguide.html
"""

from __future__ import annotations

import logging
import signal
from collections.abc import Callable
from datetime import UTC, datetime

import httpx
from apscheduler.job import Job
from apscheduler.schedulers.blocking import BlockingScheduler

from ti_ingest.celestrak_gp import POLL_MINUTES as CELESTRAK_POLL_MINUTES
from ti_ingest.celestrak_gp import poll_celestrak_gp
from ti_ingest.celestrak_gp import startup_line as celestrak_startup_line
from ti_ingest.db import connect
from ti_ingest.gfz_kp import POLL_MINUTES as GFZ_POLL_MINUTES
from ti_ingest.gfz_kp import fetch_gfz
from ti_ingest.gfz_kp import startup_line as gfz_startup_line
from ti_ingest.goes_xray import poll_goes_xray
from ti_ingest.goes_xray import startup_line as goes_startup_line
from ti_ingest.kp_alerts import poll_kp_alerts
from ti_ingest.kp_alerts import startup_line as kp_startup_line
from ti_ingest.load import DBConnection, store_fetch
from ti_ingest.migrate import DatabaseSettings
from ti_ingest.satcat import POLL_MINUTES as SATCAT_POLL_MINUTES
from ti_ingest.satcat import confirmed_decays, poll_satcat
from ti_ingest.satcat import startup_line as satcat_startup_line
from ti_ingest.solar_rv import POLL_MINUTES as SOLAR_RV_POLL_MINUTES
from ti_ingest.solar_rv import fetch_solar_rv
from ti_ingest.solar_rv import startup_line as solar_rv_startup_line
from ti_ingest.spacetrack_gp import POLL_MINUTES as SPACETRACK_POLL_MINUTES
from ti_ingest.spacetrack_gp import SpaceTrackSettings, poll_spacetrack
from ti_ingest.spacetrack_gp import startup_line as spacetrack_startup_line
from ti_ingest.suvi import fetch_suvi_stills, suvi_dir_from_env
from ti_ingest.suvi import make_client as make_suvi_client
from ti_ingest.suvi import startup_line as suvi_startup_line
from ti_ingest.swpc import SwpcSettings, make_client, poll_swpc

logger = logging.getLogger("ti_ingest")

JOB_ID = "swpc_rtsw"
GOES_JOB_ID = "goes_xray"
KP_JOB_ID = "kp_alerts"
CELESTRAK_JOB_ID = "celestrak_gp"
GFZ_JOB_ID = "gfz_kp"
SOLAR_RV_JOB_ID = "solar_rv"
SATCAT_JOB_ID = "satcat_decay"
SPACETRACK_JOB_ID = "spacetrack_gp_history"
SUVI_JOB_ID = "suvi_stills"
SUVI_TIMEZONE = "America/Los_Angeles"
# A daily job that is a few minutes late should still run. The interval
# jobs keep the 60-second grace.
SUVI_MISFIRE_GRACE_SECONDS = 3600
# A start that is a few seconds late still runs once. Later than this,
# the run is skipped instead of firing a backlog. coalesce does the same
# if several intervals were missed while the process was down.
MISFIRE_GRACE_SECONDS = 60


def startup_message(raw_dir: str, poll_minutes: int) -> str:
    """One line for the container log: what this process will do."""
    return (
        f"SWPC poller scheduled every {poll_minutes} min for "
        f"rtsw_wind_1m and rtsw_mag_1m. "
        f"raw_dir={raw_dir}/swpc_rtsw. "
        "Each file is validated and upserted on (time_tag, source)."
    )


def add_swpc_job(
    scheduler: BlockingScheduler,
    poll_minutes: int,
    job: Callable[[], None],
) -> Job:
    """Register the interval job. Does not start the scheduler.

    ``next_run_time`` is now, so the first fetch happens at startup
    instead of after a quiet five minutes. ``max_instances=1`` means a
    slow fetch does not overlap the next one. ``coalesce`` collapses a
    missed backlog into a single run.
    """
    if poll_minutes < 1:
        raise ValueError("poll_minutes must be at least 1")
    return scheduler.add_job(
        job,
        "interval",
        minutes=poll_minutes,
        id=JOB_ID,
        name="SWPC rtsw_wind_1m and rtsw_mag_1m",
        next_run_time=datetime.now(UTC),
        max_instances=1,
        coalesce=True,
        misfire_grace_time=MISFIRE_GRACE_SECONDS,
    )


def add_goes_job(
    scheduler: BlockingScheduler,
    poll_minutes: int,
    job: Callable[[], None],
) -> Job:
    """Register the X-ray interval. Same cadence as solar wind.

    There is no second environment variable. Both jobs read
    ``SWPC_POLL_MINUTES``. A different cadence later would be a new
    variable, not a change to this default.
    """
    if poll_minutes < 1:
        raise ValueError("poll_minutes must be at least 1")
    return scheduler.add_job(
        job,
        "interval",
        minutes=poll_minutes,
        id=GOES_JOB_ID,
        name="GOES primary xrays-6-hour",
        next_run_time=datetime.now(UTC),
        max_instances=1,
        coalesce=True,
        misfire_grace_time=MISFIRE_GRACE_SECONDS,
    )


def add_kp_job(
    scheduler: BlockingScheduler,
    poll_minutes: int,
    job: Callable[[], None],
) -> Job:
    """Register the Kp and alerts interval. Same cadence as solar wind.

    There is no second environment variable. This job reads
    ``SWPC_POLL_MINUTES``, the same number as solar wind and GOES X-ray.
    """
    if poll_minutes < 1:
        raise ValueError("poll_minutes must be at least 1")
    return scheduler.add_job(
        job,
        "interval",
        minutes=poll_minutes,
        id=KP_JOB_ID,
        name="SWPC Kp and alerts",
        next_run_time=datetime.now(UTC),
        max_instances=1,
        coalesce=True,
        misfire_grace_time=MISFIRE_GRACE_SECONDS,
    )


def add_celestrak_job(
    scheduler: BlockingScheduler,
    job: Callable[[], None],
) -> Job:
    """Register the GP interval. Two hours, not ``SWPC_POLL_MINUTES``.

    CelesTrak updates GP data on that cadence. A shorter interval would
    repeat the same download. There is no environment variable for it.
    """
    return scheduler.add_job(
        job,
        "interval",
        minutes=CELESTRAK_POLL_MINUTES,
        id=CELESTRAK_JOB_ID,
        name="CelesTrak GP for the starter satellite set",
        next_run_time=datetime.now(UTC),
        max_instances=1,
        coalesce=True,
        misfire_grace_time=MISFIRE_GRACE_SECONDS,
    )


def add_gfz_job(scheduler: BlockingScheduler, job: Callable[[], None]) -> Job:
    """Register the daily GFZ file. Not ``SWPC_POLL_MINUTES``.

    The file is the long Kp record. Polling it every five minutes would
    re-download the same archive. There is no environment variable.
    """
    return scheduler.add_job(
        job,
        "interval",
        minutes=GFZ_POLL_MINUTES,
        id=GFZ_JOB_ID,
        name="GFZ definitive Kp since 1932",
        next_run_time=datetime.now(UTC),
        max_instances=1,
        coalesce=True,
        misfire_grace_time=MISFIRE_GRACE_SECONDS,
    )


def add_solar_rv_job(scheduler: BlockingScheduler, job: Callable[[], None]) -> Job:
    """Register the daily NEID and EXPRES TAP pull. Not ``SWPC_POLL_MINUTES``.

    The tables change when the archives publish a new day. Polling them
    every five minutes would repeat the same query.
    """
    return scheduler.add_job(
        job,
        "interval",
        minutes=SOLAR_RV_POLL_MINUTES,
        id=SOLAR_RV_JOB_ID,
        name="NEID and EXPRES solar radial velocity",
        next_run_time=datetime.now(UTC),
        max_instances=1,
        coalesce=True,
        misfire_grace_time=MISFIRE_GRACE_SECONDS,
    )


def add_satcat_job(scheduler: BlockingScheduler, job: Callable[[], None]) -> Job:
    """Register the daily SATCAT pull. Not the two-hour GP job."""
    return scheduler.add_job(
        job,
        "interval",
        minutes=SATCAT_POLL_MINUTES,
        id=SATCAT_JOB_ID,
        name="CelesTrak SATCAT decay dates for the starter satellite set",
        next_run_time=datetime.now(UTC),
        max_instances=1,
        coalesce=True,
        misfire_grace_time=MISFIRE_GRACE_SECONDS,
    )


def add_spacetrack_job(scheduler: BlockingScheduler, job: Callable[[], None]) -> Job:
    """Register the daily gp_history pull. Not the two-hour CelesTrak job."""
    return scheduler.add_job(
        job,
        "interval",
        minutes=SPACETRACK_POLL_MINUTES,
        id=SPACETRACK_JOB_ID,
        name="Space-Track gp_history for the starter satellite set",
        next_run_time=datetime.now(UTC),
        max_instances=1,
        coalesce=True,
        misfire_grace_time=MISFIRE_GRACE_SECONDS,
    )


def add_suvi_job(scheduler: BlockingScheduler, job: Callable[[], None]) -> Job:
    """Register the daily SUVI stills download at 05:00 Pacific.

    ``next_run_time`` is now, so a fresh stack does not wait until the
    next morning. After that the cron trigger keeps 5am
    ``America/Los_Angeles``, including daylight saving.
    https://apscheduler.readthedocs.io/en/3.x/modules/triggers/cron.html
    """
    return scheduler.add_job(
        job,
        "cron",
        hour=5,
        minute=0,
        timezone=SUVI_TIMEZONE,
        id=SUVI_JOB_ID,
        name="GOES SUVI six-wavelength stills",
        next_run_time=datetime.now(UTC),
        max_instances=1,
        coalesce=True,
        misfire_grace_time=SUVI_MISFIRE_GRACE_SECONDS,
    )


def build_scheduler(
    poll_minutes: int,
    swpc_job: Callable[[], None],
    goes_job: Callable[[], None],
    kp_job: Callable[[], None],
    celestrak_job: Callable[[], None],
    gfz_job: Callable[[], None],
    satcat_job: Callable[[], None],
    solar_rv_job: Callable[[], None],
    spacetrack_job: Callable[[], None] | None = None,
    suvi_job: Callable[[], None] | None = None,
) -> BlockingScheduler:
    scheduler = BlockingScheduler(timezone=UTC)
    add_swpc_job(scheduler, poll_minutes, swpc_job)
    add_goes_job(scheduler, poll_minutes, goes_job)
    add_kp_job(scheduler, poll_minutes, kp_job)
    add_celestrak_job(scheduler, celestrak_job)
    add_gfz_job(scheduler, gfz_job)
    add_satcat_job(scheduler, satcat_job)
    add_solar_rv_job(scheduler, solar_rv_job)
    if spacetrack_job is not None:
        add_spacetrack_job(scheduler, spacetrack_job)
    if suvi_job is not None:
        add_suvi_job(scheduler, suvi_job)
    return scheduler


def execute_swpc_job(
    settings: SwpcSettings,
    database: DatabaseSettings,
    *,
    transport: httpx.BaseTransport | None = None,
    connect_fn: Callable[[DatabaseSettings], DBConnection] = connect,
    now: datetime | None = None,
) -> None:
    """One scheduled run. Land raw files first, then open Postgres.

    If the database is down, the raw files stay on disk and this function
    returns. It does not raise: the scheduler waits for the next interval
    instead of retrying immediately. ``transport`` and ``connect_fn`` are
    how tests substitute the network and the database.
    """
    started = now if now is not None else datetime.now(UTC)
    with make_client(settings.user_agent, transport=transport) as client:
        fetches = poll_swpc(client, settings.raw_dir, now=started)
    try:
        conn = connect_fn(database)
    except Exception:
        logger.exception(
            "Postgres is unavailable; raw SWPC files were kept and not upserted"
        )
        return
    try:
        for fetch in fetches:
            try:
                store_fetch(conn, fetch, started_at=started)
            except Exception:
                logger.exception("SWPC store failed for %s", fetch.product)
    finally:
        conn.close()


def execute_goes_job(
    settings: SwpcSettings,
    database: DatabaseSettings,
    *,
    transport: httpx.BaseTransport | None = None,
    connect_fn: Callable[[DatabaseSettings], DBConnection] = connect,
    now: datetime | None = None,
) -> None:
    """One X-ray run. Land the raw file first, then open Postgres.

    A database outage keeps the raw file and returns. It does not raise,
    so the scheduler waits for the next interval. This job does not fetch
    solar wind, and the solar-wind job does not fetch X-rays. A 429 on
    one feed does not skip the other.
    """
    started = now if now is not None else datetime.now(UTC)
    with make_client(settings.user_agent, transport=transport) as client:
        fetches = poll_goes_xray(client, settings.raw_dir, now=started)
    try:
        conn = connect_fn(database)
    except Exception:
        logger.exception(
            "Postgres is unavailable; raw GOES X-ray file was kept and not upserted"
        )
        return
    try:
        for fetch in fetches:
            try:
                store_fetch(conn, fetch, started_at=started)
            except Exception:
                logger.exception("GOES X-ray store failed for %s", fetch.product)
    finally:
        conn.close()


def make_job(settings: SwpcSettings, database: DatabaseSettings) -> Callable[[], None]:
    """One solar-wind run. The HTTP client closes before the next interval."""

    def job() -> None:
        execute_swpc_job(settings, database)

    return job


def make_goes_job(
    settings: SwpcSettings, database: DatabaseSettings
) -> Callable[[], None]:
    """One X-ray run. The HTTP client closes before the next interval."""

    def job() -> None:
        execute_goes_job(settings, database)

    return job


def execute_kp_job(
    settings: SwpcSettings,
    database: DatabaseSettings,
    *,
    transport: httpx.BaseTransport | None = None,
    connect_fn: Callable[[DatabaseSettings], DBConnection] = connect,
    now: datetime | None = None,
) -> None:
    """One Kp and alerts run. Land the raw files first, then open Postgres.

    A database outage keeps the raw files and returns. It does not raise,
    so the scheduler waits for the next interval. This job does not fetch
    solar wind or X-rays. A 429 here does not cancel those other jobs.
    """
    started = now if now is not None else datetime.now(UTC)
    with make_client(settings.user_agent, transport=transport) as client:
        fetches = poll_kp_alerts(client, settings.raw_dir, now=started)
    try:
        conn = connect_fn(database)
    except Exception:
        logger.exception(
            "Postgres is unavailable; raw Kp and alert files were kept and not upserted"
        )
        return
    try:
        for fetch in fetches:
            try:
                store_fetch(conn, fetch, started_at=started)
            except Exception:
                logger.exception("Kp/alerts store failed for %s", fetch.product)
    finally:
        conn.close()


def make_kp_job(
    settings: SwpcSettings, database: DatabaseSettings
) -> Callable[[], None]:
    """One Kp and alerts run. The HTTP client closes before the next interval."""

    def job() -> None:
        execute_kp_job(settings, database)

    return job


def execute_celestrak_job(
    settings: SwpcSettings,
    database: DatabaseSettings,
    *,
    transport: httpx.BaseTransport | None = None,
    connect_fn: Callable[[DatabaseSettings], DBConnection] = connect,
    now: datetime | None = None,
) -> None:
    """One GP run. Skip confirmed decays, land raw files, then upsert.

    Confirmed ids are read from ``satellite_status`` when Postgres is up.
    If that read fails, every catalog number is still requested so a
    database outage does not hide a live object. A later outage keeps
    the raw files and returns. This job does not fetch SWPC files.
    """
    started = now if now is not None else datetime.now(UTC)
    skip: dict[int, object] = {}
    try:
        lookup = connect_fn(database)
    except Exception:
        logger.exception(
            "Postgres is unavailable; CelesTrak GP poll will request every catalog number"
        )
    else:
        try:
            skip = confirmed_decays(lookup)
        except Exception:
            logger.exception(
                "Could not read satellite_status; "
                "CelesTrak GP poll will request every catalog number"
            )
        finally:
            lookup.close()
    with make_client(settings.user_agent, transport=transport) as client:
        fetches = poll_celestrak_gp(client, settings.raw_dir, now=started, skip=skip)
    try:
        conn = connect_fn(database)
    except Exception:
        logger.exception(
            "Postgres is unavailable; raw CelesTrak GP files were kept and not upserted"
        )
        return
    try:
        for fetch in fetches:
            try:
                store_fetch(conn, fetch, started_at=started)
            except Exception:
                logger.exception("CelesTrak store failed for %s", fetch.product)
    finally:
        conn.close()


def make_celestrak_job(
    settings: SwpcSettings, database: DatabaseSettings
) -> Callable[[], None]:
    """One GP run. The HTTP client closes before the next interval."""

    def job() -> None:
        execute_celestrak_job(settings, database)

    return job


def execute_gfz_job(
    settings: SwpcSettings,
    database: DatabaseSettings,
    *,
    transport: httpx.BaseTransport | None = None,
    connect_fn: Callable[[DatabaseSettings], DBConnection] = connect,
    now: datetime | None = None,
) -> None:
    """One GFZ run. Land the text file first, then open Postgres."""
    started = now if now is not None else datetime.now(UTC)
    with make_client(settings.user_agent, transport=transport) as client:
        fetch = fetch_gfz(client, settings.raw_dir, started)
    try:
        conn = connect_fn(database)
    except Exception:
        logger.exception(
            "Postgres is unavailable; raw GFZ file was kept and not upserted"
        )
        return
    try:
        store_fetch(conn, fetch, started_at=started)
    except Exception:
        logger.exception("GFZ store failed")
    finally:
        conn.close()


def execute_solar_rv_job(
    settings: SwpcSettings,
    database: DatabaseSettings,
    *,
    transport: httpx.BaseTransport | None = None,
    connect_fn: Callable[[DatabaseSettings], DBConnection] = connect,
    now: datetime | None = None,
) -> None:
    """One solar-RV run. Land the CSV files first, then open Postgres."""
    started = now if now is not None else datetime.now(UTC)
    with make_client(settings.user_agent, transport=transport) as client:
        fetches = fetch_solar_rv(client, settings.raw_dir, started)
    try:
        conn = connect_fn(database)
    except Exception:
        logger.exception(
            "Postgres is unavailable; raw solar RV files were kept and not upserted"
        )
        return
    try:
        for fetch in fetches:
            try:
                store_fetch(conn, fetch, started_at=started)
            except Exception:
                logger.exception("Solar RV store failed for %s", fetch.product)
    finally:
        conn.close()


def make_solar_rv_job(
    settings: SwpcSettings, database: DatabaseSettings
) -> Callable[[], None]:
    """One solar-RV run. The HTTP client closes before the next day."""

    def job() -> None:
        execute_solar_rv_job(settings, database)

    return job


def execute_satcat_job(
    settings: SwpcSettings,
    database: DatabaseSettings,
    *,
    transport: httpx.BaseTransport | None = None,
    connect_fn: Callable[[DatabaseSettings], DBConnection] = connect,
    now: datetime | None = None,
) -> None:
    """One SATCAT run. Land the JSON and the manifest, then upsert status.

    A database outage keeps the raw files and returns. Confirmation is
    the upsert, not the download.
    """
    started = now if now is not None else datetime.now(UTC)
    with make_client(settings.user_agent, transport=transport) as client:
        fetches = poll_satcat(client, settings.raw_dir, now=started)
    try:
        conn = connect_fn(database)
    except Exception:
        logger.exception(
            "Postgres is unavailable; raw SATCAT files were kept and not upserted"
        )
        return
    try:
        for fetch in fetches:
            try:
                store_fetch(conn, fetch, started_at=started)
            except Exception:
                logger.exception("SATCAT store failed for %s", fetch.product)
    finally:
        conn.close()


def make_satcat_job(
    settings: SwpcSettings, database: DatabaseSettings
) -> Callable[[], None]:
    """One SATCAT run. The HTTP client closes before the next day."""

    def job() -> None:
        execute_satcat_job(settings, database)

    return job


def make_gfz_job(
    settings: SwpcSettings, database: DatabaseSettings
) -> Callable[[], None]:
    """One GFZ run. The HTTP client closes before the next day."""

    def job() -> None:
        execute_gfz_job(settings, database)

    return job


def execute_spacetrack_job(
    settings: SwpcSettings,
    database: DatabaseSettings,
    space: SpaceTrackSettings,
    *,
    transport: httpx.BaseTransport | None = None,
    connect_fn: Callable[[DatabaseSettings], DBConnection] = connect,
    now: datetime | None = None,
) -> None:
    """One gp_history run. Login, land the files, then open Postgres."""
    started = now if now is not None else datetime.now(UTC)
    with make_client(settings.user_agent, transport=transport) as client:
        fetches = poll_spacetrack(client, settings.raw_dir, space, started)
    if not fetches:
        return
    try:
        conn = connect_fn(database)
    except Exception:
        logger.exception(
            "Postgres is unavailable; raw Space-Track files were kept and not upserted"
        )
        return
    try:
        for fetch in fetches:
            try:
                store_fetch(conn, fetch, started_at=started)
            except Exception:
                logger.exception("Space-Track store failed for %s", fetch.product)
    finally:
        conn.close()


def make_spacetrack_job(
    settings: SwpcSettings,
    database: DatabaseSettings,
    space: SpaceTrackSettings,
) -> Callable[[], None]:
    """One gp_history run. The HTTP client closes before the next day."""

    def job() -> None:
        execute_spacetrack_job(settings, database, space)

    return job


def execute_suvi_job(
    settings: SwpcSettings,
    *,
    transport: httpx.BaseTransport | None = None,
) -> None:
    """One SUVI run. Overwrite the current six PNGs. No database write."""
    suvi_dir = suvi_dir_from_env()
    with make_suvi_client(settings.user_agent, transport=transport) as client:
        fetch_suvi_stills(client, suvi_dir)


def make_suvi_job(settings: SwpcSettings) -> Callable[[], None]:
    """One SUVI run. The HTTP client closes before the next day."""

    def job() -> None:
        execute_suvi_job(settings)

    return job


def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    settings = SwpcSettings.from_env()
    database = DatabaseSettings.from_env()
    logger.info("%s", startup_message(str(settings.raw_dir), settings.poll_minutes))
    logger.info("%s", goes_startup_line(str(settings.raw_dir), settings.poll_minutes))
    logger.info("%s", kp_startup_line(str(settings.raw_dir), settings.poll_minutes))
    logger.info("%s", celestrak_startup_line(str(settings.raw_dir)))
    logger.info("%s", gfz_startup_line(str(settings.raw_dir)))
    logger.info("%s", satcat_startup_line(str(settings.raw_dir)))
    logger.info("%s", solar_rv_startup_line(str(settings.raw_dir)))
    logger.info("%s", suvi_startup_line(str(suvi_dir_from_env())))
    space = SpaceTrackSettings.from_env()
    logger.info("%s", spacetrack_startup_line(str(settings.raw_dir), space.enabled))
    scheduler = build_scheduler(
        settings.poll_minutes,
        make_job(settings, database),
        make_goes_job(settings, database),
        make_kp_job(settings, database),
        make_celestrak_job(settings, database),
        make_gfz_job(settings, database),
        make_satcat_job(settings, database),
        make_solar_rv_job(settings, database),
        make_spacetrack_job(settings, database, space) if space.enabled else None,
        make_suvi_job(settings),
    )

    def handle_stop(signum: int, _frame: object) -> None:
        logger.info("Received signal %s; stopping", signum)
        if scheduler.running:
            # wait=False returns without blocking on the GET. The request
            # is not sent again.
            scheduler.shutdown(wait=False)

    signal.signal(signal.SIGTERM, handle_stop)
    signal.signal(signal.SIGINT, handle_stop)
    scheduler.start()
    logger.info("Ingest process stopped")


if __name__ == "__main__":
    main()

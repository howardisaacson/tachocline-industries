"""SATCAT decay records and the raw-file manifest. HTTP is a fake."""

from __future__ import annotations

import json
import logging
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Self

import httpx
import pytest

from ti_ingest.__main__ import execute_satcat_job
from ti_ingest.celestrak_gp import CATALOG_NUMBERS
from ti_ingest.decay import is_confirmed_decay, lifetime_days, status_write
from ti_ingest.gfz_kp import FILE_URL, fetch_gfz
from ti_ingest.load import SATCAT_UPSERT, store_fetch
from ti_ingest.manifest import manifest_path, sha256_hex
from ti_ingest.migrate import DatabaseSettings
from ti_ingest.models import SatcatRow
from ti_ingest.satcat import poll_satcat, record_url, startup_line
from ti_ingest.swpc import FetchResult, SwpcSettings, make_client

WHEN = datetime(2026, 11, 1, 18, tzinfo=UTC)
SWIFT_DECAY = date(2026, 11, 4)
SWIFT_LAUNCH = date(2004, 11, 20)


def test_satcat_lands_each_catalog_number_with_a_manifest(tmp_path) -> None:
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        catnr = int(request.url.params["CATNR"])
        body = json.dumps(
            [
                {
                    "NORAD_CAT_ID": catnr,
                    "OBJECT_NAME": "TEST",
                    "DECAY_DATE": "",
                }
            ]
        ).encode()
        return httpx.Response(200, content=body)

    with make_client(
        "TachoclineIndustries/0.1 (test)",
        transport=httpx.MockTransport(handler),
    ) as client:
        results = poll_satcat(client, tmp_path, now=WHEN)

    assert [item.product for item in results] == [
        f"satcat-{catnr}" for catnr in CATALOG_NUMBERS
    ]
    assert seen == [record_url(catnr) for catnr in CATALOG_NUMBERS]
    assert results[0].path is not None
    sidecar = manifest_path(results[0].path)
    record = json.loads(sidecar.read_text(encoding="utf-8"))
    body = results[0].path.read_bytes()
    assert record["url"] == record_url(CATALOG_NUMBERS[0])
    assert record["retrieved_at"] == "2026-11-01T18:00:00Z"
    assert record["sha256"] == sha256_hex(body)
    assert record["source"] == "satcat"
    assert record["bytes"] == len(body)


def test_satcat_stops_on_429(tmp_path) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(429, content=b"slow down")

    with make_client("test", transport=httpx.MockTransport(handler)) as client:
        results = poll_satcat(client, tmp_path, now=WHEN)

    assert len(results) == 1
    assert results[0].stop_run is True
    assert list(tmp_path.rglob("*.json")) == []


def test_gfz_file_gets_a_manifest(tmp_path) -> None:
    body = b"2026 10 27 example file\n"

    def handler(request: httpx.Request) -> httpx.Response:
        assert str(request.url) == FILE_URL
        return httpx.Response(200, content=body)

    with make_client("test", transport=httpx.MockTransport(handler)) as client:
        result = fetch_gfz(client, tmp_path, WHEN)

    assert result.path is not None
    assert result.path.suffix == ".txt"
    record = json.loads(manifest_path(result.path).read_text(encoding="utf-8"))
    assert record["url"] == FILE_URL
    assert record["sha256"] == sha256_hex(body)
    assert record["source"] == "gfz_kp"
    assert record["product"] == "gfz-kp-3h"


def _swift_row(**extra: object) -> dict[str, object]:
    row: dict[str, object] = {
        "OBJECT_NAME": "SWIFT",
        "OBJECT_ID": "2004-047A",
        "NORAD_CAT_ID": 28485,
        "OPS_STATUS_CODE": "D",
        "LAUNCH_DATE": "2004-11-20",
        "DECAY_DATE": "2026-11-04",
        "ORBIT_TYPE": "IMP",
    }
    row.update(extra)
    return row


class FakeDB:
    def __init__(self) -> None:
        self.rows: dict[int, tuple[object, ...]] = {}
        self.logs: list[tuple[object, ...]] = []
        self.statements: list[str] = []
        self._rows: dict[int, tuple[object, ...]] = {}
        self._logs: list[tuple[object, ...]] = []
        self.closed = False

    def cursor(self) -> FakeCursor:
        return FakeCursor(self)

    def commit(self) -> None:
        self.rows.update(self._rows)
        self.logs.extend(self._logs)
        self._rows = {}
        self._logs = []

    def rollback(self) -> None:
        self._rows = {}
        self._logs = []

    def close(self) -> None:
        self.closed = True


class FakeCursor:
    def __init__(self, db: FakeDB) -> None:
        self.db = db

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_args: object) -> None:
        return None

    def execute(self, query: str, params: tuple[object, ...] = ()) -> None:
        self.db.statements.append(query)
        if "INSERT INTO ingest_log" in query:
            self.db._logs.append(params)
            return
        if "INSERT INTO satellite_status" in query:
            self.db._rows[int(params[0])] = params
            return
        raise AssertionError(query)

    def executemany(self, query: str, params_seq: list[tuple[object, ...]]) -> None:
        for params in params_seq:
            self.execute(query, params)

    def fetchall(self) -> list[tuple[object, ...]]:
        return []


def test_empty_decay_date_is_not_confirmed() -> None:
    row = SatcatRow.model_validate(_swift_row(DECAY_DATE="", OPS_STATUS_CODE="+"))
    assert row.decay_date is None
    assert is_confirmed_decay(row) is False
    written = status_write(row, now=WHEN)
    assert written.confirmed_at is None
    assert written.drag_status == "not_applicable"
    assert written.lifetime_days is None


def test_decay_needs_both_the_date_and_status_d() -> None:
    date_only = SatcatRow.model_validate(_swift_row(OPS_STATUS_CODE="+"))
    status_only = SatcatRow.model_validate(_swift_row(DECAY_DATE=""))
    both = SatcatRow.model_validate(_swift_row())
    assert is_confirmed_decay(date_only) is False
    assert is_confirmed_decay(status_only) is False
    assert is_confirmed_decay(both) is True
    assert lifetime_days(SWIFT_LAUNCH, SWIFT_DECAY) == 8019
    written = status_write(both, now=WHEN)
    assert written.lifetime_days == 8019
    assert written.decay_scenario == "uncontrolled_reentry"
    assert written.drag_status == "unavailable"
    assert "Unavailable" in (written.drag_note or "")
    assert "commanded deorbit" in (written.decay_scenario_note or "")


def test_startup_line_says_status_is_upserted() -> None:
    message = startup_line("/data/raw")
    assert "satellite_status" in message
    assert "OPS_STATUS_CODE is D" in message
    assert "Nothing is upserted" not in message


def test_satcat_upsert_keeps_the_first_confirmation(tmp_path: Path) -> None:
    path = tmp_path / "satcat.json"
    path.write_bytes(json.dumps([_swift_row()]).encode())
    db = FakeDB()
    store_fetch(
        db,
        FetchResult("satcat-28485", 200, path, None, False),
        started_at=WHEN,
    )
    assert SATCAT_UPSERT in db.statements
    stored = db.rows[28485]
    assert stored[5] == SWIFT_DECAY
    assert stored[7] == 8019
    assert stored[10] == "unavailable"
    assert stored[13] == WHEN
    assert "COALESCE" in SATCAT_UPSERT


def test_satcat_job_upserts_and_logs_confirmation(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        catnr = int(request.url.params["CATNR"])
        if catnr == 28485:
            body = json.dumps([_swift_row()]).encode()
        else:
            body = json.dumps(
                [
                    {
                        "NORAD_CAT_ID": catnr,
                        "OBJECT_NAME": "TEST",
                        "OBJECT_ID": "1998-067A",
                        "OPS_STATUS_CODE": "+",
                        "LAUNCH_DATE": "1998-11-20",
                        "DECAY_DATE": "",
                        "ORBIT_TYPE": "ORB",
                    }
                ]
            ).encode()
        return httpx.Response(200, content=body)

    db = FakeDB()
    caplog.set_level(logging.INFO)
    execute_satcat_job(
        SwpcSettings(tmp_path, "TachoclineIndustries/0.1 (test)", 5),
        DatabaseSettings("db", 5432, "ti_admin", "not-used", "tachocline"),
        transport=httpx.MockTransport(handler),
        connect_fn=lambda _database: db,
        now=WHEN,
    )
    assert 28485 in db.rows
    assert db.rows[28485][13] == WHEN
    assert "SATCAT confirmed decay of SWIFT (28485)" in caplog.text
    assert db.closed is True
    assert len(list(tmp_path.rglob("*.json"))) >= 5


def test_satcat_postgres_outage_keeps_raw_files(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"[]")

    def boom(_settings: DatabaseSettings) -> FakeDB:
        raise OSError("db down")

    caplog.set_level(logging.ERROR)
    execute_satcat_job(
        SwpcSettings(tmp_path, "test", 5),
        DatabaseSettings("db", 5432, "ti_admin", "not-used", "tachocline"),
        transport=httpx.MockTransport(handler),
        connect_fn=boom,
        now=WHEN,
    )
    landed = [
        path
        for path in tmp_path.rglob("*.json")
        if not path.name.endswith(".manifest.json")
    ]
    assert len(landed) == 5
    assert "raw SATCAT files were kept" in caplog.text
    assert "not-used" not in caplog.text

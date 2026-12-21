"""SUVI stills: shared timestamp, overwrite, and the 5am Pacific job.

Network is mocked. Filename shapes were checked on 2026-12-21 against
https://services.swpc.noaa.gov/images/animations/suvi/primary/.
"""

from __future__ import annotations

from datetime import UTC
from pathlib import Path

import httpx
from apscheduler.schedulers.blocking import BlockingScheduler
from apscheduler.triggers.cron import CronTrigger

from ti_ingest.__main__ import SUVI_JOB_ID, SUVI_TIMEZONE, add_suvi_job, build_scheduler
from ti_ingest.suvi import (
    CHANNELS,
    fetch_suvi_stills,
    newest_shared_start,
    parse_directory,
)

PNG = b"\x89PNG\r\n\x1a\n" + b"fake-suvi"


def _name(channel: str, start: str, end: str, sat: str = "19") -> str:
    return f"or_suvi-l2-ci{channel}_g{sat}_s{start}_e{end}_v1-0-2.png"


def _index(channel: str, stamps: list[tuple[str, str]]) -> str:
    links = "\n".join(
        f'<a href="{_name(channel, start, end)}">{_name(channel, start, end)}</a>'
        for start, end in stamps
    )
    return f"<html><body>{links}</body></html>"


def test_parse_directory_keeps_one_file_per_start() -> None:
    html = _index(
        "094",
        [
            ("20261221T195200Z", "20261221T195600Z"),
            ("20261221T195200Z", "20261221T195600Z"),
            ("20261221T195600Z", "20261221T200000Z"),
        ],
    )
    frames = parse_directory("094", html)
    assert set(frames) == {"20261221T195200Z", "20261221T195600Z"}
    assert frames["20261221T195200Z"].spacecraft == "GOES-19"
    assert parse_directory("131", html) == {}


def test_newest_shared_start_ignores_a_newer_unshared_frame() -> None:
    by_channel = {
        channel: parse_directory(
            channel,
            _index(
                channel,
                [("20261221T195200Z", "20261221T195600Z")]
                + (
                    [("20261221T202800Z", "20261221T203200Z")]
                    if channel in {"131", "304"}
                    else []
                ),
            ),
        )
        for channel in CHANNELS
    }
    assert newest_shared_start(by_channel) == "20261221T195200Z"


def test_fetch_overwrites_the_current_set_and_writes_metadata(tmp_path: Path) -> None:
    previous = tmp_path / "094.png"
    previous.write_bytes(b"old")
    starts = {
        "094": [("20261221T195200Z", "20261221T195600Z")],
        "131": [
            ("20261221T195200Z", "20261221T195600Z"),
            ("20261221T202800Z", "20261221T203200Z"),
        ],
        "171": [("20261221T195200Z", "20261221T195600Z")],
        "195": [("20261221T195200Z", "20261221T195600Z")],
        "284": [("20261221T195200Z", "20261221T195600Z")],
        "304": [
            ("20261221T195200Z", "20261221T195600Z"),
            ("20261221T202800Z", "20261221T203200Z"),
        ],
    }

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        for channel in CHANNELS:
            if path.endswith(f"/{channel}/"):
                return httpx.Response(200, text=_index(channel, starts[channel]))
            if f"/{channel}/" in path and path.endswith(".png"):
                assert "s20261221T195200Z" in path
                return httpx.Response(200, content=PNG)
        return httpx.Response(404)

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        assert fetch_suvi_stills(client, tmp_path) is True

    for channel in CHANNELS:
        assert (tmp_path / f"{channel}.png").read_bytes() == PNG
    metadata = (tmp_path / "metadata.json").read_text(encoding="utf-8")
    assert '"start_utc": "2026-12-21T19:52:00Z"' in metadata
    assert '"end_utc": "2026-12-21T19:56:00Z"' in metadata
    assert list(tmp_path.glob("*.tmp")) == []
    assert sorted(path.name for path in tmp_path.iterdir()) == [
        "094.png",
        "131.png",
        "171.png",
        "195.png",
        "284.png",
        "304.png",
        "metadata.json",
    ]


def test_http_404_leaves_the_previous_set(tmp_path: Path) -> None:
    previous = tmp_path / "094.png"
    previous.write_bytes(b"keep-me")

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(404)

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        assert fetch_suvi_stills(client, tmp_path) is False
    assert previous.read_bytes() == b"keep-me"
    assert not (tmp_path / "metadata.json").exists()


def test_suvi_job_is_daily_at_5am_pacific() -> None:
    scheduler = BlockingScheduler(timezone=UTC)
    job = add_suvi_job(scheduler, lambda: None)
    assert job.id == SUVI_JOB_ID
    assert isinstance(job.trigger, CronTrigger)
    fields = {field.name: str(field) for field in job.trigger.fields}
    assert fields["hour"] == "5"
    assert fields["minute"] == "0"
    assert str(job.trigger.timezone) == SUVI_TIMEZONE
    both = build_scheduler(
        5,
        lambda: None,
        lambda: None,
        lambda: None,
        lambda: None,
        lambda: None,
        lambda: None,
        lambda: None,
        suvi_job=lambda: None,
    )
    assert SUVI_JOB_ID in {item.id for item in both.get_jobs()}

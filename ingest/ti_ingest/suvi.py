"""Download one shared GOES SUVI timestamp at six wavelengths.

The home page shows 94, 131, 171, 195, 284, and 304 angstroms. NOAA
publishes those as Level 2 composite PNGs under
``https://services.swpc.noaa.gov/images/animations/suvi/primary/``.
Each channel directory also has ``latest.png``, but those six files
are not always the same four-minute window. This job lists the
directories, keeps the newest start time that exists in all six, and
overwrites the current set. Older downloads are not kept.

Checked 2026-12-21: filenames look like
``or_suvi-l2-ci094_g19_s20261221T195200Z_e20261221T195600Z_v1-0-2.png``.

A 4xx response is logged and not retried. A partial set is discarded,
so the page keeps the previous pictures.

httpx timeouts: https://www.python-httpx.org/advanced/timeouts/
"""

from __future__ import annotations

import json
import logging
import os
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import httpx

from ti_ingest.swpc import HTTP_TIMEOUT

logger = logging.getLogger(__name__)

BASE_URL = "https://services.swpc.noaa.gov/images/animations/suvi/primary"
CHANNELS = ("094", "131", "171", "195", "284", "304")
PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
METADATA_NAME = "metadata.json"
# Directory index plus six PNGs. One attempt, not a retry loop.
_FILE_RE = re.compile(
    r"or_suvi-l2-ci(?P<channel>\d{3})_g(?P<sat>\d+)_"
    r"s(?P<start>\d{8}T\d{6}Z)_e(?P<end>\d{8}T\d{6}Z)_v[\w.-]+\.png"
)


@dataclass(frozen=True)
class SuviFrame:
    """One channel file at one NOAA start and end time."""

    channel: str
    spacecraft: str
    start: str
    end: str
    filename: str

    @property
    def url(self) -> str:
        return f"{BASE_URL}/{self.channel}/{self.filename}"


def suvi_dir_from_env() -> Path:
    """Directory the web container also mounts. Default matches Compose."""
    return Path(os.environ.get("SUVI_DATA_DIR", "/data/suvi"))


def startup_line(suvi_dir: str) -> str:
    """One line for the container log, beside the other poller lines."""
    return (
        "GOES SUVI stills scheduled daily at 05:00 America/Los_Angeles "
        f"for channels {', '.join(CHANNELS)}. suvi_dir={suvi_dir}. "
        "The current set is overwritten. Older images are not kept."
    )


def make_client(
    user_agent: str,
    transport: httpx.BaseTransport | None = None,
) -> httpx.Client:
    """HTTP client for directory listings and PNG downloads.

    The solar-wind client asks for JSON. These URLs are HTML and PNG,
    so this client accepts any type. ``User-Agent`` still names TI.
    """
    return httpx.Client(
        transport=transport,
        timeout=HTTP_TIMEOUT,
        headers={"User-Agent": user_agent, "Accept": "*/*"},
        follow_redirects=True,
    )


def parse_directory(channel: str, html: str) -> dict[str, SuviFrame]:
    """Map start time to the matching file for one channel.

    The Apache index can list the same filename twice. Later copies
    replace earlier ones. A file for a different channel is ignored.
    """
    frames: dict[str, SuviFrame] = {}
    for match in _FILE_RE.finditer(html):
        if match.group("channel") != channel:
            continue
        start = match.group("start")
        frames[start] = SuviFrame(
            channel=channel,
            spacecraft=f"GOES-{match.group('sat')}",
            start=start,
            end=match.group("end"),
            filename=match.group(0),
        )
    return frames


def newest_shared_start(by_channel: dict[str, dict[str, SuviFrame]]) -> str | None:
    """Newest start time present in every channel, or None if there is none."""
    if len(by_channel) != len(CHANNELS):
        return None
    shared: set[str] | None = None
    for channel in CHANNELS:
        starts = set(by_channel.get(channel, {}))
        shared = starts if shared is None else shared & starts
        if not shared:
            return None
    return max(shared) if shared else None


def _stamp_to_iso(stamp: str) -> str:
    """``20261221T195200Z`` becomes ``2026-12-21T19:52:00Z``."""
    parsed = datetime.strptime(stamp, "%Y%m%dT%H%M%SZ").replace(tzinfo=UTC)
    return parsed.strftime("%Y-%m-%dT%H:%M:%SZ")


def _get(client: httpx.Client, url: str) -> httpx.Response | None:
    """GET once. 4xx and transport errors are logged and not retried."""
    try:
        response = client.get(url)
    except httpx.HTTPError:
        logger.exception("SUVI GET failed for %s", url)
        return None
    if response.status_code >= 400:
        logger.error("SUVI GET %s returned HTTP %s", url, response.status_code)
        return None
    return response


def _write_atomic(path: Path, body: bytes) -> None:
    """Write beside the target, then replace, so nginx never sees a half file."""
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_bytes(body)
    tmp.replace(path)


def fetch_suvi_stills(client: httpx.Client, suvi_dir: Path) -> bool:
    """Replace the current six PNGs when a shared timestamp is available.

    Returns True when the directory now holds a complete new set.
    Returns False when the previous files, if any, were left unchanged.
    """
    by_channel: dict[str, dict[str, SuviFrame]] = {}
    for channel in CHANNELS:
        response = _get(client, f"{BASE_URL}/{channel}/")
        if response is None:
            return False
        frames = parse_directory(channel, response.text)
        if not frames:
            logger.error("SUVI directory for %s had no composite PNG names", channel)
            return False
        by_channel[channel] = frames

    start = newest_shared_start(by_channel)
    if start is None:
        logger.error("SUVI directories had no start time shared by all six channels")
        return False

    chosen = [by_channel[channel][start] for channel in CHANNELS]
    ends = {frame.end for frame in chosen}
    spacecraft = {frame.spacecraft for frame in chosen}
    if len(ends) != 1 or len(spacecraft) != 1:
        logger.error(
            "SUVI shared start %s did not agree on end time or spacecraft", start
        )
        return False

    bodies: dict[str, bytes] = {}
    for frame in chosen:
        response = _get(client, frame.url)
        if response is None:
            return False
        if not response.content.startswith(PNG_MAGIC):
            logger.error("SUVI %s was not a PNG", frame.url)
            return False
        bodies[frame.channel] = response.content

    suvi_dir.mkdir(parents=True, exist_ok=True)
    for channel, body in bodies.items():
        _write_atomic(suvi_dir / f"{channel}.png", body)

    metadata = {
        "spacecraft": chosen[0].spacecraft,
        "start_utc": _stamp_to_iso(chosen[0].start),
        "end_utc": _stamp_to_iso(chosen[0].end),
        "channels": list(CHANNELS),
        "source": BASE_URL + "/",
    }
    _write_atomic(
        suvi_dir / METADATA_NAME,
        (json.dumps(metadata, indent=2) + "\n").encode("utf-8"),
    )
    logger.info(
        "SUVI stills updated to %s %s–%s",
        metadata["spacecraft"],
        metadata["start_utc"],
        metadata["end_utc"],
    )
    return True

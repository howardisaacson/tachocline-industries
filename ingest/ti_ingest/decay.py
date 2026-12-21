"""Decay confirmation, lifetime, scenario notes, and drag status.

Issue #118. A GP 404 is not confirmation. SATCAT confirms decay only
when ``DECAY_DATE`` is a date and ``OPS_STATUS_CODE`` is ``D``
(Decayed/Deorbited):
https://celestrak.org/satcat/status.php

Lifetime is the decay date minus the launch date, in days. The Swift
write-up is the first curated scenario. Other objects stay
``unclassified`` until a cited note is added. Drag is ``unavailable``
unless a later change stores an estimate with its assumptions.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime

from ti_ingest.models import SatcatRow

SOURCE = "celestrak-satcat"

# Swift (NORAD 28485). Launch date: NASA mission page and SATCAT
# LAUNCH_DATE, both 2004-11-20. Decay date: SATCAT DECAY_DATE 2026-11-04.
# Scenario sources, checked 2026-12-21:
# https://science.nasa.gov/mission/swift/
# https://science.nasa.gov/blogs/swift/2026/10/23/nasas-swift-mission-ends-ahead-of-re-entry/
# https://science.nasa.gov/blogs/swift/2026/11/02/nasas-swift-observatory-to-re-enter-atmosphere/
SWIFT_CATNR = 28485
SWIFT_SCENARIO = "uncontrolled_reentry"
SWIFT_SCENARIO_NOTE = (
    "Classified as an uncontrolled atmospheric re-entry after the end of "
    "operations. NASA's 2026-10-23 Swift blog says recent solar activity "
    "increased drag, a servicing mission ended in August without a boost, "
    "and operations were ended to prepare for re-entry. NASA's 2026-11-04 "
    "update says the U.S. Space Force confirmed re-entry at 7:39 a.m. EST "
    "over North Sumatra. SATCAT lists ORBIT_TYPE IMP (Impact) and "
    "DECAY_DATE 2026-11-04. No cited source describes a commanded deorbit "
    "burn. Unknown: how much of the spacecraft survived, and the "
    "ballistic coefficient during the last days."
)
SWIFT_DRAG_NOTE = (
    "Unavailable. This stack has no mass or drag-area model, no "
    "NRLMSISE-00 or JB2008 density run, and only the GP epochs the "
    "two-hour poller stored. Space-Track history, if present, stays "
    "private and is not used for a public drag number."
)
GENERIC_DRAG_NOTE = (
    "Unavailable. A drag estimate needs a cited ballistic coefficient, "
    "a density model, and an element history long enough to fit. Those "
    "inputs are not in this pipeline yet."
)
GENERIC_SCENARIO_NOTE = (
    "SATCAT records a decay date and status D. The scenario is not yet "
    "classified from cited sources. ORBIT_TYPE is stored as the catalog "
    "published it."
)


@dataclass(frozen=True)
class StatusWrite:
    """One ``satellite_status`` upsert, including confirmation fields."""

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

    def as_params(self) -> tuple[object, ...]:
        return (
            self.norad_cat_id,
            self.object_name,
            self.object_id,
            self.ops_status_code,
            self.launch_date,
            self.decay_date,
            self.orbit_type,
            self.lifetime_days,
            self.decay_scenario,
            self.decay_scenario_note,
            self.drag_status,
            self.drag_note,
            self.source,
            self.confirmed_at,
            self.updated_at,
        )


def is_confirmed_decay(row: SatcatRow) -> bool:
    """True only when SATCAT has both a decay date and status D."""
    return row.decay_date is not None and row.ops_status_code == "D"


def lifetime_days(launch: date | None, decay: date | None) -> int | None:
    """Calendar days from launch date to decay date. None if either is missing."""
    if launch is None or decay is None:
        return None
    days = (decay - launch).days
    if days < 0:
        return None
    return days


def status_write(row: SatcatRow, *, now: datetime) -> StatusWrite:
    """Build the row the SATCAT job upserts."""
    confirmed = is_confirmed_decay(row)
    scenario: str | None = None
    scenario_note: str | None = None
    drag_status = "not_applicable"
    drag_note: str | None = None
    life: int | None = None
    confirmed_at: datetime | None = None
    if confirmed:
        confirmed_at = now
        life = lifetime_days(row.launch_date, row.decay_date)
        drag_status = "unavailable"
        if row.norad_cat_id == SWIFT_CATNR:
            scenario = SWIFT_SCENARIO
            scenario_note = SWIFT_SCENARIO_NOTE
            drag_note = SWIFT_DRAG_NOTE
        else:
            scenario = "unclassified"
            scenario_note = GENERIC_SCENARIO_NOTE
            drag_note = GENERIC_DRAG_NOTE
    return StatusWrite(
        norad_cat_id=row.norad_cat_id,
        object_name=row.object_name,
        object_id=row.object_id,
        ops_status_code=row.ops_status_code,
        launch_date=row.launch_date,
        decay_date=row.decay_date,
        orbit_type=row.orbit_type,
        lifetime_days=life,
        decay_scenario=scenario,
        decay_scenario_note=scenario_note,
        drag_status=drag_status,
        drag_note=drag_note,
        source=SOURCE,
        confirmed_at=confirmed_at,
        updated_at=now,
    )

"""Pydantic models for SWPC solar-wind, GOES X-ray, Kp, alert, GP, and SATCAT rows.

A pydantic model is a class that declares the fields of one record.
``model_validate`` checks a dictionary from the JSON file. It returns
the object when the record fits, and raises ``ValidationError`` when it
does not. The loader counts those failures and skips the bad rows.

https://pydantic.dev/docs/validation/latest/concepts/models/

The columns are the ones in ``db/migrations/0001_solar_wind.sql``. The
live files also carry alpha-particle values, proton velocity, angles,
and quality flags (checked 2026-10-25). Those stay in the raw JSON.
``extra="ignore"`` means a new unused key does not reject the row. A
missing key that we do store still rejects it: the field is required,
and JSON ``null`` is allowed because the feed has gaps (ADR 0003).

``time_tag`` in the solar-wind and Kp files is a UTC clock with no zone
suffix, for example ``2026-10-25T21:10:00``. The GOES X-ray file appends
``Z`` (checked 2026-10-25). Alert ``issue_datetime`` uses a space and
fractional seconds, for example ``2026-10-25 09:27:50.723``. A naive
value is stored as UTC. The X-ray columns are in
``db/migrations/0002_goes_xray_flux.sql``. The Kp and alert columns are
in ``db/migrations/0003_kp_alerts.sql``. A CelesTrak GP ``EPOCH`` is the
same kind of naive UTC clock. Those columns, plus the derived altitudes,
are in ``db/migrations/0004_satellite_gp.sql``. A solar RV
row is built by ``ti_ingest.solar_rv`` after unit conversion. Those
columns are in ``db/migrations/0007_solar_rv.sql``. A SATCAT row is
one catalog record. Those columns are in
``db/migrations/0008_satellite_status.sql``. Empty SATCAT dates are
``""`` in the JSON and become ``None``.
"""

from __future__ import annotations

from datetime import UTC, date, datetime
from typing import Annotated, Literal

from pydantic import (
    AliasChoices,
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
    model_validator,
)

from ti_ingest.elements import altitudes_km


def _as_utc(value: datetime) -> datetime:
    """SWPC writes UTC. A naive clock is that UTC, not the machine's zone."""
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


class StoredRow(BaseModel):
    """A row the loader can upsert. Each feed subclasses this.

    ``as_params`` is the column order of that table's INSERT. The loader
    does not care which feed it is, only that the tuple matches the SQL.
    """

    model_config = ConfigDict(extra="ignore")

    def as_params(self) -> tuple[object, ...]:
        raise NotImplementedError


class SwpcRow(StoredRow):
    """Fields shared by the wind and magnetic-field files."""

    model_config = ConfigDict(extra="ignore")

    time_tag: datetime
    # strict: a number or the string "true" is a different shape, not a quiet success.
    source: Annotated[str, Field(strict=True)]
    active: Annotated[bool, Field(strict=True)]

    @field_validator("time_tag")
    @classmethod
    def time_tag_as_utc(cls, value: datetime) -> datetime:
        return _as_utc(value)

    @field_validator("source")
    @classmethod
    def source_not_blank(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("source is blank")
        return stripped


class WindRow(SwpcRow):
    """One plasma minute from ``rtsw_wind_1m``.

    The measurement fields are required keys. ``null`` is a gap and is
    stored. Omitting the key is a schema change and is rejected.
    """

    proton_speed: float | None
    proton_density: float | None
    proton_temperature: float | None

    def as_params(self) -> tuple[object, ...]:
        return (
            self.time_tag,
            self.source,
            self.active,
            self.proton_speed,
            self.proton_density,
            self.proton_temperature,
        )


class MagRow(SwpcRow):
    """One magnetic-field minute from ``rtsw_mag_1m``. Values are nanotesla."""

    bt: float | None
    bx_gse: float | None
    by_gse: float | None
    bz_gse: float | None
    bx_gsm: float | None
    by_gsm: float | None
    bz_gsm: float | None

    def as_params(self) -> tuple[object, ...]:
        return (
            self.time_tag,
            self.source,
            self.active,
            self.bt,
            self.bx_gse,
            self.by_gse,
            self.bz_gse,
            self.bx_gsm,
            self.by_gsm,
            self.bz_gsm,
        )


class XrayRow(StoredRow):
    """One GOES X-ray minute from ``xrays-6-hour.json`` (issue #31).

    The file has two rows per minute, one per ``energy`` band. ``flux``
    is the electron-corrected value SWPC publishes for the chart, in
    watts per square metre. ``observed_flux`` is the measurement before
    that correction. The JSON key ``electron_contaminaton`` is misspelled
    upstream (checked 2026-10-25). ``validation_alias`` reads that key
    and the corrected spelling, so a quiet fix upstream does not reject
    the file. The Python name and the SQL column use the corrected word.

    A missing key is a schema change and is rejected. JSON ``null`` is a
    gap and is stored. ``extra="ignore"`` keeps unused keys in the raw file.
    """

    model_config = ConfigDict(extra="ignore", populate_by_name=True)

    time_tag: datetime
    satellite: Annotated[int, Field(strict=True, gt=0)]
    energy: Annotated[str, Field(strict=True)]
    flux: float | None
    observed_flux: float | None
    electron_correction: float | None
    electron_contamination: bool | None = Field(
        strict=True,
        validation_alias=AliasChoices(
            "electron_contaminaton",
            "electron_contamination",
        ),
    )

    @field_validator("time_tag")
    @classmethod
    def time_tag_as_utc(cls, value: datetime) -> datetime:
        return _as_utc(value)

    @field_validator("energy")
    @classmethod
    def energy_not_blank(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("energy is blank")
        return stripped

    def as_params(self) -> tuple[object, ...]:
        return (
            self.time_tag,
            self.satellite,
            self.energy,
            self.flux,
            self.observed_flux,
            self.electron_correction,
            self.electron_contamination,
        )


class Kp1mRow(StoredRow):
    """One minute from ``planetary_k_index_1m.json`` (issue #32).

    ``estimated_kp`` is the number the dashboard plots beside Bz.
    ``kp`` is the short string in the same object (``0Z``, ``1M``).
    ``kp_index`` is the integer the file publishes next to them. A missing
    key is a schema change and is rejected. JSON ``null`` is a gap and is
    stored. ``extra="ignore"`` keeps unused keys in the raw file.
    """

    time_tag: datetime
    kp_index: int | None = Field(strict=True)
    estimated_kp: float | None
    kp: str | None = Field(strict=True)

    @field_validator("time_tag")
    @classmethod
    def time_tag_as_utc(cls, value: datetime) -> datetime:
        return _as_utc(value)

    @field_validator("kp")
    @classmethod
    def kp_not_blank(cls, value: str | None) -> str | None:
        if value is None:
            return None
        stripped = value.strip()
        if not stripped:
            raise ValueError("kp is blank")
        return stripped

    def as_params(self) -> tuple[object, ...]:
        return (self.time_tag, self.kp_index, self.estimated_kp, self.kp)


class Kp3hRow(StoredRow):
    """One 3-hour block from ``noaa-planetary-k-index.json`` (issue #32).

    The Kp number's JSON key is ``Kp``. The column and the Python name are
    ``kp``. ``a_running`` is the running a index beside it.
    ``station_count`` is how many magnetometers contributed.
    """

    model_config = ConfigDict(extra="ignore", populate_by_name=True)

    time_tag: datetime
    kp: float | None = Field(validation_alias="Kp")
    a_running: int | None = Field(strict=True)
    station_count: int | None = Field(strict=True)

    @field_validator("time_tag")
    @classmethod
    def time_tag_as_utc(cls, value: datetime) -> datetime:
        return _as_utc(value)

    def as_params(self) -> tuple[object, ...]:
        return (self.time_tag, self.kp, self.a_running, self.station_count)


class GfzKpRow(StoredRow):
    """One 3-hour block from the GFZ Kp file.

    ``kp`` is already in thirds. ``definitive`` is false for a nowcast.
    The sunspot number is not a field. ``ap`` is null when the file says -1.
    """

    time_tag: datetime
    kp: float
    ap: int | None = Field(strict=True)
    definitive: bool

    @field_validator("time_tag")
    @classmethod
    def time_tag_as_utc(cls, value: datetime) -> datetime:
        return _as_utc(value)

    @field_validator("kp")
    @classmethod
    def kp_on_scale(cls, value: float) -> float:
        if value < 0 or value > 9:
            raise ValueError("kp is outside 0 to 9")
        return value

    def as_params(self) -> tuple[object, ...]:
        return (self.time_tag, self.kp, self.ap, self.definitive)


class AlertRow(StoredRow):
    """One object from ``alerts.json`` (issue #32).

    ``product_id`` is a short code such as ``K04A``. Many messages share
    one code, so the row identity is ``(issue_datetime, product_id)``.
    ``message`` is the full text, including the serial number. The issue
    time has no ``Z``; it is UTC.
    """

    issue_datetime: datetime
    product_id: Annotated[str, Field(strict=True)]
    message: str | None = Field(strict=True)

    @field_validator("issue_datetime")
    @classmethod
    def issue_datetime_as_utc(cls, value: datetime) -> datetime:
        return _as_utc(value)

    @field_validator("product_id")
    @classmethod
    def product_id_not_blank(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("product_id is blank")
        return stripped

    def as_params(self) -> tuple[object, ...]:
        return (self.issue_datetime, self.product_id, self.message)


class GpRow(StoredRow):
    """One CelesTrak GP record (issue #34).

    JSON keys are the OMM names (``EPOCH``, ``NORAD_CAT_ID``, …).
    Altitude is not in the file. ``as_params`` appends the two derived
    kilometers. A missing required key is a schema change and is rejected.
    ``extra="ignore"`` keeps unused keys in the raw file.
    """

    model_config = ConfigDict(extra="ignore", populate_by_name=True)

    epoch: datetime = Field(validation_alias="EPOCH")
    norad_cat_id: Annotated[
        int, Field(strict=True, gt=0, validation_alias="NORAD_CAT_ID")
    ]
    object_name: Annotated[str, Field(strict=True, validation_alias="OBJECT_NAME")]
    object_id: Annotated[str, Field(strict=True, validation_alias="OBJECT_ID")]
    mean_motion: Annotated[float, Field(gt=0, validation_alias="MEAN_MOTION")]
    eccentricity: Annotated[float, Field(ge=0, lt=1, validation_alias="ECCENTRICITY")]
    inclination: float | None = Field(validation_alias="INCLINATION")
    ra_of_asc_node: float | None = Field(validation_alias="RA_OF_ASC_NODE")
    arg_of_pericenter: float | None = Field(validation_alias="ARG_OF_PERICENTER")
    mean_anomaly: float | None = Field(validation_alias="MEAN_ANOMALY")
    bstar: float | None = Field(validation_alias="BSTAR")
    mean_motion_dot: float | None = Field(validation_alias="MEAN_MOTION_DOT")

    @field_validator("epoch")
    @classmethod
    def epoch_as_utc(cls, value: datetime) -> datetime:
        return _as_utc(value)

    @field_validator("object_name", "object_id")
    @classmethod
    def text_not_blank(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("text is blank")
        return stripped

    @model_validator(mode="after")
    def elements_can_make_an_ellipse(self) -> GpRow:
        altitudes_km(self.mean_motion, self.eccentricity)
        return self

    def as_params(self) -> tuple[object, ...]:
        perigee_km, apogee_km = altitudes_km(self.mean_motion, self.eccentricity)
        return (
            self.epoch,
            self.norad_cat_id,
            self.object_name,
            self.object_id,
            self.mean_motion,
            self.eccentricity,
            self.inclination,
            self.ra_of_asc_node,
            self.arg_of_pericenter,
            self.mean_anomaly,
            self.bstar,
            self.mean_motion_dot,
            perigee_km,
            apogee_km,
        )


class SatcatRow(StoredRow):
    """One CelesTrak SATCAT record (issue #118).

    JSON keys are the SATCAT names. An empty ``DECAY_DATE`` means the
    object is still listed without a decay date. ``as_params`` is only
    the catalog fields; confirmation and notes are added by the loader.
    """

    model_config = ConfigDict(extra="ignore", populate_by_name=True)

    norad_cat_id: Annotated[
        int, Field(strict=True, gt=0, validation_alias="NORAD_CAT_ID")
    ]
    object_name: Annotated[str, Field(strict=True, validation_alias="OBJECT_NAME")]
    object_id: Annotated[str, Field(strict=True, validation_alias="OBJECT_ID")]
    ops_status_code: str | None = Field(
        default=None, validation_alias="OPS_STATUS_CODE"
    )
    launch_date: date | None = Field(default=None, validation_alias="LAUNCH_DATE")
    decay_date: date | None = Field(default=None, validation_alias="DECAY_DATE")
    orbit_type: str | None = Field(default=None, validation_alias="ORBIT_TYPE")

    @field_validator("object_name", "object_id")
    @classmethod
    def text_not_blank(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("text is blank")
        return stripped

    @field_validator("ops_status_code", "orbit_type", mode="before")
    @classmethod
    def blank_code_is_none(cls, value: object) -> object:
        if value is None:
            return None
        if isinstance(value, str) and value.strip() == "":
            return None
        return value

    @field_validator("launch_date", "decay_date", mode="before")
    @classmethod
    def blank_date_is_none(cls, value: object) -> object:
        if value is None:
            return None
        if isinstance(value, str) and value.strip() == "":
            return None
        return value

    def as_params(self) -> tuple[object, ...]:
        return (
            self.norad_cat_id,
            self.object_name,
            self.object_id,
            self.ops_status_code,
            self.launch_date,
            self.decay_date,
            self.orbit_type,
        )


class SolarRvRow(StoredRow):
    """One Sun-as-a-star exposure, already converted to meters per second.

    ``rv_m_s`` is null when the archive left ``ccfrvmod`` empty. That
    null is a gap. The ±5000 m/s and 0–100 m/s checks reject a row that
    still looks like centimeters. They are unit guards, not a physical limit.
    """

    time_tag: datetime
    instrument: Literal["neid", "expres"]
    rv_m_s: float | None
    rv_error_m_s: float | None
    snr: float | None
    exptime_s: float | None
    archive_jd: float | None
    archive_time_scale: Literal["BJD", "JD"]

    @field_validator("time_tag")
    @classmethod
    def time_tag_as_utc(cls, value: datetime) -> datetime:
        return _as_utc(value)

    @field_validator("rv_m_s")
    @classmethod
    def rv_inside_unit_guard(cls, value: float | None) -> float | None:
        if value is not None and abs(value) >= 5000:
            raise ValueError("rv_m_s is outside the unit guard of 5000 m/s")
        return value

    @field_validator("rv_error_m_s")
    @classmethod
    def error_inside_unit_guard(cls, value: float | None) -> float | None:
        if value is not None and (value < 0 or value > 100):
            raise ValueError("rv_error_m_s is outside 0 to 100 m/s")
        return value

    @field_validator("snr", "exptime_s")
    @classmethod
    def nonnegative(cls, value: float | None) -> float | None:
        if value is not None and value < 0:
            raise ValueError("measurement is negative")
        return value

    @model_validator(mode="after")
    def time_scale_matches_instrument(self) -> SolarRvRow:
        expected = "BJD" if self.instrument == "neid" else "JD"
        if self.archive_time_scale != expected:
            raise ValueError("archive_time_scale does not match the instrument")
        if self.archive_jd is not None and not 2_400_000 < self.archive_jd < 3_000_000:
            raise ValueError("archive_jd is outside 2400000 to 3000000")
        return self

    def as_params(self) -> tuple[object, ...]:
        return (
            self.time_tag,
            self.instrument,
            self.rv_m_s,
            self.rv_error_m_s,
            self.snr,
            self.exptime_s,
            self.archive_jd,
            self.archive_time_scale,
        )

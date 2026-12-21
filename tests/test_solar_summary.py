"""Hourly solar summary: flare class, rules, grounding, and cache (issue #132)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from ti_api.solar_summary import (
    Facts,
    activity_phrase,
    build_summary,
    clear_cache,
    facts_from_rows,
    flare_class,
    grounded,
    hour_start,
    rules_sentence,
)

NOW = datetime(2026, 12, 21, 18, 11, tzinfo=UTC)
HOUR = datetime(2026, 12, 21, 18, 0, tzinfo=UTC)


def setup_function() -> None:
    clear_cache()


def _facts(**overrides: object) -> Facts:
    values: dict[str, object] = {
        "hour_start": HOUR,
        "goes_time": datetime(2026, 12, 21, 18, 4, tzinfo=UTC),
        "goes_flux": 1.795e-7,
        "goes_class": "B1.7",
        "goes_peak_flux": 1.795e-7,
        "goes_peak_class": "B1.7",
        "wind_time": datetime(2026, 12, 21, 18, 3, tzinfo=UTC),
        "wind_speed_km_s": 352.4,
        "kp_time": datetime(2026, 12, 21, 18, 3, tzinfo=UTC),
        "estimated_kp": 0.0,
        "alert_count": 0,
        "latest_alert_id": None,
        "latest_alert_excerpt": None,
    }
    values.update(overrides)
    return Facts(**values)  # type: ignore[arg-type]


def test_hour_start_truncates_to_utc_hour() -> None:
    assert hour_start(NOW) == HOUR


def test_flare_class_matches_noaa_bands_and_truncates() -> None:
    assert flare_class(1.795e-7) == "B1.7"
    assert flare_class(4.19e-5) == "M4.1"
    assert flare_class(1.0e-6) == "C1"
    assert flare_class(1.0e-4) == "X1"
    assert flare_class(5.0e-9) == "A0.5"
    assert flare_class(None) is None
    assert flare_class(0.0) is None


def test_activity_phrase_follows_the_hour_peak() -> None:
    assert "quiet" in activity_phrase(1.8e-7)
    assert "unsettled" in activity_phrase(2.0e-6)
    assert activity_phrase(2.0e-5) == "The Sun is active this hour"
    assert "very active" in activity_phrase(2.0e-4)
    assert "unavailable" in activity_phrase(None)


def test_rules_sentence_uses_the_stored_numbers() -> None:
    sentence = rules_sentence(_facts())
    assert "quiet" in sentence
    assert "B1.7" in sentence
    assert "352 km/s" in sentence
    assert "0.00" in sentence
    assert "no alerts" in sentence
    assert "forecast" not in sentence.lower()


def test_facts_from_rows_use_the_long_channel_and_hour_peak() -> None:
    goes = [
        {
            "time_tag": NOW - timedelta(minutes=7),
            "energy": "0.1-0.8nm",
            "flux": 1.8e-7,
        },
        {
            "time_tag": NOW - timedelta(minutes=8),
            "energy": "0.1-0.8nm",
            "flux": 3.2e-6,
        },
        {
            "time_tag": NOW - timedelta(minutes=5),
            "energy": "0.05-0.4nm",
            "flux": 9.0e-9,
        },
    ]
    facts = facts_from_rows(
        NOW,
        goes,
        [{"time_tag": NOW, "proton_speed": 352.4}],
        [{"time_tag": NOW, "estimated_kp": 0.0}],
        [],
    )
    assert facts.goes_class == "B1.8"
    assert facts.goes_peak_class == "C3.2"
    assert facts.wind_speed_km_s == 352.4
    assert facts.alert_count == 0


def test_grounded_rejects_invented_numbers_and_forecasts() -> None:
    facts = _facts()
    good = (
        "The Sun is quiet this hour. GOES X-ray flux is B1.7, and the "
        "solar wind is 352 km/s."
    )
    assert grounded(good, facts)
    assert not grounded(good + " Kp will reach 7.", facts)
    assert not grounded("Short.", facts)
    invented = (
        "The Sun is quiet this hour. GOES X-ray flux is B1.7, and a flare "
        "reached M5 earlier."
    )
    assert not grounded(invented, facts)


def test_build_summary_uses_rules_without_a_key() -> None:
    summary = build_summary(_facts(), NOW, api_key="")
    assert summary.writer == "rules"
    assert "B1.7" in summary.text
    assert summary.hour_start == HOUR


def test_build_summary_uses_grounded_grok_text() -> None:
    def caller(facts: Facts, api_key: str, model: str) -> str:
        assert api_key == "local-key"
        assert model == "grok-4.7"
        return (
            "The Sun is quiet this hour. GOES X-ray flux is B1.7, and the "
            "solar wind is 352 km/s."
        )

    summary = build_summary(
        _facts(), NOW, api_key="local-key", model="grok-4.7", caller=caller
    )
    assert summary.writer == "grok"
    assert "quiet this hour" in summary.text


def test_build_summary_falls_back_when_grok_invents_a_number() -> None:
    def caller(facts: Facts, api_key: str, model: str) -> str:
        return (
            "The Sun is very active this hour after an X9 flare, with Kp 8 "
            "and wind at 900 km/s."
        )

    summary = build_summary(_facts(), NOW, api_key="local-key", caller=caller)
    assert summary.writer == "rules"
    assert "B1.7" in summary.text


def test_cache_returns_the_same_hour_without_calling_grok_again() -> None:
    calls = {"n": 0}

    def caller(facts: Facts, api_key: str, model: str) -> str:
        calls["n"] += 1
        return (
            "The Sun is quiet this hour. GOES X-ray flux is B1.7, and the "
            "solar wind is 352 km/s."
        )

    first = build_summary(_facts(), NOW, api_key="local-key", caller=caller)
    second = build_summary(
        _facts(), NOW + timedelta(minutes=10), api_key="local-key", caller=caller
    )
    assert calls["n"] == 1
    assert first.text == second.text
    assert second.writer == "grok"

"""Issue #28 checks for the provisioned Grafana dashboard.

They parse the JSON and read the YAML as text. They do not start Grafana
or Postgres. A dashboard is a saved layout of charts. Provisioning means
Grafana creates that layout from files in git when the container starts,
instead of someone clicking it together in the UI.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DASHBOARDS = ROOT / "dashboards"
DATASOURCE = (DASHBOARDS / "provisioning" / "datasources" / "timescale.yaml").read_text(
    encoding="utf-8"
)
PROVIDER = (DASHBOARDS / "provisioning" / "dashboards" / "solar-wind.yaml").read_text(
    encoding="utf-8"
)
DASHBOARD = json.loads(
    (DASHBOARDS / "json" / "solar-wind.json").read_text(encoding="utf-8")
)

# Whole words only, so a column comment cannot trip the check.
_WRITE_SQL = re.compile(
    r"\b(INSERT|UPDATE|DELETE|DROP|TRUNCATE|GRANT|ALTER|CREATE)\b",
    re.IGNORECASE,
)


def _panels_by_title() -> dict[str, dict[str, object]]:
    return {panel["title"]: panel for panel in DASHBOARD["panels"]}


def _sql(panel: dict[str, object]) -> str:
    targets = panel["targets"]
    assert isinstance(targets, list)
    raw = targets[0]["rawSql"]
    assert isinstance(raw, str)
    return raw


def test_datasource_uses_the_readonly_role_and_no_password_literal() -> None:
    assert "user: $__env{TI_READONLY_USER}" in DATASOURCE
    assert "password: $__env{TI_READONLY_PASSWORD}" in DATASOURCE
    assert "database: $__env{POSTGRES_DB}" in DATASOURCE
    assert "uid: tachocline-pg" in DATASOURCE
    assert "timescaledb: true" in DATASOURCE
    assert "sslmode: disable" in DATASOURCE
    assert "editable: false" in DATASOURCE
    assert "change-me" not in DATASOURCE
    assert "ti_admin" not in DATASOURCE
    assert "POSTGRES_PASSWORD" not in DATASOURCE
    assert "updateIntervalSeconds: 30" in PROVIDER
    assert "allowUiUpdates: false" in PROVIDER
    assert "path: /etc/grafana/dashboards" in PROVIDER


def test_panels_are_full_width_rows() -> None:
    """A 24-column row is the whole grid, so a narrow window stacks them."""
    titles = [panel["title"] for panel in DASHBOARD["panels"]]
    assert titles == [
        "Proton speed",
        "Proton density",
        "Bz (GSM)",
        "Bz and Kp",
        "SWPC alerts",
        "GOES X-ray flux",
        "Minutes since last good ingest",
        "JSON parse failures, 24 h",
        "Narrow window",
    ]
    for panel in DASHBOARD["panels"]:
        grid = panel["gridPos"]
        assert grid["w"] == 24
        assert grid["x"] == 0
    description = DASHBOARD["description"]
    assert "640" in description
    assert "320" in description
    note = _panels_by_title()["Narrow window"]["options"]
    assert isinstance(note, dict)
    assert "640" in note["content"]
    assert "320" in note["content"]


def test_measurement_queries_are_select_time_buckets_for_the_active_source() -> None:
    panels = _panels_by_title()
    expected = {
        "Proton speed": ("solar_wind", "proton_speed"),
        "Proton density": ("solar_wind", "proton_density"),
        "Bz (GSM)": ("rtsw_mag_1m", "bz_gsm"),
    }
    for title, (table, column) in expected.items():
        sql = _sql(panels[title])
        assert sql.startswith("SELECT")
        assert "time_bucket('1 minute', time_tag)" in sql
        assert f"avg({column})" in sql
        assert f"FROM {table}" in sql
        assert "AND active" in sql
        assert "$__timeFilter(time_tag)" in sql
        assert _WRITE_SQL.search(sql) is None
        assert "ingest_log" not in sql


def test_xray_panel_is_a_log_scale_of_the_long_channel() -> None:
    """Flare class is the 0.1-0.8 nm flux. The axis is log10, with class bands."""
    panel = _panels_by_title()["GOES X-ray flux"]
    sql = _sql(panel)
    assert sql.startswith("SELECT")
    assert "FROM goes_xray_flux" in sql
    assert "time_bucket('1 minute', time_tag)" in sql
    assert "avg(flux)" in sql
    assert "energy = '0.1-0.8nm'" in sql
    assert "flux > 0" in sql
    assert "solar_wind" not in sql
    assert "active" not in sql
    assert _WRITE_SQL.search(sql) is None
    custom = panel["fieldConfig"]["defaults"]["custom"]
    assert isinstance(custom, dict)
    scale = custom["scaleDistribution"]
    assert isinstance(scale, dict)
    assert scale["type"] == "log"
    assert scale["log"] == 10
    assert custom["thresholdsStyle"]["mode"] == "area"
    steps = panel["fieldConfig"]["defaults"]["thresholds"]["steps"]
    assert isinstance(steps, list)
    values = [step["value"] for step in steps]
    assert values == [None, 1e-8, 1e-7, 1e-6, 1e-5, 1e-4]


def test_bz_and_kp_panel_shares_one_time_axis() -> None:
    """The correlation panel is the next row after Bz, full width, two Kp series."""
    panels = DASHBOARD["panels"]
    assert isinstance(panels, list)
    titles = [panel["title"] for panel in panels]
    bz_at = titles.index("Bz (GSM)")
    kp = panels[bz_at + 1]
    assert kp["title"] == "Bz and Kp"
    assert (
        kp["gridPos"]["y"]
        == panels[bz_at]["gridPos"]["y"] + panels[bz_at]["gridPos"]["h"]
    )
    targets = kp["targets"]
    assert isinstance(targets, list)
    sql = [target["rawSql"] for target in targets]
    assert len(sql) == 3
    assert 'avg(bz_gsm) AS "Bz"' in sql[0]
    assert "FROM rtsw_mag_1m" in sql[0]
    assert "AND active" in sql[0]
    assert 'avg(estimated_kp) AS "estimated Kp"' in sql[1]
    assert "FROM planetary_kp_1m" in sql[1]
    assert 'kp AS "3-hour Kp"' in sql[2]
    assert "FROM planetary_kp_3h" in sql[2]
    for statement in sql:
        assert statement.startswith("SELECT")
        assert _WRITE_SQL.search(statement) is None
    overrides = kp["fieldConfig"]["overrides"]
    assert isinstance(overrides, list)
    placements = {
        item["matcher"]["options"]: prop["value"]
        for item in overrides
        for prop in item["properties"]
        if prop["id"] == "custom.axisPlacement"
    }
    assert placements == {"estimated Kp": "right", "3-hour Kp": "right"}
    assert kp["options"]["tooltip"]["mode"] == "multi"
    alerts = _panels_by_title()["SWPC alerts"]
    alert_sql = _sql(alerts)
    assert "FROM swpc_alert" in alert_sql
    assert "left(message, 180)" in alert_sql
    assert _WRITE_SQL.search(alert_sql) is None


def test_pipeline_health_reads_ingest_log_only() -> None:
    sql = _sql(_panels_by_title()["Minutes since last good ingest"])
    assert sql.startswith("SELECT")
    assert "FROM ingest_log" in sql
    assert sql.count("source NOT LIKE 'gp-%'") == 2
    assert sql.count("source NOT LIKE 'gfz-%'") == 2
    assert "error IS NULL" in sql
    assert "solar_wind" not in sql
    assert "rtsw_mag_1m" not in sql
    assert "time_bucket" not in sql
    assert _WRITE_SQL.search(sql) is None
    panel = _panels_by_title()["Minutes since last good ingest"]
    assert panel["fieldConfig"]["defaults"]["noValue"] == "no good ingest"
    failures = _panels_by_title()["JSON parse failures, 24 h"]
    failure_sql = _sql(failures)
    assert failure_sql.startswith("SELECT")
    assert "FROM ingest_log" in failure_sql
    assert "JSONDecodeError:%" in failure_sql
    assert "interval '24 hours'" in failure_sql
    assert _WRITE_SQL.search(failure_sql) is None
    steps = failures["fieldConfig"]["defaults"]["thresholds"]["steps"]
    assert steps[1]["value"] == 1
    assert steps[1]["color"] == "red"


def test_dashboard_links_to_the_solar_wind_about_page() -> None:
    """ADR 0009: the Grafana dashboard links to docs/about/solar-wind.md."""
    links = DASHBOARD["links"]
    assert isinstance(links, list)
    urls = [link["url"] for link in links]
    assert urls == [
        "https://github.com/howardisaacson/tachocline-industries/blob/main/docs/about/solar-wind.md",
        "https://github.com/howardisaacson/tachocline-industries/blob/main/docs/about/goes-xray.md",
        "https://github.com/howardisaacson/tachocline-industries/blob/main/docs/about/kp-alerts.md",
        "https://github.com/howardisaacson/tachocline-industries/blob/main/docs/about/satellite-gp.md",
        "https://github.com/howardisaacson/tachocline-industries/blob/main/docs/about/orbit-decay.md",
    ]
    assert links[0]["title"] == "About this page"
    assert links[1]["title"] == "About GOES X-ray"
    assert links[2]["title"] == "About Kp and alerts"
    assert links[3]["title"] == "About satellite GP"
    assert links[4]["title"] == "About orbit decay"
    note = _panels_by_title()["Narrow window"]["options"]
    assert isinstance(note, dict)
    assert "docs/about/solar-wind.md" in note["content"]
